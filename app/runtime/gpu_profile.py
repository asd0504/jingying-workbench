"""显卡档位与显存自适应配置。

按实际显存分档（而不是只认型号），覆盖 NVIDIA 4GB / 6GB / 8GB / 12GB / 16GB / 24GB
六档显存（RTX 3050 Laptop 4G/6G、4050 Laptop 6G、5060 8G 桌面端/笔记本、
3060 12G、4060Ti/4080 16G、3090/4090 24G 等）。旧版 low/mid/high 三档继续保留
给已有引擎使用，同时增加 v4/v6/v8/v12/v16/v24 显存档位与模型推荐。

可通过环境变量 JINGYING_GPU_PROFILE=auto|low|mid|high|v4|v6|v8|v12|v16|v24
或设置页手动覆盖。
"""

from __future__ import annotations

import os
import threading
from typing import Any

from app.runtime.device import query_nvidia_smi
from app.runtime.paths import APP, ORG, SETTINGS_KEY_MODEL_DIR  # noqa: F401

ENV_PROFILE = "JINGYING_GPU_PROFILE"
SETTINGS_KEY_GPU_PROFILE = "gpuProfile"

# 旧版三档默认推理参数（引擎按需读取，保持兼容）
PROFILES: dict[str, dict] = {
    "low": {
        "label": "低档",
        "range": "≤ 4.5 GB",
        "lama_max_side": 720,
        "outfit_max_side": 512,
        "outfit_steps": 18,
        "outfit_guidance": 7.0,
        "recommended_models": ["lama", "sd15-inpaint", "lcm-lora-sdv1-5"],
        "notes": "优先 512px 换装；显存不足时自动降到 448/384；建议搭配 LCM-LoRA（4–8 步加速）。",
    },
    "mid": {
        "label": "中档",
        "range": "5–7.5 GB",
        "lama_max_side": 960,
        "outfit_max_side": 640,
        "outfit_steps": 22,
        "outfit_guidance": 7.0,
        "recommended_models": ["lama", "sd15-inpaint", "lcm-lora-sdv1-5", "realisticvision-inpaint"],
        "notes": "默认 SD1.5 640px/22 步；可选 LCM-LoRA 加速或 RealisticVision 写实包；不建议 SDXL。",
    },
    "high": {
        "label": "高档",
        "range": "≥ 8 GB",
        "lama_max_side": 1280,
        "outfit_max_side": 768,
        "outfit_steps": 26,
        "outfit_guidance": 7.0,
        "recommended_models": [
            "lama",
            "sd15-inpaint",
            "lcm-lora-sdv1-5",
            "realisticvision-inpaint",
            "sdxl-inpaint",
        ],
        "notes": "默认 768px/26 步；可选 RealisticVision 写实包；≥8GB 可实验性使用 SDXL 高质包（开启 CPU offload）。",
    },
}

