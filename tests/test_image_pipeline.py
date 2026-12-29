from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.engines import model_manager
from app.engines.image_ops import load_image, save_image
from app.engines.lama import LamaEngine, make_rect_mask

requires_lama = pytest.mark.skipif(
    not model_manager.is_ready("lama"),
    reason="LaMa 去水印模型尚未按需下载（约 197 MB）",
)


def test_mask_dilate_expands_area() -> None:
    mask0 = make_rect_mask(100, 80, [(30, 20, 20, 10)], dilate=0)
    mask4 = make_rect_mask(100, 80, [(30, 20, 20, 10)], dilate=4)
    assert int((mask0 > 0).sum()) == 20 * 10
    assert int((mask4 > 0).sum()) > int((mask0 > 0).sum())
    assert np.all(mask0[20:30, 30:50] == 255)


@requires_lama
def test_lama_image_inpaint_only_touches_watermark_roi(sample_image: tuple[Path, tuple[int, int, int, int]], tmp_path: Path) -> None:
    src, (rx, ry, rw, rh) = sample_image
    rgb, alpha, _ = load_image(src)
    assert alpha is None
    h, w = rgb.shape[:2]
    mask = make_rect_mask(w, h, [(rx, ry, rw, rh)], dilate=4)

    engine = LamaEngine(max_side=512, context=64)
    result = engine.inpaint_array(rgb, mask, context=64, feather=2.0)

    assert result.shape == rgb.shape and result.dtype == np.uint8
    # 水印区域内应被明显改动
    inside = (slice(ry + 8, ry + rh - 8), slice(rx + 8, rx + rw - 8))
    diff_inside = np.abs(result[inside].astype(np.float32) - rgb[inside].astype(np.float32)).mean()
    assert diff_inside > 5.0, f"watermark region unchanged: {diff_inside}"
    # 远离选区的位置必须像素级不变（只对 ROI 推理）
    far = (slice(0, 100), slice(0, 150))
    assert np.array_equal(result[far], rgb[far])

    out = save_image(tmp_path / "clean.png", result, alpha=alpha)
    assert out.exists() and out.stat().st_size > 1000
    rgb2, _, _ = load_image(out)
    assert rgb2.shape == rgb.shape
    # 原文件不被修改
    rgb_orig_again, _, _ = load_image(src)
    assert np.array_equal(rgb_orig_again, rgb)


@requires_lama
def test_empty_mask_returns_copy_without_changes(sample_image: tuple[Path, tuple[int, int, int, int]]) -> None:
    src, _ = sample_image
    rgb, _, _ = load_image(src)
    engine = LamaEngine(max_side=512)
    mask = np.zeros(rgb.shape[:2], dtype=np.uint8)
    result = engine.inpaint_array(rgb, mask)
    assert np.array_equal(result, rgb)
    assert result is not rgb