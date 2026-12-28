"""快速高清引擎：使用 Lanczos 重采样放大图片/视频（不做 AI 超分）。"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from app.engines.common import (
    CancelledError,
    ProgressFn,
    atomic_output,
    probe_av,
    run_ffmpeg,
    unique_path,
)
from app.engines.convert import IMAGE_SUFFIXES, media_kind
from app.engines.image_ops import SUPPORTED_IMAGE_SUFFIXES
from app.runtime.ffmpeg import extract_frame, probe_video


def compute_target(width: int, height: int, *, short_side: int | None = None, scale: float | None = None) -> tuple[int, int]:
    """按短边目标或倍率计算偶数目标宽高，保持比例。"""
    if width <= 0 or height <= 0:
        raise ValueError("无效的源分辨率")
    if scale is not None:
        ratio = float(scale)
    elif short_side:
        ratio = float(short_side) / float(min(width, height))
    else:
        raise ValueError("请指定目标分辨率或放大倍率")
    if ratio <= 1.001:
        raise ValueError("目标分辨率不高于源分辨率，无需放大；如需缩小请用格式转换。")
    tw = max(2, int(round(width * ratio / 2.0)) * 2)
    th = max(2, int(round(height * ratio / 2.0)) * 2)
    return tw, th


def upscale_image(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    target_width: int | None = None,
    target_height: int | None = None,
    short_side: int | None = None,
    scale: float | None = None,
    sharpen: bool = True,
    quality: int = 95,
    cancel_event: threading.Event | None = None,
) -> Path:
    src = Path(input_path)
    dst = Path(output_path)
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原文件相同")
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    suffix = dst.suffix.lower()
    if suffix not in IMAGE_SUFFIXES or suffix == ".gif":
        raise ValueError(f"不支持的图片输出格式：{suffix}")

    def write(tmp: Path) -> None:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            w, h = im.size
            if target_width and target_height:
                tw, th = int(target_width), int(target_height)
            else:
                tw, th = compute_target(w, h, short_side=short_side, scale=scale)
            if tw < w and th < h:
                raise ValueError("目标分辨率低于源图片，无需放大")
            resized = im.resize((tw, th), Image.Resampling.LANCZOS)
            if sharpen:
                resized = resized.filter(ImageFilter.UnsharpMask(radius=1.2, percent=55, threshold=2))
            if suffix in (".jpg", ".jpeg", ".bmp"):
                if resized.mode in ("RGBA", "LA") or (resized.mode == "P" and "transparency" in resized.info):
                    rgba = resized.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.getchannel("A"))
                    out = bg
                else:
                    out = resized.convert("RGB")
                if suffix == ".bmp":
                    out.save(tmp, format="BMP")
                else:
                    out.save(tmp, format="JPEG", quality=int(quality), subsampling=0, optimize=True)
            elif suffix == ".png":
                out = resized.convert("RGBA") if resized.mode in ("RGBA", "LA", "P") else resized.convert("RGB")
                out.save(tmp, format="PNG", optimize=True)
            elif suffix == ".webp":
                out = resized.convert("RGBA") if resized.mode in ("RGBA", "LA", "P") else resized.convert("RGB")
                out.save(tmp, format="WEBP", quality=int(quality), method=4)
            elif suffix == ".avif":
                out = resized.convert("RGBA") if resized.mode in ("RGBA", "LA", "P") else resized.convert("RGB")
                out.save(tmp, format="AVIF", quality=int(quality))
            elif suffix in (".tif", ".tiff"):
                out = resized.convert("RGBA") if resized.mode in ("RGBA", "LA", "P") else resized.convert("RGB")
                out.save(tmp, format="TIFF", compression="tiff_lzw")
            else:
                raise ValueError(f"不支持的图片输出格式：{suffix}")

    return atomic_output(dst, write)


def upscale_video(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    target_width: int | None = None,
    target_height: int | None = None,
    short_side: int | None = None,
    scale: float | None = None,
    sharpen: bool = True,
    crf: int = 18,
    preset: str = "medium",
    progress_cb: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """视频快速高清：FFmpeg Lanczos 放大 + 可选轻度锐化 + H.264 编码，保留音轨。"""
    src = Path(input_path)
    dst = Path(output_path)
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原视频相同，请另存为新文件。")
    info = probe_video(src)
    if target_width and target_height:
        tw, th = int(target_width), int(target_height)
    else:
        tw, th = compute_target(info.width, info.height, short_side=short_side, scale=scale)
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    if progress_cb:
        progress_cb(0, f"准备放大：{info.width}×{info.height} → {tw}×{th}")

    vf_parts = [f"scale={tw}:{th}:flags=lanczos"]
    if sharpen:
        vf_parts.append("unsharp=5:5:0.55:5:5:0.0")
    vf = ",".join(vf_parts)

    def writer(tmp: Path) -> None:
        args = [
            "-i",
            str(src),
            "-map",
            "0:v:0",
        ]
        if info.has_audio:
            args += ["-map", "0:a:0"]
        args += ["-vf", vf, "-c:v", "libx264", "-preset", str(preset), "-crf", str(int(crf)), "-pix_fmt", "yuv420p"]
        if info.has_audio:
            if info.audio_codec.lower() in ("aac", "mp3", "flac", "alac"):
                args += ["-c:a", "copy"]
            else:
                args += ["-c:a", "aac", "-b:a", "192k"]
        else:
            args += ["-an"]
        args += ["-movflags", "+faststart", str(tmp)]
        run_ffmpeg(args, duration=float(info.duration), progress_cb=progress_cb, cancel_event=cancel_event)

    return atomic_output(dst, writer)


def quick_hd(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    short_side: int | None = None,
    scale: float | None = None,
    target_width: int | None = None,
    target_height: int | None = None,
    sharpen: bool = True,
    crf: int = 18,
    quality: int = 95,
    progress_cb: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    src = Path(input_path)
    dst = Path(output_path)
    if scale is None and short_side is None and not (target_width and target_height):
        short_side = 1080
    kind = media_kind(src)
    if kind == "image":
        if progress_cb:
            progress_cb(0, "正在放大图片…")
        saved = upscale_image(
            src,
            dst,
            target_width=target_width,
            target_height=target_height,
            short_side=short_side,
            scale=scale,
            sharpen=sharpen,
            quality=quality,
            cancel_event=cancel_event,
        )
        if progress_cb:
            progress_cb(100, "图片快速高清完成")
        return saved
    if kind == "video":
        return upscale_video(
            src,
            dst,
            target_width=target_width,
            target_height=target_height,
            short_side=short_side,
            scale=scale,
            sharpen=sharpen,
            crf=crf,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
    raise ValueError("快速高清仅支持图片或视频文件。")