# NVIDIA 4–24GB 显存档位（覆盖桌面端与 Laptop）
VRAM_TIERS: dict[str, dict] = {
    "v4": {
        "label": "4GB 档",
        "range": "≤ 4.5 GB",
        "min_gb": 0.0,
        "max_gb": 4.5,
        "legacy": "low",
        "lama_max_side": 720,
        "outfit_max_side": 512,
        "outfit_steps": 18,
        "recommended_models": ["lama", "sd15-inpaint", "lcm-lora-sdv1-5"],
        "image": ["SD1.5 + LCM-LoRA", "SDXL-Lightning（offload）", "Z-Image-Turbo GGUF（offload，慢）"],
        "video": ["不建议本地视频生成（仅可做极慢验证）"],
        "upscale": ["Real-ESRGAN x4plus（紧）", "real-esr-general-x4v3", "Real-CUGAN ncnn"],
        "restore": ["LaMa", "MI-GAN（更快、偏糊）"],
        "chat": ["Qwen3 4B Q4", "Llama 3.2 3B Q4", "Phi-4 Mini"],
        "notes": "4GB 档：优先 SD1.5 / LCM-LoRA、LaMa 去水印与轻量超分；视频与 SDXL 全精度不建议。",
    },
    "v6": {
        "label": "6GB 档",
        "range": "5–7.5 GB",
        "min_gb": 4.5,
        "max_gb": 7.5,
        "legacy": "mid",
        "lama_max_side": 960,
        "outfit_max_side": 640,
        "outfit_steps": 22,
        "recommended_models": ["lama", "sd15-inpaint", "lcm-lora-sdv1-5", "realisticvision-inpaint"],
        "image": ["SD1.5 + LCM-LoRA", "SDXL-Lightning", "Z-Image-Turbo GGUF"],
        "video": ["Wan 2.1 T2V-1.3B（offload，480p）", "FramePack（6GB 起）"],
        "upscale": ["Real-ESRGAN x4plus", "Real-CUGAN ncnn", "SwinIR（较慢）"],
        "restore": ["LaMa", "MAT（较慢）"],
        "chat": ["Qwen3.5 4B Q4", "Qwen3 4B Q4", "Llama 3.2 3B Q4"],
        "notes": "6GB 档：SD1.5/LCM、Wan 2.1 1.3B offload、Real-ESRGAN 与 LaMa 均可用；SDXL 仅建议 Lightning/offload。",
    },
    "v8": {
        "label": "8GB 档",
        "range": "7.5–10.5 GB",
        "min_gb": 7.5,
        "max_gb": 10.5,
        "legacy": "high",
        "lama_max_side": 1280,
        "outfit_max_side": 768,
        "outfit_steps": 26,
        "recommended_models": ["lama", "sd15-inpaint", "lcm-lora-sdv1-5", "realisticvision-inpaint", "sdxl-inpaint"],
        "image": ["SDXL FP8/FP16", "FLUX.2 Klein 4B（FP8/offload）", "FLUX.1 schnell GGUF Q4", "Z-Image-Turbo GGUF"],
        "video": ["Wan 2.1 T2V-1.3B", "Wan 2.2 TI2V-5B GGUF（offload）", "CogVideoX-2B", "LTX-Video 2B"],
        "upscale": ["Real-ESRGAN x4plus", "Real-CUGAN ncnn", "SwinIR"],
        "restore": ["LaMa", "MAT"],
        "chat": ["Qwen3.5 9B Q4", "Gemma 4 E4B Q4"],
        "notes": "8GB 档：RTX 5060 桌面/笔记本、4060 等主档；SDXL 可开启 CPU offload，Wan 2.2 5B 建议 GGUF/offload。",
    },
    "v12": {
        "label": "12GB 档",
        "range": "10.5–13.5 GB",
        "min_gb": 10.5,
        "max_gb": 13.5,
        "legacy": "high",
        "lama_max_side": 1440,
        "outfit_max_side": 896,
        "outfit_steps": 28,
        "recommended_models": ["lama", "sd15-inpaint", "lcm-lora-sdv1-5", "realisticvision-inpaint", "sdxl-inpaint"],
        "image": ["SDXL FP16", "FLUX.2 Klein 4B", "SD3.5 FP8", "Qwen-Image 2.1 Q4 GGUF"],
        "video": ["Wan 2.2 5B FP8/Turbo（576×1024）", "Wan 2.1 1.3B", "LTX-Video 2B"],
        "upscale": ["Real-ESRGAN x4plus", "SeedVR2 3B（可尝试）", "SwinIR"],
        "restore": ["LaMa", "MAT"],
        "chat": ["Gemma 4 12B Q4", "Qwen3 14B Q4"],
        "notes": "12GB 档：RTX 3060 12G / 4070 等；Wan 2.2 5B FP8 可跑 576×1024，Qwen-Image Q4 需 offload。",
    },
    "v16": {
        "label": "16GB 档",
        "range": "13.5–20 GB",
        "min_gb": 13.5,
        "max_gb": 20.0,
        "legacy": "high",
        "lama_max_side": 1600,
        "outfit_max_side": 1024,
        "outfit_steps": 30,
        "recommended_models": ["lama", "sd15-inpaint", "lcm-lora-sdv1-5", "realisticvision-inpaint", "sdxl-inpaint"],
        "image": ["FLUX.1 dev FP8/Q8", "FLUX.2 Klein 4B FP16", "Z-Image-Turbo", "Qwen-Image 2.1 INT8/Q6"],
        "video": ["Wan 2.2 A14B GGUF Q4/Q5（4-step LoRA）", "HunyuanVideo 1.5 8.3B（offload）", "LTX-Video 13B 蒸馏"],
        "upscale": ["SeedVR2 3B", "Real-ESRGAN x4plus", "SwinIR"],
        "restore": ["LaMa", "MAT", "ZITS（显存/耗时高）"],
        "chat": ["gpt-oss 20B Q4", "Devstral Small 2 Q4"],
        "notes": "16GB 档：可尝试 Wan 2.2 14B GGUF Q4/Q5、FLUX.1 dev FP8、SeedVR2 3B；14B 原生 FP8 仍建议 24GB。",
    },
    "v24": {
        "label": "24GB+ 档",
        "range": "> 20 GB",
        "min_gb": 20.0,
        "max_gb": 999.0,
        "legacy": "high",
        "lama_max_side": 1920,
        "outfit_max_side": 1152,
        "outfit_steps": 32,
        "recommended_models": ["lama", "sd15-inpaint", "lcm-lora-sdv1-5", "realisticvision-inpaint", "sdxl-inpaint"],
        "image": ["FLUX.1 dev FP8/FP16", "FLUX.2 klein 9B（非商用）", "Z-Image 全量", "Qwen-Image 2.1 INT8"],
        "video": ["Wan 2.2 A14B FP8", "HunyuanVideo 1.5", "LTX-2.x（16–32GB 级）"],
        "upscale": ["SeedVR2 3B", "Real-ESRGAN x4plus", "SwinIR"],
        "restore": ["LaMa", "MAT", "ZITS"],
        "chat": ["Qwen3.8 27B Q4", "Gemma 4 26B Q4"],
        "notes": "24GB+ 档：RTX 3090/4090/5090 等；可跑 Wan 2.2 14B FP8、FLUX.1 dev、SeedVR2 与大参数本地对话模型。",
    },
}

VRAM_ORDER = ["v4", "v6", "v8", "v12", "v16", "v24"]
LEGACY_OVERRIDES = ("low", "mid", "high")
ALLOWED_OVERRIDES = ("auto",) + LEGACY_OVERRIDES + tuple(VRAM_ORDER)
LEGACY_TO_VRAM = {"low": "v4", "mid": "v6", "high": "v8"}

_HW_CACHE: dict[str, Any] | None = None
_HW_LOCK = threading.Lock()


def _saved_override() -> str:
    try:
        from PySide6.QtCore import QSettings

        val = str(QSettings(ORG, APP).value(SETTINGS_KEY_GPU_PROFILE, "auto") or "auto").strip().lower()
        return val if val in ALLOWED_OVERRIDES else "auto"
    except Exception:  # noqa: BLE001
        return "auto"


def _override_value() -> str:
    env = os.environ.get(ENV_PROFILE, "").strip().lower()
    if env:
        return env if env in ALLOWED_OVERRIDES else "auto"
    return _saved_override()


def set_profile_override(value: str) -> str:
    """保存显卡档位覆盖（auto 表示按硬件自动判断）。返回规范化后的值。"""
    val = (value or "auto").strip().lower()
    if val not in ALLOWED_OVERRIDES:
        val = "auto"
    os.environ[ENV_PROFILE] = val
    try:
        from PySide6.QtCore import QSettings

        s = QSettings(ORG, APP)
        s.setValue(SETTINGS_KEY_GPU_PROFILE, val)
        s.sync()
    except Exception:  # noqa: BLE001
        pass
    return val


def vram_tier_for(vram_gb: float, cuda: bool = True) -> str:
    """把显存容量映射到 v4/v6/v8/v12/v16/v24；CPU 归入 v4。"""
    if not cuda:
        return "v4"
    v = float(vram_gb or 0.0)
    if v <= 4.5:
        return "v4"
    if v <= 7.5:
        return "v6"
    if v <= 10.5:
        return "v8"
    if v <= 13.5:
        return "v12"
    if v <= 20.0:
        return "v16"
    return "v24"


def gpu_matrix() -> list[dict]:
    """返回 NVIDIA 4–24GB 六档完整矩阵（设置页 / 部署页展示与测试用）。"""
    out = []
    for key in VRAM_ORDER:
        p = VRAM_TIERS[key]
        out.append({
            "key": key,
            "label": p["label"],
            "range": p["range"],
            "legacy_tier": p["legacy"],
            "image": list(p["image"]),
            "video": list(p["video"]),
            "upscale": list(p["upscale"]),
            "restore": list(p["restore"]),
            "chat": list(p["chat"]),
            "notes": p["notes"],
        })
    return out


