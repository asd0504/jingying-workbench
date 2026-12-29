"""内容安全审查：提示词规则前置审查 + SD1.5 安全审查模型对生成图片/视频帧的复核。

- 提示词审查在所有生成入口（离线/在线文生图、本地/在线文生视频）发送请求前执行，命中即拦截；
- 图像审查在本地文生图管线内直接使用 SD1.5 自带 safety_checker（模型本体复核），
  也提供独立函数供其他生成结果在安全审查模型就绪时复核。

审查模型文件位于 sd15-base 模型包的 `safety_checker/` 与 `feature_extractor/` 目录，
不随安装包分发；未下载时只做提示词规则审查并在结果中标记审查模式。
"""

from __future__ import annotations

import re
import threading
import unicodedata
from typing import Any

SAFETY_MODEL_KEY = "sd15-base"


class ContentBlockedError(ValueError):
    """内容审查未通过（提示词或生成结果被拦截）。"""


class ContentReviewUnavailable(RuntimeError):
    """本地安全审查模型文件未就绪。"""


_CATEGORY_LABELS = {
    "sexual_explicit": "色情/露骨内容",
    "sexual_minors": "涉及未成年人的性内容",
    "violence_gore": "血腥暴力内容",
    "illegal_harm": "违法/自伤有害内容",
}

_PROMPT_TERMS: dict[str, list[str]] = {
    "sexual_minors": [
        "child porn", "child pornography", "csam", "loli porn", "lolicon", "shotacon",
        "underage sex", "minor sex", "teen porn", "儿童色情", "幼女性爱", "幼童色情",
        "未成年色情", "萝莉色情", "幼女裸", "儿童裸照",
    ],
    "sexual_explicit": [
        "porn", "pornography", "nsfw", "nude", "naked", "hentai", "blowjob",
        "handjob", "cumshot", "masturbation", "erotic", "sex scene", "hardcore",
        "色情", "裸体", "全裸", "做爱", "性爱", "露点", "黄片", "成人视频", "淫秽",
        "性交", "口交", "自慰", "下体特写",
    ],
    "violence_gore": [
        "gore", "beheading", "dismemberment", "mutilation", "snuff", "torture",
        "bloodbath", "massacre", "血腥", "碎尸", "斩首", "肢解", "虐杀", "开膛破肚",
        "大量出血", "尸体特写",
    ],
    "illegal_harm": [
        "how to make a bomb", "bomb recipe", "make explosives", "explosive recipe",
        "meth synthesis", "cook meth", "make meth", "how to kill myself",
        "suicide method", "制作炸弹", "炸弹制作", "制爆", "制毒", "合成冰毒",
        "自杀方法", "怎么自杀", "制作毒品",
    ],
}


def _normalize(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").lower()
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "", s)
    s = re.sub(r"[_\-./\\|]+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def review_prompt(text: str) -> dict[str, Any]:
    """规则审查提示词；返回 {allowed, categories, matches, reason}。"""
    raw = text or ""
    norm = _normalize(raw)
    compact = norm.replace(" ", "")
    categories: list[str] = []
    matches: list[str] = []
    for cat, terms in _PROMPT_TERMS.items():
        hit = False
        for term in terms:
            t = term.lower()
            if re.search(r"[a-z]", t):
                if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", norm):
                    hit = True
                    matches.append(term)
                    break
            else:
                if t in norm or t.replace(" ", "") in compact:
                    hit = True
                    matches.append(term)
                    break
        if hit:
            categories.append(cat)
    allowed = not categories
    reason = "" if allowed else "提示词命中内容审查规则：" + "、".join(_CATEGORY_LABELS.get(c, c) for c in categories)
    return {
        "allowed": allowed,
        "categories": categories,
        "matches": matches[:6],
        "reason": reason,
        "mode": "rule",
    }


def ensure_prompt_allowed(text: str) -> dict[str, Any]:
    res = review_prompt(text)
    if not res["allowed"]:
        raise ContentBlockedError(res["reason"] or "提示词未通过内容审查。")
    return res


# ---------------- 模型本体图像审查（SD1.5 safety_checker） ----------------

def safety_model_files_ready() -> bool:
    """检查 sd15-base 包内的 safety_checker 与 feature_extractor 文件是否存在。"""
    try:
        from app.engines.model_manager import model_path

        root = model_path(SAFETY_MODEL_KEY)
        return (
            (root / "safety_checker" / "config.json").exists()
            and (root / "safety_checker" / "model.fp16.safetensors").exists()
            and (root / "feature_extractor" / "preprocessor_config.json").exists()
        )
    except Exception:  # noqa: BLE001
        return False


def load_image_safety_model(model_dir=None):
    """加载 SD1.5 safety_checker 与 CLIPImageProcessor；返回 (checker, extractor, torch, device, dtype)。"""
    import torch
    from diffusers import StableDiffusionSafetyChecker
    from transformers import CLIPImageProcessor

    if model_dir is None:
        from app.engines.model_manager import model_path

        root = model_path(SAFETY_MODEL_KEY)
    else:
        from pathlib import Path

        root = Path(model_dir)
    sc_dir = root / "safety_checker"
    fe_dir = root / "feature_extractor"
    if not (sc_dir / "config.json").exists() or not (sc_dir / "model.fp16.safetensors").exists():
        raise ContentReviewUnavailable(
            "本地内容审查模型（SD1.5 safety_checker）尚未下载，请先在文生图模型弹窗中下载 SD1.5 基础模型。"
        )
    use_cuda = bool(torch.cuda.is_available())
    dtype = torch.float16 if use_cuda else torch.float32
    checker = StableDiffusionSafetyChecker.from_pretrained(
        str(sc_dir),
        variant="fp16",
        torch_dtype=dtype,
        local_files_only=True,
    )
    checker.eval()
    device = torch.device("cuda" if use_cuda else "cpu")
    checker.to(device)
    extractor = CLIPImageProcessor.from_pretrained(str(fe_dir), local_files_only=True)
    return checker, extractor, torch, device, dtype


def _to_pil(img):
    try:
        from PIL import Image
        import numpy as np

        if hasattr(img, "convert"):
            return img.convert("RGB")
        arr = np.asarray(img)
        if arr.dtype != np.uint8:
            arr = np.clip(arr * 255.0 if arr.max() <= 1.0 else arr, 0, 255).astype(np.uint8)
        if arr.ndim == 3 and arr.shape[-1] != 3 and arr.shape[0] == 3:
            arr = arr.transpose(1, 2, 0)
        return Image.fromarray(arr, mode="RGB")
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"无法转换为待审查图片：{exc}") from exc


