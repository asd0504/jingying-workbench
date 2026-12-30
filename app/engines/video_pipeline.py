"""视频去水印管线：FFmpeg rawvideo 管道 + 固定 ROI 逐帧 LaMa + 光流时序平滑。

工作流：
    原视频 --ffmpeg解码--> rgb24帧 --ROI局部修复--> rgb24帧 --ffmpeg编码+原音频--> 新MP4
不一次性载入全部帧；支持进度回调与取消；临时文件写输出同目录，完成后原子替换。
"""

from __future__ import annotations

import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from app.engines.lama import LamaEngine, get_lama_engine
from app.runtime import checkpoint as ckpt
from app.runtime.ffmpeg import (
    FFmpegError,
    VideoInfo,
    concat_chunks,
    open_chunk_writer,
    open_raw_reader,
    open_raw_writer,
    probe_video,
)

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


def _process_video_chunked(
    src: Path,
    dst: Path,
    info: VideoInfo,
    clean_regions: list[tuple[int, int, int, int]],
    engine: LamaEngine,
    opts: VideoOptions,
    *,
    chunk_seconds: float,
    resume: bool,
    progress_cb: ProgressCallback | None,
    cancel_event: threading.Event | None,
) -> Path:
    """分片编码 + 检查点续跑：每片为无声 H.264，全部完成后拼接并合并原音轨。"""
    chunk_frames = max(1, int(round(info.fps * float(chunk_seconds))))
    total = int(info.nb_frames)
    params = {
        "regions": [list(map(int, r)) for r in clean_regions],
        "options": asdict(opts),
        "chunk_frames": chunk_frames,
        "pipeline": "watermark-v1",
    }
    cp = None
    if resume:
        old = ckpt.load_checkpoint(dst)
        if old and old.get("task_type") == "watermark" and ckpt.is_compatible(old, src, params):
            cp = old
            ckpt.normalize_chunks(cp)
            for ch in cp.get("chunks", []):
                if ch.get("status") == "failed":
                    ch["status"] = "pending"
                    ch["error"] = ""
    if cp is None:
        ckpt.cleanup_checkpoint(dst)
        cp = ckpt.new_checkpoint(
            "watermark", src, dst, params,
            total_units=total, chunk_units=chunk_frames, suffix=".mp4",
        )
    cdir = ckpt.checkpoint_dir(dst)
    chunks = cp["chunks"]
    tmp_path = dst.with_name(f"{dst.stem}.rendering{dst.suffix or '.mp4'}")
    if tmp_path.exists():
        tmp_path.unlink()

    frame_bytes = info.width * info.height * 3
    reader = None
    writer = None
    active_index = -1
    done = 0
    idx = 0
    prev_processed = -1
    smooth_state: dict = {}

    def close_writer() -> None:
        nonlocal writer, active_index
        if writer is None:
            return
        w = writer
        writer = None
        if w.stdin:
            w.stdin.close()
        rc = w.wait()
        err = w.stderr.read().decode("utf-8", errors="replace").strip() if w.stderr else ""
        if rc != 0:
            raise FFmpegError(f"FFmpeg 分片编码失败（{rc}）：{err[:400] or '未知错误'}")
        ch = chunks[active_index]
        f = cdir / str(ch["file"])
        if not f.exists() or f.stat().st_size == 0:
            raise FFmpegError("分片输出为空，处理中止")
        ckpt.mark_chunk_done(cp, active_index, size=f.stat().st_size)
        ckpt.save_checkpoint(cp)
        active_index = -1

    try:
        reader = open_raw_reader(src, info.width, info.height)
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError("已取消")
            raw = reader.stdout.read(frame_bytes) if reader.stdout else b""
            if not raw:
                break
            if len(raw) < frame_bytes:
                raise FFmpegError("解码帧数据不完整，处理中止")
            chunk_idx = min(len(chunks) - 1, idx // chunk_frames)
            ch = chunks[chunk_idx]
            if ch.get("status") == "done":
                idx += 1
                done += 1
                if progress_cb:
                    progress_cb(done, total or done)
                continue
            if writer is None or active_index != chunk_idx:
                if writer is not None:
                    close_writer()
                active_index = chunk_idx
                writer = open_chunk_writer(
                    cdir / str(ch["file"]),
                    info.width,
                    info.height,
                    info.fps_str,
                    crf=opts.crf,
                    preset=opts.preset,
                )
            frame = np.frombuffer(raw, dtype=np.uint8).reshape(info.height, info.width, 3)
            reset = (idx == 0) or (prev_processed != idx - 1)
            result = inpaint_video_frame(
                frame,
                clean_regions,
                engine,
                opts,
                smooth_state=smooth_state,
                reset_state=reset,
            )
            try:
                writer.stdin.write(result.tobytes())  # type: ignore[union-attr]
            except BrokenPipeError as exc:
                err = ""
                try:
                    err = writer.stderr.read().decode("utf-8", errors="replace") if writer.stderr else ""
                except Exception:
                    pass
                raise FFmpegError(f"FFmpeg 分片编码提前退出：{err.strip()[:400]}") from exc
            prev_processed = idx
            idx += 1
            done += 1
            if progress_cb:
                progress_cb(done, total if total else done)

        if writer is not None:
            close_writer()
        try:
            reader.wait(timeout=10)
        except Exception:  # noqa: BLE001
            pass

        # 探测帧数可能略多于实际帧数：丢弃尚未开始的分片
        if idx < total:
            cp["total_units"] = idx
            cp["chunks"] = [c for c in cp["chunks"] if int(c["start"]) < idx]
            ckpt.save_checkpoint(cp)
        if ckpt.next_pending(cp) is not None:
            raise FFmpegError("仍有未完成的分片，请重试或检查磁盘空间")
        list_file = cdir / "concat.txt"
        list_file.write_text(ckpt.concat_list_text(cp), encoding="utf-8")
        concat_chunks(
            list_file,
            src,
            tmp_path,
            has_audio=info.has_audio,
            audio_codec=info.audio_codec,
        )
        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            raise FFmpegError("导出失败：输出文件为空")
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")
        os.replace(tmp_path, dst)
        if progress_cb:
            progress_cb(done, total or done)
        ckpt.cleanup_checkpoint(dst)
        return dst
    except BaseException as exc:
        if writer is not None:
            _kill(writer)
            writer = None
            if active_index >= 0:
                try:
                    (cdir / str(chunks[active_index]["file"])).unlink()
                except OSError:
                    pass
                if not isinstance(exc, CancelledError):
                    try:
                        ckpt.mark_chunk_failed(cp, active_index, str(exc)[:300])
                        ckpt.save_checkpoint(cp)
                    except Exception:  # noqa: BLE001
                        pass
        _kill(reader)
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        if isinstance(exc, CancelledError):
            try:
                ckpt.save_checkpoint(cp)
            except Exception:  # noqa: BLE001
                pass
        raise


def process_video(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    regions: list[tuple[float, float, float, float]],
    *,
    engine: LamaEngine | None = None,
    options: VideoOptions | None = None,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    resume: bool = True,
    chunk_seconds: float = 30.0,
    moving: bool = False,
) -> Path:
    """处理整段视频并输出新 MP4（保留原音频）。

    moving=True 时把首个选区作为初始模板，逐帧跟踪移动水印并更新修复矩形；
    移动跟踪模式为保证轨迹连续不做分片断点续跑。
    """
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
    # 长视频（超过一个分片）走分片 + 检查点续跑；短视频保持原来的单次管道
    if not moving and resume and chunk_seconds and chunk_seconds > 0 and info.nb_frames > 0:
        chunk_frames = max(1, int(round(info.fps * float(chunk_seconds))))
        if info.nb_frames > chunk_frames:
            return _process_video_chunked(
                src,
                dst,
                info,
                clean_regions,
                engine,
                opts,
                chunk_seconds=chunk_seconds,
                resume=resume,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst.with_name(f"{dst.stem}.rendering{dst.suffix or '.mp4'}")
    if tmp_path.exists():
        tmp_path.unlink()

    frame_bytes = info.width * info.height * 3
    total = info.nb_frames
    reader = writer = None
    smooth_state: dict = {}
    trackers = None
    if moving:
        from app.engines.tracker import TemplateTracker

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
            if moving:
                if trackers is None:
                    trackers = [TemplateTracker(frame, reg) for reg in clean_regions]
                    current_regions = [tr.box for tr in trackers]
                else:
                    current_regions = [tr.update(frame) for tr in trackers]
                result = inpaint_video_frame(
                    frame,
                    current_regions,
                    engine,
                    opts,
                    smooth_state=None,
                    reset_state=True,
                )
            else:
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