def _detected_name(n: str, vram: float) -> tuple[str, list[str]]:
    notes: list[str] = []
    if "5060" in n and "laptop" in n:
        return "RTX 5060 Laptop", ["检测到 RTX 5060 Laptop（8GB 档，Blackwell）：使用 CUDA 12.8 版 PyTorch；若驱动过旧请升级驱动。"]
    if "5060" in n:
        return "RTX 5060 桌面端", ["检测到 RTX 5060 桌面端（8GB 档，Blackwell）：8GB 档可跑 SDXL offload 与 Wan 2.1 1.3B。"]
    if "3050" in n and "laptop" in n:
        if vram <= 4.5:
            notes.append("检测到 RTX 3050 Laptop 4GB：4GB 档 512px；建议加装 LCM-LoRA 并避开 SDXL。")
        elif vram <= 7.5:
            notes.append("检测到 RTX 3050 Laptop 6GB：6GB 档 640px；可用 LCM-LoRA 加速或 Wan 2.1 1.3B offload。")
        else:
            notes.append("检测到 RTX 3050 Laptop 8GB：按 8GB 档使用。")
        return "RTX 3050 Laptop", notes
    if "3050" in n:
        return "RTX 3050 桌面端", ["检测到 RTX 3050 桌面端：按实际显存分档使用。"]
    if "4050" in n and "laptop" in n:
        return "RTX 4050 Laptop", ["检测到 RTX 4050 Laptop（6GB 档）：优先 SD1.5/LCM、LaMa 与 Real-ESRGAN。"]
    if "4090" in n:
        return "RTX 4090", ["检测到 RTX 4090（24GB 档）：可启用 Wan 2.2 14B FP8、FLUX.1 dev FP8 等高显存档模型。"]
    if "3090" in n:
        return "RTX 3090", ["检测到 RTX 3090（24GB 档）：可启用 24GB 档视频/图像模型与本地大模型对话。"]
    if "3060" in n and vram >= 11.5:
        return "RTX 3060 12GB", ["检测到 RTX 3060 12GB：12GB 档，可跑 Wan 2.2 5B FP8 与 Qwen-Image Q4（offload）。"]
    if "4080" in n or "5080" in n or ("4060" in n and "ti" in n and vram >= 15.0):
        return "16GB 档 NVIDIA", ["检测到 16GB 档显卡：可尝试 Wan 2.2 14B GGUF Q4/Q5 与 FLUX.1 dev FP8。"]
    return "", notes


def classify_gpu(name: str, vram_gb: float, cuda: bool = True) -> dict:
    """纯函数：根据显卡型号 + 显存得到档位与型号说明（便于测试多型号）。"""
    n = (name or "").lower()
    vram = float(vram_gb or 0.0)
    notes: list[str] = []
    detected = ""
    if not cuda:
        tier = "low"
        notes.append("CUDA 不可用：自动回退 CPU（速度较慢，仅建议低档分辨率）。")
    else:
        if vram <= 4.5:
            tier = "low"
        elif vram <= 7.5:
            tier = "mid"
        else:
            tier = "high"
        detected, extra = _detected_name(n, vram)
        notes.extend(extra)

    if tier == "high" and vram < 7.5:
        tier = "mid"
    vram_tier = vram_tier_for(vram, bool(cuda))
    vp = VRAM_TIERS[vram_tier]
    supports_sdxl = bool(cuda and vram >= 7.5)
    prof = PROFILES[tier]
    return {
        "name": name or "未知显卡",
        "detected": detected,
        "vram_gb": round(vram, 1),
        "cuda": bool(cuda),
        "tier": tier,
        "tier_label": prof["label"],
        "tier_range": prof["range"],
        "vram_tier": vram_tier,
        "vram_label": vp["label"],
        "vram_range": vp["range"],
        "lama_max_side": prof["lama_max_side"],
        "outfit_max_side": prof["outfit_max_side"],
        "outfit_steps": prof["outfit_steps"],
        "outfit_guidance": prof["outfit_guidance"],
        "recommended_models": list(prof["recommended_models"]),
        "recommended_catalog": {
            "image": list(vp["image"]),
            "video": list(vp["video"]),
            "upscale": list(vp["upscale"]),
            "restore": list(vp["restore"]),
            "chat": list(vp["chat"]),
        },
        "notes": notes + [prof["notes"], vp["notes"]],
        "supports_sdxl": supports_sdxl,
    }