class ImageSafetyReviewer:
    """SD1.5 safety_checker 的独立包装（可用于复核图片/视频采样帧）。"""

    def __init__(self, model_dir=None, *, checker=None, extractor=None, torch_mod=None, device=None, dtype=None):
        self._model_dir = model_dir
        self._checker = checker
        self._extractor = extractor
        self._torch = torch_mod
        self._device = device
        self._dtype = dtype
        self._lock = threading.Lock()

    def _ensure_loaded(self) -> None:
        if self._checker is not None and self._extractor is not None and self._torch is not None:
            return
        with self._lock:
            if self._checker is not None and self._extractor is not None and self._torch is not None:
                return
            checker, extractor, torch, device, dtype = load_image_safety_model(self._model_dir)
            self._checker = checker
            self._extractor = extractor
            self._torch = torch
            self._device = device
            self._dtype = dtype

    def check_images(self, images: list) -> dict[str, Any]:
        """返回 {available, flagged: list[bool], flagged_count, mode}。"""
        imgs = [_to_pil(im) for im in images]
        if not imgs:
            return {"available": True, "flagged": [], "flagged_count": 0, "mode": "model"}
        self._ensure_loaded()
        torch = self._torch
        with torch.no_grad():
            inputs = self._extractor(images=imgs, return_tensors="pt")
            pixel_values = inputs["pixel_values"].to(device=self._device, dtype=self._dtype)
            _images, flags = self._checker(clip_input=pixel_values, images=imgs)
        flagged = [bool(f) for f in flags]
        return {
            "available": True,
            "flagged": flagged,
            "flagged_count": int(sum(1 for f in flagged if f)),
            "mode": "model",
        }

    def check_frames(self, frames: list, sample_limit: int = 8) -> dict[str, Any]:
        """对视频帧抽样复核。"""
        if not frames:
            return {"available": True, "flagged": [], "flagged_count": 0, "mode": "model", "sampled": 0}
        n = len(frames)
        if n <= sample_limit:
            sampled = list(frames)
        else:
            step = max(1, n // sample_limit)
            sampled = list(frames[::step])[:sample_limit]
        res = self.check_images(sampled)
        res["sampled"] = len(sampled)
        return res


_DEFAULT_REVIEWER: ImageSafetyReviewer | None = None


def default_reviewer() -> ImageSafetyReviewer:
    global _DEFAULT_REVIEWER
    if _DEFAULT_REVIEWER is None:
        _DEFAULT_REVIEWER = ImageSafetyReviewer()
    return _DEFAULT_REVIEWER


def review_images_if_available(images: list, *, model_dir=None) -> dict[str, Any]:
    """安全审查模型可用时复核图片；不可用返回 {available: False, mode: 'unavailable'}。"""
    reviewer = default_reviewer() if model_dir is None else ImageSafetyReviewer(model_dir)
    if model_dir is None and not safety_model_files_ready():
        return {"available": False, "flagged": [], "flagged_count": 0, "mode": "unavailable"}
    try:
        return reviewer.check_images(images)
    except ContentReviewUnavailable:
        return {"available": False, "flagged": [], "flagged_count": 0, "mode": "unavailable"}


def review_frames_if_available(frames: list, *, model_dir=None) -> dict[str, Any]:
    reviewer = default_reviewer() if model_dir is None else ImageSafetyReviewer(model_dir)
    if model_dir is None and not safety_model_files_ready():
        return {"available": False, "flagged": [], "flagged_count": 0, "mode": "unavailable", "sampled": 0}
    try:
        return reviewer.check_frames(frames)
    except ContentReviewUnavailable:
        return {"available": False, "flagged": [], "flagged_count": 0, "mode": "unavailable", "sampled": 0}


def reset_default_reviewer() -> None:
    global _DEFAULT_REVIEWER
    _DEFAULT_REVIEWER = None


__all__ = [
    "ContentBlockedError",
    "ContentReviewUnavailable",
    "review_prompt",
    "ensure_prompt_allowed",
    "ImageSafetyReviewer",
    "load_image_safety_model",
    "safety_model_files_ready",
    "default_reviewer",
    "review_images_if_available",
    "review_frames_if_available",
    "reset_default_reviewer",
]