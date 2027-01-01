"""AI 超分引擎：Real-ESRGAN（x4plus / x4plus-anime / general x4v3）分块推理。

- 网络结构在本模块内实现，不依赖 basicsr
- 权重用 torch.load(weights_only=True) 加载，先经过 model_security 审查
- 按显存档位选择 tile 大小和重叠边，4GB 显存也能分块运行
- 图片/视频统一走 RGB uint8 ndarray 接口；视频逐帧调用 upscale_array
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from app.engines.common import CancelledError, atomic_output, ProgressFn

# 头像/图片输出格式（与快速高清保持一致）
_IMAGE_OUT_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

ARCHS = ("x4plus", "x4plus-anime", "x4v3")

# 六档显存对应的 tile 边长；overlap 固定为 tile 的 1/16（至少 8px）
TILE_BY_TIER = {"v4": 128, "v6": 256, "v8": 384, "v12": 512, "v16": 512, "v24": 512}


def tile_for_tier(tier: str) -> int:
    return int(TILE_BY_TIER.get(str(tier or "v6"), 256))


def overlap_for_tile(tile: int) -> int:
    return max(8, int(tile) // 16)


# ---------------- 网络结构 ----------------
def _torch():
    import torch

    return torch


def _build_rrdb():
    import torch
    from torch import nn

    class ResidualDenseBlock(nn.Module):
        def __init__(self, nf: int = 64, gc: int = 32) -> None:
            super().__init__()
            self.conv1 = nn.Conv2d(nf, gc, 3, 1, 1)
            self.conv2 = nn.Conv2d(nf + gc, gc, 3, 1, 1)
            self.conv3 = nn.Conv2d(nf + 2 * gc, gc, 3, 1, 1)
            self.conv4 = nn.Conv2d(nf + 3 * gc, gc, 3, 1, 1)
            self.conv5 = nn.Conv2d(nf + 4 * gc, nf, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, inplace=True)

        def forward(self, x):
            x1 = self.lrelu(self.conv1(x))
            x2 = self.lrelu(self.conv2(torch.cat((x, x1), 1)))
            x3 = self.lrelu(self.conv3(torch.cat((x, x1, x2), 1)))
            x4 = self.lrelu(self.conv4(torch.cat((x, x1, x2, x3), 1)))
            x5 = self.conv5(torch.cat((x, x1, x2, x3, x4), 1))
            return x5 * 0.2 + x

    class RRDB(nn.Module):
        def __init__(self, nf: int, gc: int = 32) -> None:
            super().__init__()
            self.rdb1 = ResidualDenseBlock(nf, gc)
            self.rdb2 = ResidualDenseBlock(nf, gc)
            self.rdb3 = ResidualDenseBlock(nf, gc)

        def forward(self, x):
            out = self.rdb3(self.rdb2(self.rdb1(x)))
            return out * 0.2 + x

    class RRDBNet(nn.Module):
        def __init__(self, num_in_ch=3, num_out_ch=3, nf=64, nb=23, gc=32) -> None:
            super().__init__()
            self.conv_first = nn.Conv2d(num_in_ch, nf, 3, 1, 1)
            self.body = nn.Sequential(*[RRDB(nf, gc) for _ in range(nb)])
            self.conv_body = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_up1 = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_up2 = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_hr = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_last = nn.Conv2d(nf, num_out_ch, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, inplace=True)

        def forward(self, x):
            feat = self.conv_first(x)
            body_feat = self.conv_body(self.body(feat))
            feat = feat + body_feat
            feat = self.lrelu(self.conv_up1(torch.nn.functional.interpolate(feat, scale_factor=2, mode="nearest")))
            feat = self.lrelu(self.conv_up2(torch.nn.functional.interpolate(feat, scale_factor=2, mode="nearest")))
            out = self.conv_last(self.lrelu(self.conv_hr(feat)))
            return out

    return RRDBNet


def _build_srvgg():
    import torch
    from torch import nn

    class SRVGGNetCompact(nn.Module):
        def __init__(self, num_in_ch=3, num_out_ch=3, num_feat=64, num_conv=32, upscale=4) -> None:
            super().__init__()
            self.upscale = upscale
            self.body = nn.ModuleList()
            self.body.append(nn.Conv2d(num_in_ch, num_feat, 3, 1, 1))
            self.body.append(nn.PReLU(num_parameters=num_feat))
            for _ in range(num_conv):
                self.body.append(nn.Conv2d(num_feat, num_feat, 3, 1, 1))
                self.body.append(nn.PReLU(num_parameters=num_feat))
            self.body.append(nn.Conv2d(num_feat, num_out_ch * upscale * upscale, 3, 1, 1))
            self.upsampler = nn.PixelShuffle(upscale)

        def forward(self, x):
            out = x
            for layer in self.body:
                out = layer(out)
            out = self.upsampler(out)
            base = torch.nn.functional.interpolate(x, scale_factor=self.upscale, mode="nearest")
            return out + base

    return SRVGGNetCompact


def build_model(arch: str = "x4plus"):
    """构建未加载权重的网络；arch: x4plus / x4plus-anime / x4v3。"""
    if arch not in ARCHS:
        raise ValueError(f"不支持的超分网络：{arch}")
    if arch == "x4v3":
        return _build_srvgg()(num_in_ch=3, num_out_ch=3, num_feat=64, num_conv=32, upscale=4)
    nb = 6 if arch == "x4plus-anime" else 23
    return _build_rrdb()(num_in_ch=3, num_out_ch=3, nf=64, nb=nb, gc=32)


def load_model(weights_path: str | os.PathLike[str], arch: str = "x4plus", *, prefer_cuda: bool = True):
    """加载权重并返回 (model, device, use_half)。只接受 state_dict / params_ema 结构。"""
    torch = _torch()
    path = Path(weights_path)
    if not path.exists():
        raise FileNotFoundError(f"超分模型文件不存在：{path}")
    raw = torch.load(str(path), map_location="cpu", weights_only=True)
    if isinstance(raw, dict):
        sd = raw.get("params_ema") or raw.get("params") or raw.get("state_dict") or raw
    else:
        raise ValueError("无法识别的超分权重格式")
    if not isinstance(sd, dict):
        raise ValueError("超分权重不包含 state_dict")
    sd = {str(k).replace("module.", "", 1): v for k, v in sd.items()}
    model = build_model(arch)
    try:
        model.load_state_dict(sd, strict=True)
    except RuntimeError as exc:
        raise ValueError(f"超分权重与网络结构不匹配（{arch}）：{str(exc)[:180]}") from exc
    device = torch.device("cuda:0") if (prefer_cuda and torch.cuda.is_available()) else torch.device("cpu")
    model.eval().to(device)
    use_half = device.type == "cuda"
    if use_half:
        model.half()
    return model, device, use_half


# ---------------- 分块推理（numpy 接口，便于测试） ----------------
def _ramp(n: int, overlap: int) -> np.ndarray:
    """长度为 n 的融合权重：两端 overlap 长度内线性升/降到 0。"""
    w = np.ones(n, dtype=np.float32)
    k = min(int(overlap), max(0, (n - 1) // 2))
    if k > 0:
        ramp = np.linspace(0.05, 1.0, k, dtype=np.float32)
        w[:k] = np.minimum(w[:k], ramp)
        w[-k:] = np.minimum(w[-k:], ramp[::-1])
    return w


def tiled_upscale(
    rgb: np.ndarray,
    infer_fn: Callable[[np.ndarray], np.ndarray],
    *,
    scale: int = 4,
    tile: int = 256,
    overlap: int = 16,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> np.ndarray:
    """把 H×W×3 uint8 图像按 tile 分块送入 infer_fn（输入/输出均为 uint8 RGB），融合重叠区。"""
    arr = np.asarray(rgb)
    if arr.ndim != 3 or arr.shape[2] != 3:
        raise ValueError("需要 H×W×3 的 RGB 图像")
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    tile = max(16, int(tile))
    overlap = max(0, min(int(overlap), tile // 2 - 1)) if tile > 16 else 0
    stride = max(1, tile - overlap)

    out_h, out_w = h * scale, w * scale
    acc = np.zeros((out_h, out_w, 3), dtype=np.float32)
    wsum = np.zeros((out_h, out_w, 1), dtype=np.float32)

    xs = list(range(0, max(1, w - overlap), stride)) if w > tile else [0]
    ys = list(range(0, max(1, h - overlap), stride)) if h > tile else [0]
    # 确保最后一列/行贴边
    if w > tile and xs[-1] + tile < w:
        xs.append(max(0, w - tile))
    if h > tile and ys[-1] + tile < h:
        ys.append(max(0, h - tile))
    else:
        xs = xs if w > tile else [0]
        ys = ys if h > tile else [0]
    # 去重并排序
    xs = sorted(set(xs))
    ys = sorted(set(ys))

    total = len(xs) * len(ys)
    done = 0
    for y0 in ys:
        for x0 in xs:
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError("已取消")
            x1 = min(w, x0 + tile)
            y1 = min(h, y0 + tile)
            patch = arr[y0:y1, x0:x1]
            up = np.asarray(infer_fn(patch))
            ph, pw = (y1 - y0) * scale, (x1 - x0) * scale
            if up.shape[0] != ph or up.shape[1] != pw or up.shape[2] != 3:
                raise ValueError(f"超分输出尺寸不符：期望 {(ph, pw, 3)}，得到 {up.shape}")
            up = up.astype(np.float32)
            wy = _ramp(y1 - y0, overlap)[:, None] if (y0 > 0 or y1 < h) else np.ones(y1 - y0, dtype=np.float32)[:, None]
            wx = _ramp(x1 - x0, overlap)[None, :] if (x0 > 0 or x1 < w) else np.ones(x1 - x0, dtype=np.float32)[None, :]
            weight = (wy * wx).astype(np.float32)
            weight = np.repeat(weight, scale, axis=0)
            weight = np.repeat(weight, scale, axis=1)[:, :, None]
            oy0, ox0 = y0 * scale, x0 * scale
            acc[oy0 : oy0 + ph, ox0 : ox0 + pw] += up * weight
            wsum[oy0 : oy0 + ph, ox0 : ox0 + pw] += weight
            done += 1
            if progress_cb:
                progress_cb(done, total)

    out = acc / np.maximum(wsum, 1e-6)
    return np.clip(out, 0, 255).round().astype(np.uint8)


class SuperResolutionEngine:
    """已加载到设备的 Real-ESRGAN 推理器（按 (weights_path, arch, tile, device) 复用）。"""

    def __init__(self, weights_path: str | os.PathLike[str], arch: str = "x4plus", *, prefer_cuda: bool = True, tile: int | None = None) -> None:
        self.weights_path = str(weights_path)
        self.arch = arch
        self.model, self.device, self.use_half = load_model(weights_path, arch, prefer_cuda=prefer_cuda)
        self.scale = 4
        if tile is None:
            try:
                from app.runtime.gpu_profile import active_profile

                tile = tile_for_tier(active_profile().get("vram_tier", "v6"))
            except Exception:  # noqa: BLE001
                tile = 256
        self.tile = int(tile)
        self.overlap = overlap_for_tile(self.tile)

    def upsample_tensor(self, tensor):
        with _torch().no_grad():
            return self.model(tensor)

    def _infer_patch(self, patch_rgb: np.ndarray) -> np.ndarray:
        torch = _torch()
        with torch.no_grad():
            t = torch.from_numpy(np.array(patch_rgb, dtype=np.uint8, copy=True)).permute(2, 0, 1).float().div(255.0)
            t = t.unsqueeze(0).to(self.device)
            if self.use_half:
                t = t.half()
            y = self.model(t)
            y = y.squeeze(0).clamp(0.0, 1.0).float().mul(255.0).round().to(torch.uint8)
            return y.permute(1, 2, 0).cpu().numpy()

    def upscale(self, rgb: np.ndarray, *, cancel_event: threading.Event | None = None, progress_cb: Callable[[int, int], None] | None = None) -> np.ndarray:
        return tiled_upscale(
            rgb,
            self._infer_patch,
            scale=self.scale,
            tile=self.tile,
            overlap=self.overlap,
            cancel_event=cancel_event,
            progress_cb=progress_cb,
        )

    def release(self) -> None:
        try:
            del self.model
        except Exception:  # noqa: BLE001
            pass
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001
            pass


_ENGINE_CACHE: dict[tuple[str, str, int, bool], SuperResolutionEngine] = {}


def get_superres_engine(weights_path: str | os.PathLike[str], arch: str = "x4plus", *, tile: int | None = None, prefer_cuda: bool = True) -> SuperResolutionEngine:
    key = (str(Path(weights_path).resolve()), arch, int(tile or 0), bool(prefer_cuda))
    eng = _ENGINE_CACHE.get(key)
    if eng is None:
        eng = SuperResolutionEngine(weights_path, arch, prefer_cuda=prefer_cuda, tile=tile)
        _ENGINE_CACHE[key] = eng
    return eng


def clear_engine_cache() -> None:
    for eng in _ENGINE_CACHE.values():
        eng.release()
    _ENGINE_CACHE.clear()


# ---------------- 图片文件接口 ----------------
def _save_like(image: Image.Image, dst: Path, quality: int = 95) -> None:
    suffix = dst.suffix.lower()
    if suffix in (".jpg", ".jpeg", ".bmp"):
        out = image.convert("RGB")
        if suffix == ".bmp":
            out.save(dst, format="BMP")
        else:
            out.save(dst, format="JPEG", quality=int(quality), subsampling=0, optimize=True)
    elif suffix == ".png":
        image.save(dst, format="PNG", optimize=True)
    elif suffix == ".webp":
        image.save(dst, format="WEBP", quality=int(quality), method=4)
    elif suffix in (".tif", ".tiff"):
        image.save(dst, format="TIFF", compression="tiff_lzw")
    else:
        raise ValueError(f"不支持的超分输出格式：{suffix}")


def upscale_image_file(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    weights_path: str | os.PathLike[str] | None = None,
    arch: str = "x4plus",
    out_scale: float | None = None,
    tile: int | None = None,
    quality: int = 95,
    sharp: bool = False,
    prefer_cuda: bool = True,
    progress_cb: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """AI 超分单张图片；out_scale=None 表示输出 4×，2/3 倍率时先 4× 再 Lanczos 缩小。"""
    src = Path(input_path)
    dst = Path(output_path)
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原文件相同，请另存为新文件。")
    suffix = dst.suffix.lower()
    if suffix not in _IMAGE_OUT_SUFFIXES:
        raise ValueError(f"不支持的图片输出格式：{suffix}")
    if weights_path is None:
        raise ValueError("未指定超分权重路径")
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    if progress_cb:
        progress_cb(0, "正在加载超分模型…")
    t0 = time.time()
    engine = get_superres_engine(weights_path, arch, tile=tile, prefer_cuda=prefer_cuda)

    def writer(tmp: Path) -> None:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
            rgb = np.asarray(im.convert("RGB"))
        if progress_cb:
            progress_cb(0, f"正在超分 {rgb.shape[1]}×{rgb.shape[0]} …")

        def tile_progress(done: int, total: int) -> None:
            if progress_cb and total:
                progress_cb(int(done * 100 / total), f"分块推理 {done}/{total}")

        out = engine.upscale(rgb, cancel_event=cancel_event, progress_cb=tile_progress)
        result = Image.fromarray(out, "RGB")
        if out_scale is not None and float(out_scale) not in (0.0, 4.0):
            tw = max(1, int(round(rgb.shape[1] * float(out_scale))))
            th = max(1, int(round(rgb.shape[0] * float(out_scale))))
            result = result.resize((tw, th), Image.Resampling.LANCZOS)
        if sharp:
            result = result.filter(ImageFilter.UnsharpMask(radius=1.0, percent=40, threshold=2))
        _save_like(result, tmp, quality=quality)

    saved = atomic_output(dst, writer)
    if progress_cb:
        progress_cb(100, f"AI 超分完成 · {time.time() - t0:.1f}s")
    return saved


def _kill_proc(proc) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=3)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def _upscale_video_chunked(
    src: Path,
    dst: Path,
    info,
    tw: int,
    th: int,
    *,
    weights_path: str | os.PathLike[str],
    arch: str,
    tile: int | None,
    crf: int,
    preset: str,
    prefer_cuda: bool,
    chunk_seconds: float,
    resume: bool,
    progress_cb: ProgressFn | None,
    cancel_event: threading.Event | None,
) -> Path:
    """分片编码 + 检查点续跑：每片为无声 H.264，全部完成后拼接并合并原音轨。"""
    import cv2

    from app.runtime import checkpoint as ckpt
    from app.runtime.ffmpeg import concat_chunks, open_chunk_writer, open_raw_reader

    chunk_frames = max(1, int(round(max(0.04, float(info.fps)) * float(chunk_seconds))))
    total = int(info.nb_frames or 0)
    params = {
        "arch": arch,
        "target": [int(tw), int(th)],
        "crf": int(crf),
        "preset": preset,
        "tile": tile,
        "prefer_cuda": bool(prefer_cuda),
        "weights": str(weights_path),
        "chunk_frames": chunk_frames,
        "pipeline": "superres-v1",
    }
    cp = None
    if resume:
        old = ckpt.load_checkpoint(dst)
        if old and old.get("task_type") == "superres" and ckpt.is_compatible(old, src, params):
            cp = old
            ckpt.normalize_chunks(cp)
            for ch in cp.get("chunks", []):
                if ch.get("status") == "failed":
                    ch["status"] = "pending"
                    ch["error"] = ""
    if cp is None:
        ckpt.cleanup_checkpoint(dst)
        cp = ckpt.new_checkpoint(
            "superres", src, dst, params, total_units=total, chunk_units=chunk_frames, suffix=".mp4"
        )
    cdir = ckpt.checkpoint_dir(dst)
    chunks = cp["chunks"]
    tmp_path = dst.with_name(f"{dst.stem}.rendering{dst.suffix or '.mp4'}")
    if tmp_path.exists():
        try:
            tmp_path.unlink()
        except OSError:
            pass

    frame_bytes = info.width * info.height * 3
    reader = out_proc = None
    engine = None
    active_index = -1
    idx = 0
    done = 0

    def report() -> None:
        if progress_cb:
            pct = done * 100 // max(1, total or done) if total else 0
            progress_cb(min(99, pct), f"AI 超分 {done}/{total or '?'} 帧")

    def close_writer() -> None:
        nonlocal out_proc, active_index
        if out_proc is None:
            return
        proc = out_proc
        out_proc = None
        if proc.stdin:
            proc.stdin.close()
        rc = proc.wait()
        err = proc.stderr.read().decode("utf-8", errors="replace").strip() if proc.stderr else ""
        if rc != 0:
            raise RuntimeError(f"FFmpeg 分片编码失败（{rc}）：{err[:300] or '未知错误'}")
        ch = chunks[active_index]
        f = cdir / str(ch["file"])
        if not f.exists() or f.stat().st_size == 0:
            raise RuntimeError("分片输出为空，处理中止")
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
                raise RuntimeError("解码帧数据不完整，处理中止")
            chunk_idx = min(len(chunks) - 1, idx // chunk_frames)
            ch = chunks[chunk_idx]
            if ch.get("status") == "done":
                idx += 1
                done += 1
                report()
                continue
            if out_proc is None or active_index != chunk_idx:
                if out_proc is not None:
                    close_writer()
                if engine is None:
                    engine = get_superres_engine(weights_path, arch, tile=tile, prefer_cuda=prefer_cuda)
                active_index = chunk_idx
                out_proc = open_chunk_writer(
                    cdir / str(ch["file"]), tw, th, info.fps_str, crf=crf, preset=preset
                )
            frame = np.frombuffer(raw, dtype=np.uint8).reshape(info.height, info.width, 3)
            up = engine.upscale(frame, cancel_event=cancel_event)
            if up.shape[1] != tw or up.shape[0] != th:
                interp = cv2.INTER_AREA if tw < up.shape[1] else cv2.INTER_LANCZOS4
                up = cv2.resize(up, (tw, th), interpolation=interp)
            try:
                out_proc.stdin.write(np.ascontiguousarray(up).tobytes())  # type: ignore[union-attr]
            except BrokenPipeError as exc:
                err = ""
                try:
                    err = out_proc.stderr.read().decode("utf-8", errors="replace") if out_proc.stderr else ""
                except Exception:  # noqa: BLE001
                    pass
                raise RuntimeError(f"FFmpeg 分片编码提前退出：{err.strip()[:300]}") from exc
            idx += 1
            done += 1
            report()
        if out_proc is not None:
            close_writer()
        try:
            reader.wait(timeout=10)
        except Exception:  # noqa: BLE001
            pass
        if idx < total:
            cp["total_units"] = idx
            cp["chunks"] = [c for c in cp["chunks"] if int(c["start"]) < idx]
            ckpt.save_checkpoint(cp)
        if ckpt.next_pending(cp) is not None:
            raise RuntimeError("仍有未完成的分片，请重试或检查磁盘空间")
        list_file = cdir / "concat.txt"
        list_file.write_text(ckpt.concat_list_text(cp), encoding="utf-8")
        concat_chunks(list_file, src, tmp_path, has_audio=info.has_audio, audio_codec=info.audio_codec)
        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            raise RuntimeError("导出失败：输出文件为空")
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")
        os.replace(tmp_path, dst)
        if progress_cb:
            progress_cb(100, f"AI 超分完成 · {done} 帧")
        ckpt.cleanup_checkpoint(dst)
        return dst
    except BaseException as exc:
        if out_proc is not None:
            _kill_proc(out_proc)
            out_proc = None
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
        _kill_proc(reader)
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


def upscale_video_file(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    weights_path: str | os.PathLike[str] | None = None,
    arch: str = "x4plus",
    short_side: int | None = None,
    scale: float | None = None,
    tile: int | None = None,
    crf: int = 18,
    preset: str = "medium",
    prefer_cuda: bool = True,
    resume: bool = True,
    chunk_seconds: float = 30.0,
    progress_cb: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """AI 超分整段视频：逐帧超分后缩放到目标分辨率，H.264 编码并保留原音轨。

    长视频按 `chunk_seconds` 分片编码并写入检查点，中断后可续跑；短视频走单管道。
    """
    import cv2

    from app.engines.quick_hd import compute_target
    from app.runtime.ffmpeg import open_raw_reader, open_raw_writer, probe_video

    src = Path(input_path)
    dst = Path(output_path)
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原视频相同，请另存为新文件。")
    if weights_path is None:
        raise ValueError("未指定超分权重路径")
    if short_side is None and scale is None:
        short_side = 1080
    info = probe_video(src)
    tw, th = compute_target(info.width, info.height, short_side=short_side, scale=scale)
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    chunk_frames = max(1, int(round(max(0.04, float(info.fps)) * float(chunk_seconds))))
    if int(info.nb_frames or 0) > chunk_frames:
        if progress_cb:
            progress_cb(0, f"AI 超分（分片续跑）：{info.width}×{info.height} → {tw}×{th}")
        return _upscale_video_chunked(
            src, dst, info, tw, th,
            weights_path=weights_path, arch=arch, tile=tile, crf=crf, preset=preset,
            prefer_cuda=prefer_cuda, chunk_seconds=chunk_seconds, resume=resume,
            progress_cb=progress_cb, cancel_event=cancel_event,
        )
    if progress_cb:
        progress_cb(0, f"正在加载超分模型：{info.width}×{info.height} → {tw}×{th}")
    engine = get_superres_engine(weights_path, arch, tile=tile, prefer_cuda=prefer_cuda)
    total = info.nb_frames
    frame_bytes = info.width * info.height * 3

    def writer(tmp: Path) -> None:
        reader = out_proc = None
        done = 0
        try:
            reader = open_raw_reader(src, info.width, info.height)
            out_proc = open_raw_writer(
                src, tmp, tw, th, info.fps_str, info.has_audio, info.audio_codec,
                crf=crf, preset=preset,
            )
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise CancelledError("已取消")
                raw = reader.stdout.read(frame_bytes) if reader.stdout else b""
                if not raw:
                    break
                if len(raw) < frame_bytes:
                    raise RuntimeError("解码帧数据不完整，处理中止")
                frame = np.frombuffer(raw, dtype=np.uint8).reshape(info.height, info.width, 3)
                up = engine.upscale(frame, cancel_event=cancel_event)
                if up.shape[1] != tw or up.shape[0] != th:
                    interp = cv2.INTER_AREA if tw < up.shape[1] else cv2.INTER_LANCZOS4
                    up = cv2.resize(up, (tw, th), interpolation=interp)
                try:
                    out_proc.stdin.write(np.ascontiguousarray(up).tobytes())  # type: ignore[union-attr]
                except BrokenPipeError as exc:
                    raise RuntimeError("FFmpeg 编码进程提前退出") from exc
                done += 1
                if progress_cb:
                    progress_cb(done * 100 // max(1, total) if total else 0, f"AI 超分 {done}/{total or '?'} 帧")
            if out_proc.stdin:
                out_proc.stdin.close()
            rc = out_proc.wait()
            if rc != 0:
                err = out_proc.stderr.read().decode("utf-8", errors="replace").strip() if out_proc.stderr else ""
                raise RuntimeError(f"FFmpeg 编码失败（{rc}）：{err[:300] or '未知错误'}")
            try:
                reader.wait(timeout=10)
            except Exception:  # noqa: BLE001
                pass
        finally:
            for proc in (out_proc, reader):
                if proc is not None and proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=3)
                    except Exception:  # noqa: BLE001
                        try:
                            proc.kill()
                        except Exception:  # noqa: BLE001
                            pass

    saved = atomic_output(dst, writer)
    if progress_cb:
        progress_cb(100, "AI 超分视频完成")
    return saved


__all__ = [
    "ARCHS",
    "TILE_BY_TIER",
    "tile_for_tier",
    "overlap_for_tile",
    "build_model",
    "load_model",
    "tiled_upscale",
    "SuperResolutionEngine",
    "get_superres_engine",
    "clear_engine_cache",
    "upscale_image_file",
    "upscale_video_file",
]