def detect_gpu(force: bool = False, allow_torch_fallback: bool = True) -> dict:
    """读取当前设备信息。

    默认优先走 nvidia-smi 并缓存，避免在 UI 线程首次切页时同步加载 torch。
    仅在 nvidia-smi 不可用且调用方明确允许时，才回退到 torch/CUDA 探测。
    """
    global _HW_CACHE

    if not force and _HW_CACHE is not None:
        return dict(_HW_CACHE)

    with _HW_LOCK:
        if not force and _HW_CACHE is not None:
            return dict(_HW_CACHE)

        info = query_nvidia_smi()
        if info is None and allow_torch_fallback:
            try:
                import torch

                if torch.cuda.is_available():
                    info = {
                        "name": str(torch.cuda.get_device_name(0)),
                        "vram_gb": float(torch.cuda.get_device_properties(0).total_memory) / (1024**3),
                        "cuda": True,
                        "source": "torch",
                    }
            except Exception:  # noqa: BLE001
                info = None

        if info is None:
            info = {"name": "CPU", "vram_gb": 0.0, "cuda": False, "source": "fallback"}

        _HW_CACHE = dict(info)
        return dict(info)


def detect_gpu_with_torch(force: bool = True) -> dict:
    """供诊断导出或推理工作线程使用的深度探测；不要在页面构造时同步调用。"""
    return detect_gpu(force=force, allow_torch_fallback=True)


def _apply_vram_tier(info: dict, key: str, hw: dict, manual: bool = False) -> None:
    vp = VRAM_TIERS[key]
    legacy = vp["legacy"]
    prof = PROFILES[legacy]
    info["vram_tier"] = key
    info["vram_label"] = vp["label"]
    info["vram_range"] = vp["range"]
    info["tier"] = legacy
    info["tier_label"] = prof["label"] + ("（手动）" if manual else "")
    info["tier_range"] = prof["range"]
    info["lama_max_side"] = vp["lama_max_side"]
    info["outfit_max_side"] = vp["outfit_max_side"]
    info["outfit_steps"] = vp["outfit_steps"]
    info["outfit_guidance"] = prof["outfit_guidance"]
    info["recommended_models"] = list(vp["recommended_models"])
    info["recommended_catalog"] = {
        "image": list(vp["image"]),
        "video": list(vp["video"]),
        "upscale": list(vp["upscale"]),
        "restore": list(vp["restore"]),
        "chat": list(vp["chat"]),
    }
    info["supports_sdxl"] = bool(info["cuda"] and (key != "v4" or hw["vram_gb"] >= 7.5))
    if manual:
        info["notes"] = list(info["notes"]) + [f"已手动覆盖为 {vp['label']}（{vp['range']}）。"]


def active_profile(refresh: bool = False, allow_torch_fallback: bool = False) -> dict:
    """返回当前生效档位。

    界面路径默认不加载 torch；refresh=True 会重新执行轻量 nvidia-smi 探测。
    """
    hw = detect_gpu(force=refresh, allow_torch_fallback=allow_torch_fallback)
    info = classify_gpu(hw["name"], hw["vram_gb"], hw["cuda"])
    override = _override_value()
    info["override"] = override
    info["forced"] = False
    if override != "auto":
        if override in VRAM_TIERS:
            _apply_vram_tier(info, override, hw, manual=True)
        else:
            # 旧版 low/mid/high 覆盖：映射到对应显存档位
            _apply_vram_tier(info, LEGACY_TO_VRAM[override], hw, manual=True)
            prof = PROFILES[override]
            info["tier"] = override
            info["tier_label"] = prof["label"] + "（手动）"
            info["tier_range"] = prof["range"]
            info["lama_max_side"] = prof["lama_max_side"]
            info["outfit_max_side"] = prof["outfit_max_side"]
            info["outfit_steps"] = prof["outfit_steps"]
            info["outfit_guidance"] = prof["outfit_guidance"]
            info["recommended_models"] = list(prof["recommended_models"])
            info["supports_sdxl"] = bool(info["cuda"] and override == "high" and hw["vram_gb"] >= 7.5)
        info["forced"] = True
        info["notes"] = list(info["notes"]) + [f"已手动覆盖为 {info['vram_label']}（{info['vram_range']}）。"]
    return info


def profile_summary() -> str:
    p = active_profile()
    gpu_part = f"{p['name']} · {p['vram_gb']:.1f} GB" if p["cuda"] else "CPU"
    return f"{gpu_part} · {p['vram_label']}（{p['tier_label']}档 · {p['vram_range']}）"


def refresh_lama_profile() -> None:
    """设置页切换档位后，把已有 LaMa 单例的 max_side 同步到新档位。"""
    try:
        from app.engines import lama

        if lama._ENGINE is not None:  # noqa: SLF001
            lama._ENGINE.max_side = int(active_profile()["lama_max_side"])  # noqa: SLF001
    except Exception:  # noqa: BLE001
        pass