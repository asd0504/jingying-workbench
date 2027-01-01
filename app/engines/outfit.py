"""AI 换装引擎（离线 SD1.5 Inpainting，仅用于 AI 生成图）。

流程：AI 图确认 → 蒙版指定衣服区域 → 图像+蒙版缩放到 SD1.5 友好分辨率 →
StableDiffusionInpaintPipeline FP16 重绘 → 缩回原尺寸 → 羽化蒙版局部贴回。
"""

from __future__ import annotations

import os
import random
import re
import threading
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.engines import content_safety
from app.engines.common import CancelledError, ProgressFn

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def active_model_key() -> str:
    """当前换装底座：JINGYING_OUTFIT_MODEL > 设置页 QSettings > 默认 sd15-inpaint。"""
    try:
        from app.engines import model_manager

        return model_manager.outfit_model_key()
    except Exception:  # noqa: BLE001
        return os.environ.get("JINGYING_OUTFIT_MODEL", "sd15-inpaint")


def model_dir(key: str | None = None) -> Path:
    key = key or active_model_key()
    if key == "sd15-inpaint":
        env = os.environ.get("JINGYING_SD15_DIR")
        if env:
            return Path(env)
    try:
        from app.engines import model_manager

        return model_manager.model_path(key)
    except Exception:  # noqa: BLE001
        base = os.environ.get("JINGYING_MODEL_DIR")
        root = Path(base) if base else PROJECT_ROOT / "models"
        return root / key


def _model_files(key: str | None = None) -> list[tuple[str, int, str]]:
    from scripts.download_models import model_files

    return model_files(key or active_model_key())


def _required_for(key: str | None = None) -> list[tuple[str, int]]:
    return [(rel, size) for rel, size, _ in _model_files(key)]


_REQUIRED = _required_for("sd15-inpaint")


def missing_model_files(key: str | None = None) -> list[str]:
    use_key = key or active_model_key()
    root = model_dir(use_key)
    missing = []
    for rel, size in _required_for(use_key):
        p = root / rel
        if not p.exists() or p.stat().st_size != size:
            missing.append(rel)
    return missing


def model_ready(key: str | None = None) -> bool:
    return not missing_model_files(key)


def lcm_ready() -> bool:
    try:
        from app.engines import model_manager

        return bool(model_manager.model_status("lcm-lora-sdv1-5", deep=False)["ok"])
    except Exception:  # noqa: BLE001
        return False


def outfit_defaults() -> dict:
    """按显卡档位与是否安装 LCM-LoRA 给出界面默认步数/CFG/分辨率。"""
    from app.runtime.gpu_profile import active_profile

    prof = active_profile()
    key = active_model_key()
    use_lcm = lcm_ready() and key in ("sd15-inpaint", "realisticvision-inpaint")
    if use_lcm:
        steps, guidance = 6, 1.5
    elif key == "sdxl-inpaint":
        steps, guidance = max(18, int(prof["outfit_steps"]) - 2), 6.0
    else:
        steps, guidance = int(prof["outfit_steps"]), float(prof["outfit_guidance"])
    return {
        "model_key": key,
        "model_name": model_info_name(key),
        "lcm": use_lcm,
        "steps": int(steps),
        "guidance": float(guidance),
        "max_side": int(prof["outfit_max_side"]),
        "tier": prof["tier"],
        "tier_label": prof["tier_label"],
        "supports_sdxl": bool(prof.get("supports_sdxl")),
        "override": prof.get("override", "auto"),
    }


def model_info_name(key: str) -> str:
    try:
        from scripts.download_models import model_info

        return model_info(key)["name"]
    except Exception:  # noqa: BLE001
        return key


AI_META_KEYWORDS = (
    "stable diffusion",
    "stable-diffusion",
    "stablediffusion",
    "sdxl",
    "comfyui",
    "automatic1111",
    "novelai",
    "midjourney",
    "dall-e",
    "dalle",
    "dreamina",
    "seedream",
    "seededit",
    "flux",
    "fooocus",
    "invokeai",
    "ai generated",
    "ai-generated",
    "ai生成",
    "即梦",
    "豆包",
    "文心一格",
    "通义万相",
)


def detect_ai_image(path: str | os.PathLike[str]) -> tuple[bool, list[str]]:
    """检查图片元数据中的 AI 生成线索；无元数据不禁止，仅作为提示。"""
    evidence: list[str] = []
    try:
        with Image.open(path) as im:
            info = getattr(im, "info", {}) or {}
            texts: list[str] = []
            for k, v in info.items():
                if isinstance(v, (str, bytes)):
                    try:
                        texts.append(str(v[:2000]))
                    except Exception:
                        pass
            try:
                exif = im.getexif()
                if exif:
                    for tag in (305, 270, 37510, 40092, 40093):  # Software, ImageDescription, UserComment
                        v = exif.get(tag)
                        if isinstance(v, bytes):
                            v = v.decode("utf-8", errors="ignore")
                        if isinstance(v, str) and v.strip():
                            texts.append(v[:2000])
            except Exception:
                pass
            blob = "\n".join(texts).lower()
            for kw in AI_META_KEYWORDS:
                if kw in blob:
                    evidence.append(f"元数据含关键词：{kw}")
                    break
    except Exception:
        pass
    return bool(evidence), evidence


# 常见中文服装词 → 英文（SD1.5 CLIP 对英文更敏感）
_OUTFIT_TERMS = {
    "白色衬衫": "white button-up shirt",
    "白衬衫": "white button-up shirt",
    "衬衫": "shirt",
    "黑色连衣裙": "black dress",
    "白色连衣裙": "white dress",
    "红色连衣裙": "red dress",
    "连衣裙": "dress",
    "长裙": "long dress",
    "短裙": "short skirt",
    "半身裙": "skirt",
    "旗袍": "qipao cheongsam dress",
    "汉服": "traditional chinese hanfu clothing",
    "古风长裙": "traditional chinese hanfu long dress",
    "晚礼服": "elegant evening gown",
    "西装外套": "suit jacket",
    "西装": "tailored suit",
    "风衣": "trench coat",
    "大衣": "coat",
    "外套": "jacket",
    "夹克": "jacket",
    "卫衣": "hoodie",
    "毛衣": "knit sweater",
    "针织衫": "knit sweater",
    "t恤": "t-shirt",
    "T恤": "t-shirt",
    "牛仔裤": "blue jeans",
    "休闲裤": "casual trousers",
    "长裤": "trousers",
    "短裤": "shorts",
    "运动服": "sportswear",
    "运动装": "sportswear",
    "校服": "school uniform",
    "学院风制服": "preppy school uniform style",
    "职业装": "formal office wear",
    "睡衣": "pajamas",
    "泳衣": "swimsuit",
    "白色": "white",
    "黑色": "black",
    "红色": "red",
    "蓝色": "blue",
    "粉色": "pink",
    "紫色": "purple",
    "绿色": "green",
    "黄色": "yellow",
    "灰色": "grey",
    "米色": "beige",
    "棕色": "brown",
    "牛仔": "denim",
    "蕾丝": "lace",
    "丝绸": "silk",
    "针织": "knit",
    "宽松": "loose fit",
    "修身": "slim fit",
    "长袖": "long sleeve",
    "短袖": "short sleeve",
    "无袖": "sleeveless",
    "碎花": "floral pattern",
    "格子": "plaid",
    "条纹": "striped",
}


