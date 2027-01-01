"""LaMa（big-lama TorchScript）局部补全引擎。

原理：把带水印的局部区域 + 二值蒙版送入 LaMa，由模型根据周围未遮挡的上下文
生成被遮住的背景；只对选区外扩后的 ROI 做推理，兼顾 6GB 显存与速度。
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from app.runtime.device import pick_device

PROJECT_ROOT = Path(__file__).resolve().parents[2]

_ENGINE_LOCK = threading.Lock()
_ENGINE: "LamaEngine | None" = None


def find_lama_model() -> Path:
    from app.runtime.paths import models_dir

    env = os.environ.get("JINGYING_LAMA_PATH")
    candidates = [Path(env)] if env else []
    model_dir = models_dir()
    candidates += [model_dir / "lama.pt", model_dir / "big-lama.pt", PROJECT_ROOT / "models" / "lama.pt"]
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError(
        f"未找到 LaMa 模型权重（{models_dir() / 'lama.pt'}）。请在「设置与模型」页按需下载 去水印模型。"
    )


def get_lama_engine(prefer_cuda: bool = True) -> "LamaEngine":
    """进程内单例：同一时刻只驻留一份 LaMa 权重；档位变化时同步 max_side。"""
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            _ENGINE = LamaEngine(prefer_cuda=prefer_cuda)
        else:
            try:
                from app.runtime.gpu_profile import active_profile

                _ENGINE.max_side = int(active_profile()["lama_max_side"])
            except Exception:  # noqa: BLE001
                pass
        return _ENGINE


class LamaEngine:
    def __init__(
        self,
        model_path: str | os.PathLike[str] | None = None,
        prefer_cuda: bool = True,
        max_side: int | None = None,
        context: int = 96,
    ) -> None:
        if max_side is None:
            try:
                from app.runtime.gpu_profile import active_profile

                max_side = int(active_profile()["lama_max_side"])
            except Exception:  # noqa: BLE001
                max_side = 960
        self.model_path = Path(model_path) if model_path else find_lama_model()
        self.device = pick_device(prefer_cuda)
        self.max_side = int(max_side)
        self.context = int(context)
        self._model: torch.jit.ScriptModule | None = None
        self._load_lock = threading.Lock()

    # ---------- 模型加载 ----------
    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _ensure_model(self) -> torch.jit.ScriptModule:
        if self._model is None:
            with self._load_lock:
                if self._model is None:
                    if not self.model_path.exists():
                        raise FileNotFoundError(f"模型文件不存在：{self.model_path}")
                    model = torch.jit.load(str(self.model_path), map_location=self.device)
                    model.eval()
                    self._model = model
        return self._model

    def unload(self) -> None:
        self._model = None
        if self.device.type == "cuda":
            torch.cuda.empty_cache()

    # ---------- 单块推理 ----------
    @torch.inference_mode()
    def _infer_crop(self, img_rgb: np.ndarray, mask_u8: np.ndarray, max_side: int) -> np.ndarray:
        """输入：RGB uint8 (h,w,3)、二值蒙版 (h,w)；输出同尺寸补全后的 RGB uint8。"""
        h, w = img_rgb.shape[:2]
        work_img, work_mask = img_rgb, mask_u8
        scale = 1.0
        long_side = max(h, w)
        if long_side > max_side:
            scale = max_side / float(long_side)
            nw, nh = max(8, int(round(w * scale))), max(8, int(round(h * scale)))
            work_img = cv2.resize(img_rgb, (nw, nh), interpolation=cv2.INTER_AREA)
            work_mask = cv2.resize(mask_u8, (nw, nh), interpolation=cv2.INTER_LINEAR)
            work_mask = np.where(work_mask > 32, 255, 0).astype(np.uint8)

        wh, ww = work_img.shape[:2]
        pad_h = (8 - wh % 8) % 8
        pad_w = (8 - ww % 8) % 8

        img_t = torch.from_numpy(np.ascontiguousarray(work_img)).to(self.device).float().div_(255.0)
        img_t = img_t.permute(2, 0, 1).unsqueeze(0)
        mask_t = torch.from_numpy((work_mask > 0).astype(np.float32)).to(self.device)
        mask_t = mask_t.unsqueeze(0).unsqueeze(0)

        if pad_h or pad_w:
            img_t = F.pad(img_t, (0, pad_w, 0, pad_h), mode="replicate")
            mask_t = F.pad(mask_t, (0, pad_w, 0, pad_h), mode="constant", value=0.0)

        model = self._ensure_model()
        try:
            out_t = model(img_t, mask_t)
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            if max_side > 480:
                return self._infer_crop(img_rgb, mask_u8, max_side=480)
            raise RuntimeError("显存不足：请缩小水印选区后重试")
        if isinstance(out_t, (tuple, list)):
            out_t = out_t[0]
        out = out_t[0].detach().clamp(0, 1).mul(255.0).round().byte().permute(1, 2, 0).cpu().numpy()
        out = out[:wh, :ww]
        if out.shape[2] == 4:
            out = out[:, :, :3]
        if scale != 1.0:
            out = cv2.resize(out, (w, h), interpolation=cv2.INTER_LINEAR)
        return np.ascontiguousarray(out)

    # ---------- 对外 API ----------
    def reconstruct_crop(self, img_rgb: np.ndarray, mask_u8: np.ndarray) -> np.ndarray:
        """只做模型重建（不合成），返回与输入 crop 同尺寸的 RGB uint8 数组。"""
        if img_rgb.dtype != np.uint8:
            img_rgb = np.clip(img_rgb, 0, 255).astype(np.uint8)
        if mask_u8.dtype != np.uint8:
            mask_u8 = np.where(mask_u8 > 0, 255, 0).astype(np.uint8)
        return self._infer_crop(np.ascontiguousarray(img_rgb[:, :, :3]), mask_u8, self.max_side)

    def inpaint_crop(
        self,
        img_rgb: np.ndarray,
        mask_u8: np.ndarray,
        feather: float = 3.0,
    ) -> np.ndarray:
        """修复单块 ROI：蒙版内用 LaMa 结果，蒙版外保留原图并羽化过渡。"""
        if img_rgb.dtype != np.uint8:
            img_rgb = np.clip(img_rgb, 0, 255).astype(np.uint8)
        if mask_u8.dtype != np.uint8:
            mask_u8 = (mask_u8 > 0).astype(np.uint8) * 255
        mask_bin = np.where(mask_u8 > 0, 255, 0).astype(np.uint8)
        if not np.any(mask_bin):
            return img_rgb.copy()
        repaired = self._infer_crop(img_rgb, mask_bin, self.max_side)
        alpha = self._blend_alpha(mask_bin, feather, shape=img_rgb.shape[:2])
        a = alpha[:, :, None].astype(np.float32)
        out = repaired.astype(np.float32) * a + img_rgb.astype(np.float32) * (1.0 - a)
        return np.clip(out, 0, 255).round().astype(np.uint8)

    @staticmethod
    def _blend_alpha(mask_u8: np.ndarray, feather: float, shape: tuple[int, int]) -> np.ndarray:
        mask_f = (mask_u8 > 0).astype(np.float32)
        if feather and feather > 0:
            blurred = cv2.GaussianBlur(mask_f, (0, 0), float(feather))
            # 蒙版内部保持 1，仅在外部形成柔和过渡，避免水印边缘残留
            alpha = np.maximum(mask_f, blurred)
        else:
            alpha = mask_f
        return np.clip(alpha, 0.0, 1.0)

    @staticmethod
    def _compute_rois(mask_u8: np.ndarray, context: int) -> list[tuple[int, int, int, int]]:
        """按连通域生成外扩 ROI，并合并相邻/重叠的框。"""
        h, w = mask_u8.shape[:2]
        n, _labels, stats, _cent = cv2.connectedComponentsWithStats((mask_u8 > 0).astype(np.uint8), 8)
        boxes: list[list[int]] = []
        for i in range(1, n):
            x, y, bw, bh, area = [int(v) for v in stats[i]]
            if area <= 0:
                continue
            x0 = max(0, x - context)
            y0 = max(0, y - context)
            x1 = min(w, x + bw + context)
            y1 = min(h, y + bh + context)
            boxes.append([x0, y0, x1, y1])

        merged: list[list[int]] = []
        for box in boxes:
            changed = True
            while changed:
                changed = False
                rest: list[list[int]] = []
                for other in merged:
                    gap = context // 2
                    if not (
                        box[2] + gap < other[0]
                        or other[2] + gap < box[0]
                        or box[3] + gap < other[1]
                        or other[3] + gap < box[1]
                    ):
                        box = [
                            min(box[0], other[0]),
                            min(box[1], other[1]),
                            max(box[2], other[2]),
                            max(box[3], other[3]),
                        ]
                        changed = True
                    else:
                        rest.append(other)
                merged = rest
            merged.append(box)
        return [tuple(b) for b in merged]  # type: ignore[list-item]

    def inpaint_array(
        self,
        img_rgb: np.ndarray,
        mask_u8: np.ndarray,
        *,
        context: int | None = None,
        feather: float = 3.0,
    ) -> np.ndarray:
        """修复整张图片（只对蒙版外扩的 ROI 做推理）。原地不修改输入。"""
        if img_rgb.dtype != np.uint8:
            img_rgb = np.clip(img_rgb, 0, 255).astype(np.uint8)
        if img_rgb.ndim != 3 or img_rgb.shape[2] < 3:
            raise ValueError("输入必须是 RGB 图片")
        img_rgb = np.ascontiguousarray(img_rgb[:, :, :3])
        h, w = img_rgb.shape[:2]
        if mask_u8.shape[:2] != (h, w):
            mask_u8 = cv2.resize(mask_u8, (w, h), interpolation=cv2.INTER_NEAREST)
        mask_bin = np.where(mask_u8 > 0, 255, 0).astype(np.uint8)
        if not np.any(mask_bin):
            return img_rgb.copy()

        ctx = self.context if context is None else int(context)
        out = img_rgb.copy()
        for x0, y0, x1, y1 in self._compute_rois(mask_bin, max(0, ctx)):
            crop_img = out[y0:y1, x0:x1]
            crop_mask = mask_bin[y0:y1, x0:x1]
            out[y0:y1, x0:x1] = self.inpaint_crop(crop_img, crop_mask, feather=feather)
        return out


def make_rect_mask(
    width: int,
    height: int,
    regions: list[tuple[float, float, float, float]],
    dilate: int = 4,
) -> np.ndarray:
    """由若干 (x, y, w, h) 矩形生成二值蒙版 (0/255)。"""
    mask = np.zeros((height, width), dtype=np.uint8)
    for x, y, w, h in regions:
        x0 = max(0, int(round(min(x, x + w))))
        y0 = max(0, int(round(min(y, y + h))))
        x1 = min(width, int(round(max(x, x + w))))
        y1 = min(height, int(round(max(y, y + h))))
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = 255
    if dilate and dilate > 0 and np.any(mask):
        k = 2 * int(dilate) + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        mask = cv2.dilate(mask, kernel)
    return mask