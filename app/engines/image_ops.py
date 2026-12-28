"""图片读写与非破坏式导出。"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

SUPPORTED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
SUPPORTED_VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv"}


def unique_output_path(path: str | os.PathLike[str]) -> Path:
    """若目标已存在则追加 _1、_2……避免覆盖已有文件。"""
    p = Path(path)
    if not p.exists():
        return p
    for i in range(1, 10000):
        cand = p.with_name(f"{p.stem}_{i}{p.suffix}")
        if not cand.exists():
            return cand
    raise RuntimeError(f"无法生成不重复的文件名：{p}")


def load_image(path: str | os.PathLike[str]) -> tuple[np.ndarray, np.ndarray | None, str]:
    """读取图片：应用 EXIF 方向，返回 (RGB uint8, alpha uint8|None, 原始格式)。"""
    with Image.open(path) as im:
        orig_format = (im.format or "").upper()
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            arr = np.asarray(rgba, dtype=np.uint8)
            return arr[:, :, :3].copy(), arr[:, :, 3].copy(), orig_format
        return np.asarray(im.convert("RGB"), dtype=np.uint8).copy(), None, orig_format


def save_image(
    path: str | os.PathLike[str],
    rgb: np.ndarray,
    alpha: np.ndarray | None = None,
    quality: int = 95,
) -> Path:
    """保存图片结果，自动按扩展名决定格式。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower()
    if ext in (".jpg", ".jpeg", ".bmp") or alpha is None:
        img = Image.fromarray(np.ascontiguousarray(rgb), mode="RGB")
        if ext in (".jpg", ".jpeg"):
            img.save(p, quality=int(quality), subsampling=0)
        else:
            img.save(p)
        return p
    rgba = np.dstack([rgb, alpha])
    Image.fromarray(np.ascontiguousarray(rgba), mode="RGBA").save(p)
    return p


def default_output_path(input_path: str | os.PathLike[str], suffix: str = "_clean", ext: str | None = None) -> Path:
    src = Path(input_path)
    out_ext = ext or src.suffix or ".png"
    return unique_output_path(src.with_name(f"{src.stem}{suffix}{out_ext}"))