def translate_outfit_description(text: str) -> str:
    """把中文服装描述尽量转成英文关键词；保留未识别内容。"""
    s = (text or "").strip()
    if not s:
        return ""
    if not re.search(r"[\u4e00-\u9fff]", s):
        return s
    # 长词优先替换
    for zh in sorted(_OUTFIT_TERMS, key=len, reverse=True):
        en = _OUTFIT_TERMS[zh]
        if zh in s:
            s = s.replace(zh, f" {en} ")
    s = re.sub(r"[\u4e00-\u9fff]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" ,，。")
    return s


def build_outfit_prompts(user_text: str, negative_extra: str = "") -> tuple[str, str]:
    desc = translate_outfit_description(user_text) or "fashionable casual outfit"
    prompt = (
        f"wearing {desc}, replace the clothing in the masked area, detailed fabric and folds, "
        "natural lighting, high quality, photorealistic, sharp focus, keep face, hairstyle, "
        "body pose and background unchanged"
    )
    negative = (
        "lowres, bad anatomy, bad hands, extra fingers, deformed, blurry, watermark, text, logo, "
        "changed face, changed hairstyle, changed background, nude, nsfw, extra limbs"
    )
    if negative_extra.strip():
        negative = f"{negative}, {negative_extra.strip()}"
    return prompt, negative


def _round_multiple(v: float, m: int = 8) -> int:
    return max(m, int(round(v / m)) * m)


def _fit_target_size(width: int, height: int, max_side: int = 768) -> tuple[int, int]:
    """保持比例并缩到 SD1.5 显存友好的分辨率（8 的倍数）。"""
    scale = min(1.0, max_side / max(width, height))
    tw = _round_multiple(width * scale)
    th = _round_multiple(height * scale)
    # 防止极端比例导致过小
    tw = max(384, tw)
    th = max(384, th)
    return tw, th


_PIPELINE = None
_PIPELINE_MODE = None
_PIPELINE_SIG = None
_PIPELINE_LCM_ACTIVE = False
_PIPELINE_NOTE = ""


def _lcm_dir() -> Path:
    from app.engines import model_manager

    return model_manager.model_path("lcm-lora-sdv1-5")


def _get_pipeline():
    global _PIPELINE, _PIPELINE_MODE, _PIPELINE_SIG, _PIPELINE_LCM_ACTIVE, _PIPELINE_NOTE
    import torch
    from app.runtime.gpu_profile import active_profile

    key = active_model_key()
    lcm_ok = lcm_ready() and key in ("sd15-inpaint", "realisticvision-inpaint")
    sig = (key, lcm_ok, torch.cuda.is_available(), os.environ.get("JINGYING_GPU_PROFILE", ""))
    if _PIPELINE is not None and _PIPELINE_SIG == sig:
        return _PIPELINE
    if _PIPELINE is not None:
        _reset_pipeline()

    root = model_dir(key)
    if not model_ready(key):
        missing = missing_model_files(key)
        name = model_info_name(key)
        raise RuntimeError(
            f"{name} 模型不完整，请在「设置与模型」页按需下载对应模型包。\n"
            f"缺失：{', '.join(missing[:4])}{'…' if len(missing) > 4 else ''}"
        )
    prof = active_profile()
    from scripts.download_models import model_info

    meta = model_info(key)
    variant = meta.get("variant")
    dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    _PIPELINE_NOTE = ""

    if key == "sdxl-inpaint":
        if not (torch.cuda.is_available() and prof.get("supports_sdxl")):
            raise RuntimeError(
                "SDXL Inpainting 需要 CUDA 且显存 ≥ 8GB（建议 RTX 5060 桌面端/5060 Laptop 等高档显卡）。"
                "当前设备不满足，请在设置页改用 SD1.5 或 RealisticVision。"
            )
        from diffusers import StableDiffusionXLInpaintPipeline

        pipe = StableDiffusionXLInpaintPipeline.from_pretrained(
            str(root),
            torch_dtype=dtype,
            variant=variant,
            local_files_only=True,
            add_watermarker=False,
        )
        # 8GB 显存下 SDXL 需要把子模块按需放到 GPU，避免一次占满
        try:
            pipe.enable_model_cpu_offload()
            _PIPELINE_MODE = "cuda_offload"
        except Exception:  # noqa: BLE001
            pipe = pipe.to("cuda")
            _PIPELINE_MODE = "cuda"
    else:
        from diffusers import StableDiffusionInpaintPipeline

        pipe = StableDiffusionInpaintPipeline.from_pretrained(
            str(root),
            torch_dtype=dtype,
            variant=variant,
            safety_checker=None,
            feature_extractor=None,
            requires_safety_checker=False,
            local_files_only=True,
        )
        if torch.cuda.is_available():
            pipe = pipe.to("cuda")
            _PIPELINE_MODE = "cuda"
        else:
            _PIPELINE_MODE = "cpu"
            # CPU 内存/速度受限时才开启注意力切分；CUDA 上开启 "max" 会把速度拖慢几十倍
            try:
                pipe.enable_attention_slicing("max")
            except Exception:  # noqa: BLE001
                pass

    if torch.cuda.is_available():
        try:
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.allow_tf32 = True
        except Exception:  # noqa: BLE001
            pass

    _PIPELINE_LCM_ACTIVE = False
    if lcm_ok:
        try:
            from diffusers import LCMScheduler

            pipe.load_lora_weights(str(_lcm_dir()), weight_name="pytorch_lora_weights.safetensors")
            pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
            try:
                pipe.fuse_lora()
            except Exception:  # noqa: BLE001
                pass
            _PIPELINE_LCM_ACTIVE = True
            _PIPELINE_NOTE = "LCM-LoRA 加速已启用（建议 4–8 步，CFG 1.0–2.0）"
        except Exception as exc:  # noqa: BLE001
            _PIPELINE_LCM_ACTIVE = False
            _PIPELINE_NOTE = f"LCM-LoRA 加载失败，已回退默认调度器：{exc}"

    try:
        pipe.vae.enable_slicing()
    except Exception:  # noqa: BLE001
        pass
    try:
        pipe.vae.enable_tiling()
    except Exception:  # noqa: BLE001
        pass
    try:
        pipe.set_progress_bar_config(disable=True)
    except Exception:  # noqa: BLE001
        pass
    _PIPELINE = pipe
    _PIPELINE_SIG = sig
    return pipe


def _reset_pipeline() -> None:
    global _PIPELINE, _PIPELINE_MODE, _PIPELINE_SIG, _PIPELINE_LCM_ACTIVE, _PIPELINE_NOTE
    _PIPELINE = None
    _PIPELINE_MODE = None
    _PIPELINE_SIG = None
    _PIPELINE_LCM_ACTIVE = False
    _PIPELINE_NOTE = ""
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


def get_outfit_pipeline_for_offscreen():
    """供测试/诊断使用。"""
    return _get_pipeline()


def pipeline_runtime_info() -> dict:
    """当前已加载换装管线的运行信息（用于界面提示）。"""
    return {
        "mode": _PIPELINE_MODE,
        "lcm": bool(_PIPELINE_LCM_ACTIVE),
        "note": _PIPELINE_NOTE,
        "loaded": _PIPELINE is not None,
    }


def inpaint_outfit(
    rgb: np.ndarray,
    mask: np.ndarray,
    user_text: str,
    *,
    negative_prompt: str = "",
    steps: int | None = None,
    guidance: float | None = None,
    seed: int | None = None,
    max_side: int | None = None,
    feather: float = 4.0,
    progress_cb: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """在蒙版内按文字描述换装，蒙版外尽量保持原像素。返回 {'rgb': arr, 'seed': int, 'prompt': str, 'negative': str}。"""
    defaults = outfit_defaults()
    if steps is None:
        steps = defaults["steps"]
    if guidance is None:
        guidance = defaults["guidance"]
    if max_side is None:
        max_side = defaults["max_side"]
    steps = int(steps)
    guidance = float(guidance)
    key = defaults["model_key"]
    if rgb is None or rgb.ndim != 3:
        raise ValueError("缺少原图")
    h, w = rgb.shape[:2]
    m = (np.asarray(mask) > 127).astype(np.uint8) * 255
    if m.shape[:2] != (h, w):
        m = cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST)
    if int(m.sum()) < 255 * 20:
        raise ValueError("请先用画笔涂抹要更换的衣服区域（蒙版太小）")
    text = (user_text or "").strip()
    if not text:
        raise ValueError("请输入服装描述（例如：白色衬衫、黑色连衣裙）")
    content_safety.ensure_prompt_allowed(text)
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")

    import torch

    prompt, negative = build_outfit_prompts(text, negative_prompt)
    if seed is None or int(seed) < 0:
        seed = random.randint(1, 2**31 - 1)
    seed = int(seed)

    pipe = _get_pipeline()
    device = "cuda" if torch.cuda.is_available() else "cpu"

    pil_orig = Image.fromarray(np.ascontiguousarray(rgb), mode="RGB")
    pil_mask = Image.fromarray(m, mode="L")

    last_err: Exception | None = None
    base_side = int(max(384, max_side))
    size_candidates: list[int] = [base_side]
    for v in (640, 512, 384):
        if v < base_side and v not in size_candidates:
            size_candidates.append(v)
    for max_side_try in size_candidates:
        tw, th = _fit_target_size(w, h, max_side_try)
        if progress_cb:
            progress_cb(0, f"准备换装：缩放至 {tw}×{th}，共 {steps} 步…")
        img_in = pil_orig.resize((tw, th), Image.Resampling.LANCZOS)
        mask_in = pil_mask.resize((tw, th), Image.Resampling.NEAREST)
        gen = torch.Generator(device=device).manual_seed(seed)

        def on_step(pipeline, step, timestep, callback_kwargs):
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError("已取消")
            pct = int((step + 1) * 100 / max(1, int(steps)))
            if progress_cb:
                progress_cb(pct, f"正在重绘服装：{step + 1}/{steps} 步")
            return callback_kwargs

        try:
            with torch.inference_mode():
                out = pipe(
                    prompt=prompt,
                    negative_prompt=negative,
                    image=img_in,
                    mask_image=mask_in,
                    height=th,
                    width=tw,
                    num_inference_steps=int(steps),
                    guidance_scale=float(guidance),
                    generator=gen,
                    callback_on_step_end=on_step,
                )
            result_small = out.images[0].convert("RGB")
            result_full = result_small.resize((w, h), Image.Resampling.LANCZOS)
            new_arr = np.asarray(result_full, dtype=np.uint8).copy()

            # 蒙版微扩 + 羽化，只把重绘区域自然贴回原图
            d = 3
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * d + 1, 2 * d + 1))
            dil = cv2.dilate(m, kernel, iterations=1)
            alpha = cv2.GaussianBlur(dil.astype(np.float32) / 255.0, (0, 0), max(0.1, float(feather)))
            alpha = np.clip(alpha, 0.0, 1.0) * (dil > 0).astype(np.float32)
            alpha3 = alpha[:, :, None]
            composed = rgb.astype(np.float32) * (1.0 - alpha3) + new_arr.astype(np.float32) * alpha3
            final = np.clip(composed, 0, 255).round().astype(np.uint8)
            # 生成内容审查：SD1.5 safety_checker 就绪时复核最终成图
            review_mode = "prompt_rule"
            if content_safety.safety_model_files_ready():
                try:
                    rev = content_safety.review_images_if_available([Image.fromarray(final, mode="RGB")])
                    if rev.get("available"):
                        review_mode = "prompt_rule+sd15_safety_checker"
                        if int(rev.get("flagged_count", 0)) > 0:
                            raise content_safety.ContentBlockedError(
                                "换装结果未通过模型本体内容审查（SD1.5 safety_checker），已拦截且未保存。"
                            )
                except content_safety.ContentBlockedError:
                    raise
                except Exception:  # noqa: BLE001
                    review_mode = "prompt_rule"
            if progress_cb:
                progress_cb(100, "换装完成")
            return {
                "rgb": final,
                "seed": seed,
                "prompt": prompt,
                "negative": negative,
                "size": (tw, th),
                "model": key,
                "lcm": bool(_PIPELINE_LCM_ACTIVE),
                "content_review": review_mode,
            }
        except CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            msg = str(exc).lower()
            is_oom = "out of memory" in msg or "cuda" in msg and "memory" in msg
            if is_oom and torch.cuda.is_available():
                torch.cuda.empty_cache()
                _reset_pipeline()
                pipe = _get_pipeline()
                continue
            if "out of memory" in msg:
                continue
            raise
    raise RuntimeError(f"换装生成失败：{last_err}")