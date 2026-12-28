"""视频去水印管线：FFmpeg rawvideo 管道 + 固定 ROI 逐帧 LaMa + 光流时序平滑。

工作流：
    原视频 --ffmpeg解码--> rgb24帧 --ROI局部修复--> rgb24帧 --ffmpeg编码+原音频--> 新MP4
不一次性载入全部帧；支持进度回调与取消；临时文件写输出同目录，完成后原子替换。
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from app.engines.lama import LamaEngine, get_lama_engine
from app.runtime.ffmpeg import FFmpegError, VideoInfo, open_raw_reader, open_raw_writer, probe_video

ProgressCallback = Callable[[int, int], None]


class CancelledError(RuntimeError):
    """用户取消处理。"""


@dataclass
class VideoOptions:
    context: int = 96
    feather: float = 3.0
    dilate: int = 4
    temporal_smooth: bool = True
    temporal_strength: float = 0.35
    crf: int = 18
    preset: str = "medium"
    max_side: int = 960


def _normalize_regions(
    regions: list[tuple[float, float, float, float]], width: int, height: int
) -> list[tuple[int, int, int, int]]:
    cleaned: list[tuple[int, int, int, int]] = []
    for x, y, w, h in regions:
        x0 = max(0, int(round(min(x, x + w))))
        y0 = max(0, int(round(min(y, y + h))))
        x1 = min(width, int(round(max(x, x + w))))
        y1 = min(height, int(round(max(y, y + h))))
        if x1 - x0 >= 2 and y1 - y0 >= 2:
            cleaned.append((x0, y0, x1 - x0, y1 - y0))
    return cleaned


def inpaint_video_frame(
    frame_rgb: np.ndarray,
    regions: list[tuple[float, float, float, float]],
    engine: LamaEngine,
    options: VideoOptions | None = None,
    smooth_state: dict | None = None,
    reset_state: bool = False,
) -> np.ndarray:
    """对单帧按固定矩形区域做局部补全。可传入 smooth_state 启用逐 ROI 的光流平滑。"""
    opts = options or VideoOptions()
    out = frame_rgb.copy()
    h, w = out.shape[:2]
    clean_regions = _normalize_regions(regions, w, h)
    if not clean_regions:
        return out
    if reset_state and smooth_state is not None:
        smooth_state.clear()

    for idx, (rx, ry, rw, rh) in enumerate(clean_regions):
        d = max(0, int(opts.dilate))
        ex0 = max(0, rx - d)
        ey0 = max(0, ry - d)
        ex1 = min(w, rx + rw + d)
        ey1 = min(h, ry + rh + d)
        ctx = max(0, int(opts.context))
        ox0 = max(0, ex0 - ctx)
        oy0 = max(0, ey0 - ctx)
        ox1 = min(w, ex1 + ctx)
        oy1 = min(h, ey1 + ctx)

        crop = np.ascontiguousarray(out[oy0:oy1, ox0:ox1])
        mask = np.zeros(crop.shape[:2], dtype=np.uint8)
        mask[ey0 - oy0 : ey1 - oy0, ex0 - ox0 : ex1 - ox0] = 255

        repaired = engine.reconstruct_crop(crop, mask)

        # 光流时序平滑：把上一帧的补丁按运动补偿到当前帧，小权重融合以抑制逐帧闪烁
        state_key = (rx, ry, rw, rh)
        if opts.temporal_smooth and smooth_state is not None and not reset_state:
            prev = smooth_state.get(state_key)
            if prev is not None and prev["orig"].shape == crop.shape:
                prev_orig, prev_rep = prev["orig"], prev["rep"]
                gray_prev = cv2.cvtColor(prev_orig, cv2.COLOR_RGB2GRAY)
                gray_curr = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
                diff_mean = float(np.mean(cv2.absdiff(gray_prev, gray_curr)))
                flow = cv2.calcOpticalFlowFarneback(
                    gray_prev, gray_curr, None, 0.5, 3, 15, 3, 5, 1.1, 0
                )
                flow_mag = float(np.mean(np.linalg.norm(flow, axis=2)))
                # 场景切换或运动过大时不做历史融合，避免拖影
                if diff_mean < 45.0 and flow_mag < 35.0:
                    ch, cw = gray_curr.shape
                    grid_x, grid_y = np.meshgrid(
                        np.arange(cw, dtype=np.float32), np.arange(ch, dtype=np.float32)
                    )
                    warped = cv2.remap(
                        prev_rep,
                        grid_x + flow[:, :, 0],
                        grid_y + flow[:, :, 1],
                        interpolation=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE,
                    )
                    strength = float(np.clip(opts.temporal_strength, 0.0, 0.8))
                    blended = repaired.astype(np.float32) * (1.0 - strength) + warped.astype(
                        np.float32
                    ) * strength
                    repaired = np.clip(blended, 0, 255).round().astype(np.uint8)

        alpha = engine._blend_alpha(mask, opts.feather, crop.shape[:2])[:, :, None].astype(np.float32)
        composed = repaired.astype(np.float32) * alpha + crop.astype(np.float32) * (1.0 - alpha)
        out[oy0:oy1, ox0:ox1] = np.clip(composed, 0, 255).round().astype(np.uint8)

        if smooth_state is not None:
            smooth_state[state_key] = {"orig": crop.copy(), "rep": repaired.copy()}
    return out


def _safe_close(stream) -> None:
    try:
        if stream is not None:
            stream.close()
    except Exception:
        pass


def _kill(proc) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
    except Exception:
        pass
    for attr in ("stdin", "stdout", "stderr"):
        _safe_close(getattr(proc, attr, None))


def process_video(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    regions: list[tuple[float, float, float, float]],
    *,
    engine: LamaEngine | None = None,
    options: VideoOptions | None = None,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """处理整段视频并输出新 MP4（保留原音频）。"""
    src = Path(input_path)
    dst = Path(output_path)
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原视频相同，请另存为新文件")
    info: VideoInfo = probe_video(src)
    opts = options or VideoOptions()
    clean_regions = _normalize_regions(regions, info.width, info.height)
    if not clean_regions:
        raise ValueError("请先在画面中框选要移除的水印/马赛克区域")

    engine = engine or get_lama_engine()
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst.with_name(f"{dst.stem}.rendering{dst.suffix or '.mp4'}")
    if tmp_path.exists():
        tmp_path.unlink()

    frame_bytes = info.width * info.height * 3
    total = info.nb_frames
    reader = writer = None
    smooth_state: dict = {}
    done = 0
    try:
        reader = open_raw_reader(src, info.width, info.height)
        writer = open_raw_writer(
            src,
            tmp_path,
            info.width,
            info.height,
            info.fps_str,
            info.has_audio,
            info.audio_codec,
            crf=opts.crf,
            preset=opts.preset,
        )
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError("已取消")
            raw = reader.stdout.read(frame_bytes) if reader.stdout else b""
            if not raw:
                break
            if len(raw) < frame_bytes:
                raise FFmpegError("解码帧数据不完整，处理中止")
            frame = np.frombuffer(raw, dtype=np.uint8).reshape(info.height, info.width, 3)
            result = inpaint_video_frame(
                frame,
                clean_regions,
                engine,
                opts,
                smooth_state=smooth_state,
                reset_state=(done == 0),
            )
            try:
                writer.stdin.write(result.tobytes())  # type: ignore[union-attr]
            except BrokenPipeError as exc:
                err = ""
                try:
                    err = writer.stderr.read().decode("utf-8", errors="replace") if writer.stderr else ""
                except Exception:
                    pass
                raise FFmpegError(f"FFmpeg 编码进程提前退出：{err.strip()[:400]}") from exc
            done += 1
            if progress_cb:
                progress_cb(done, total)

        if writer.stdin:
            writer.stdin.close()
        writer_rc = writer.wait()
        reader_rc = reader.wait()
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")
        w_err = writer.stderr.read().decode("utf-8", errors="replace").strip() if writer.stderr else ""
        if writer_rc != 0:
            raise FFmpegError(f"FFmpeg 编码失败（{writer_rc}）：{w_err[:400] or '未知错误'}")
        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            raise FFmpegError("导出失败：输出文件为空")
        if progress_cb:
            progress_cb(done, total if total else done)
        os.replace(tmp_path, dst)
        return dst
    except BaseException:
        _kill(writer)
        _kill(reader)
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise