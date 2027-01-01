"""授权人脸增强（CodeFormer）。

功能边界：
- 仅用于用户拥有版权、已获肖像授权或本人的低清/老照片人脸增强；
- CodeFormer 是生成式模型，输出是“合理推测”的人脸，不是被破坏像素的原始还原；
- 不提供绕过隐私遮挡、去除他人马赛克或伪造身份的能力。

实现使用 YuNet 的 5 个关键点做相似变换对齐，避免额外下载 facexlib 的检测/解析权重；
贴回时使用羽化椭圆掩码，因此边界效果不如官方人脸解析模型，但依赖和磁盘占用更小。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from app.engines.common import CancelledError
from app.engines.privacy import load_image, save_image

FACE_SIZE = 512

# FFHQ 512×512 标准五点模板（右眼、左眼、鼻尖、右嘴角、左嘴角）。
FFHQ_TEMPLATE = np.array(
    [
        [192.98138, 239.94708],
        [318.90277, 240.19360],
        [256.63416, 314.01935],
        [201.26117, 371.10363],
        [313.08905, 371.12473],
    ],
    dtype=np.float32,
)


@dataclass
class FaceLandmark:
    box: tuple[float, float, float, float]
    landmarks: np.ndarray
    score: float = 1.0


def yunet_model_path() -> Path:
    env = os.environ.get("JINGYING_YUNET_PATH", "").strip()
    if env:
        return Path(env)
    from app.engines.model_manager import model_path

    return model_path("yunet-face")


def detect_face_landmarks(
    rgb: np.ndarray,
    *,
    model_file: str | Path | None = None,
    score_threshold: float = 0.6,
) -> list[FaceLandmark]:
    """用 YuNet 检测人脸并返回五点关键点；没有模型时抛出 FileNotFoundError。"""
    if rgb is None or getattr(rgb, "ndim", 0) != 3 or rgb.shape[0] < 16 or rgb.shape[1] < 16:
        return []
    path = Path(model_file) if model_file is not None else yunet_model_path()
    if not path.exists():
        raise FileNotFoundError(
            "人脸关键点模型尚未下载：请先下载 YuNet 人脸检测模型后再使用 CodeFormer。"
        )

    h, w = rgb.shape[:2]
    detector = cv2.FaceDetectorYN.create(
        str(path), "", (w, h), float(score_threshold), 0.3, 100
    )
    try:
        _ret, faces = detector.detect(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    finally:
        # OpenCV Python 对象无需显式 close；保留 try/finally 仅用于未来资源释放。
        pass
    if faces is None:
        return []

    results: list[FaceLandmark] = []
    for row in faces:
        values = [float(v) for v in row[:15]]
        x, y, bw, bh = values[:4]
        score = values[14] if len(values) >= 15 else 1.0
        if score < score_threshold or bw < 12 or bh < 12:
            continue
        landmarks = np.array(values[4:14], dtype=np.float32).reshape(5, 2)
        results.append(
            FaceLandmark(
                box=(max(0.0, x), max(0.0, y), float(bw), float(bh)),
                landmarks=landmarks,
                score=score,
            )
        )
    results.sort(key=lambda f: f.box[2] * f.box[3], reverse=True)
    return results


def estimate_face_transform(landmarks: np.ndarray) -> np.ndarray:
    """估计原图到 512×512 FFHQ 对齐人脸的 2×3 相似变换矩阵。"""
    src = np.asarray(landmarks, dtype=np.float32).reshape(5, 2)
    matrix, _inliers = cv2.estimateAffinePartial2D(
        src,
        FFHQ_TEMPLATE,
        method=cv2.LMEDS,
        refineIters=20,
    )
    if matrix is None:
        matrix, _inliers = cv2.estimateAffine2D(src, FFHQ_TEMPLATE)
    if matrix is None:
        raise ValueError("无法估计人脸对齐变换")
    return matrix.astype(np.float32)


def align_face(rgb: np.ndarray, matrix: np.ndarray, size: int = FACE_SIZE) -> np.ndarray:
    return cv2.warpAffine(
        rgb,
        matrix,
        (size, size),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT_101,
    )


def _feathered_face_mask(size: int = FACE_SIZE) -> np.ndarray:
    mask = np.zeros((size, size), dtype=np.float32)
    center = (int(size * 0.5), int(size * 0.535))
    axes = (int(size * 0.345), int(size * 0.425))
    cv2.ellipse(mask, center, axes, 0, 0, 360, 1.0, thickness=-1)
    ksize = max(21, int(size * 0.075) | 1)
    mask = cv2.GaussianBlur(mask, (ksize, ksize), 0)
    return np.clip(mask, 0.0, 1.0)


def paste_aligned_face(
    original_rgb: np.ndarray,
    restored_aligned_rgb: np.ndarray,
    matrix: np.ndarray,
) -> np.ndarray:
    """把 512 对齐修复结果逆变换贴回原图，并使用羽化掩码融合。"""
    h, w = original_rgb.shape[:2]
    inverse = cv2.invertAffineTransform(matrix)
    warped = cv2.warpAffine(
        restored_aligned_rgb,
        inverse,
        (w, h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT_101,
    )
    mask_aligned = (_feathered_face_mask(restored_aligned_rgb.shape[0]) * 255).astype(np.uint8)
    mask = cv2.warpAffine(
        mask_aligned,
        inverse,
        (w, h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    ).astype(np.float32) / 255.0
    mask = mask[..., None]
    base = original_rgb.astype(np.float32)
    patch = warped.astype(np.float32)
    merged = base * (1.0 - mask) + patch * mask
    return np.clip(merged, 0, 255).astype(np.uint8)


class CodeFormerRestorer:
    """CodeFormer 延迟加载器；首次推理才导入 torch 和网络结构。"""

    def __init__(self, weights_path: str | Path, *, device: str | None = None) -> None:
        self.weights_path = Path(weights_path)
        if not self.weights_path.exists():
            raise FileNotFoundError(f"CodeFormer 权重不存在：{self.weights_path}")
        self._device_name = device
        self._device = None
        self._model = None

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        try:
            import torch
        except ImportError as exc:  # pragma: no cover - 运行环境固定有 torch
            raise RuntimeError("缺少 PyTorch，无法运行 CodeFormer。") from exc

        from app.engines.vendor.codeformer_arch import CodeFormer

        if self._device_name:
            device = torch.device(self._device_name)
        else:
            device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        try:
            checkpoint = torch.load(
                str(self.weights_path), map_location="cpu", weights_only=True
            )
        except TypeError:  # 旧版 PyTorch 不支持 weights_only
            checkpoint = torch.load(str(self.weights_path), map_location="cpu")
        state = checkpoint.get("params_ema") if isinstance(checkpoint, dict) else None
        if state is None and isinstance(checkpoint, dict):
            state = checkpoint.get("params")
        if state is None:
            state = checkpoint
        model = CodeFormer(
            dim_embd=512,
            codebook_size=1024,
            n_head=8,
            n_layers=9,
            connect_list=["32", "64", "128", "256"],
        )
        missing, unexpected = model.load_state_dict(state, strict=False)
        # 官方 checkpoint 可能带判别器/训练期参数；推理主干缺失才视为失败。
        important_missing = [k for k in missing if not k.startswith(("discriminator", "optimizer"))]
        if important_missing:
            raise RuntimeError(f"CodeFormer 权重缺少关键参数：{important_missing[:5]}")
        model.to(device)
        model.eval()
        self._device = device
        self._model = model
        return model

    def restore_aligned(self, aligned_rgb: np.ndarray, fidelity: float = 0.5) -> np.ndarray:
        model = self._ensure_model()
        import torch

        fidelity = float(min(1.0, max(0.0, fidelity)))
        image = aligned_rgb.astype(np.float32) / 255.0
        image = (image - 0.5) / 0.5
        tensor = torch.from_numpy(image.transpose(2, 0, 1)).unsqueeze(0)
        tensor = tensor.to(self._device)
        with torch.inference_mode():
            output = model(tensor, w=fidelity, adain=True)[0]
        output = output[0].detach().float().cpu().numpy().transpose(1, 2, 0)
        output = np.clip((output + 1.0) * 127.5, 0, 255).astype(np.uint8)
        return output


def restore_image_array(
    rgb: np.ndarray,
    restorer: CodeFormerRestorer,
    *,
    fidelity: float = 0.5,
    face_detector: Callable[..., list[FaceLandmark]] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event=None,
) -> tuple[np.ndarray, list[FaceLandmark]]:
    """对 RGB 图像中的所有人脸执行 CodeFormer 增强，返回新数组和人脸列表。"""
    detector = face_detector or detect_face_landmarks
    faces = detector(rgb)
    if not faces:
        raise ValueError("未检测到可修复的人脸；请使用清晰正脸图片，或先下载 YuNet 模型。")

    result = rgb.copy()
    total = len(faces)
    for index, face in enumerate(faces):
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")
        if progress_cb is not None:
            progress_cb(index, total, f"正在增强第 {index + 1}/{total} 张人脸")
        matrix = estimate_face_transform(face.landmarks)
        aligned = align_face(result, matrix)
        restored = restorer.restore_aligned(aligned, fidelity=fidelity)
        result = paste_aligned_face(result, restored, matrix)
    if progress_cb is not None:
        progress_cb(total, total, "人脸增强完成")
    return result, faces


def restore_image_file(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    weights_path: str | os.PathLike[str],
    *,
    fidelity: float = 0.5,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event=None,
) -> dict:
    """读取图片、检测并增强人脸，另存为新文件；保留 alpha 通道。"""
    src = Path(input_path)
    dst = Path(output_path)
    if not src.exists():
        raise FileNotFoundError(f"输入文件不存在：{src}")
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原图相同，请另存为新文件")

    rgb, alpha, _format = load_image(src)
    restorer = CodeFormerRestorer(weights_path)
    result, faces = restore_image_array(
        rgb,
        restorer,
        fidelity=fidelity,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )
    saved = save_image(dst, result, alpha=alpha, quality=95)
    return {
        "output": str(saved),
        "faces": len(faces),
        "fidelity": float(fidelity),
        "model": "codeformer-v010",
        "notice": "AI 生成式人脸增强结果，不是原始影像还原。",
    }


__all__ = [
    "FACE_SIZE",
    "FFHQ_TEMPLATE",
    "FaceLandmark",
    "CodeFormerRestorer",
    "align_face",
    "detect_face_landmarks",
    "estimate_face_transform",
    "paste_aligned_face",
    "restore_image_array",
    "restore_image_file",
    "yunet_model_path",
]
