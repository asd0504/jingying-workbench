"""显卡档位与显存自适应配置。

按实际显存分档（而不是只认型号），并针对 RTX 5060 桌面端 / 5060 Laptop /
3050 Laptop 等常见显卡给出说明和推荐模型包。可通过环境变量
JINGYING_GPU_PROFILE=auto|low|mid|high 或设置页手动覆盖。
"""

from __future__ import annotations

import os

from app.runtime.paths import APP, ORG, SETTINGS_KEY_MODEL_DIR  # noqa: F401

ENV_PROFILE = "JINGYING_GPU_PROFILE"
SETTINGS_KEY_GPU_PROFILE = "gpuProfile"

# 各档位默认推理参数（引擎按需读取）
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

ALLOWED_OVERRIDES = ("auto", "low", "mid", "high")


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

        if "5060" in n and "laptop" in n:
            detected = "RTX 5060 Laptop"
            notes.append("检测到 RTX 5060 Laptop（8GB 档，Blackwell）：使用 CUDA 12.8 版 PyTorch；若驱动过旧请升级驱动。")
        elif "5060" in n:
            detected = "RTX 5060 桌面端"
            notes.append("检测到 RTX 5060 桌面端（8GB 档，Blackwell）：高档可跑 768px/26 步，SDXL 建议开启 CPU offload（实验性）。")
        elif "3050" in n and "laptop" in n:
            detected = "RTX 3050 Laptop"
            if tier == "low":
                notes.append("检测到 RTX 3050 Laptop 4GB：低档 512px；建议加装 LCM-LoRA 并避开 SDXL。")
            else:
                notes.append("检测到 RTX 3050 Laptop 6GB：中档 640px；可用 LCM-LoRA 加速。")
        elif "3050" in n:
            detected = "RTX 3050 桌面端"
            notes.append("检测到 RTX 3050 桌面端：按实际显存分档使用。")
        elif "4050" in n and "laptop" in n:
            detected = "RTX 4050 Laptop"

    if tier == "high" and vram < 7.5:
        tier = "mid"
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
        "lama_max_side": prof["lama_max_side"],
        "outfit_max_side": prof["outfit_max_side"],
        "outfit_steps": prof["outfit_steps"],
        "outfit_guidance": prof["outfit_guidance"],
        "recommended_models": list(prof["recommended_models"]),
        "notes": notes + [prof["notes"]],
        "supports_sdxl": supports_sdxl,
    }


def detect_gpu() -> dict:
    """读取当前设备的 CUDA 信息；torch 不可用时回退 CPU。"""
    try:
        import torch

        if torch.cuda.is_available():
            name = str(torch.cuda.get_device_name(0))
            vram = float(torch.cuda.get_device_properties(0).total_memory) / (1024**3)
            return {"name": name, "vram_gb": vram, "cuda": True}
    except Exception:  # noqa: BLE001
        pass
    return {"name": "CPU", "vram_gb": 0.0, "cuda": False}


def active_profile(refresh: bool = False) -> dict:
    """返回当前生效档位。refresh 仅用于强制丢弃缓存（当前无缓存，保留参数）。"""
    hw = detect_gpu()
    info = classify_gpu(hw["name"], hw["vram_gb"], hw["cuda"])
    override = _override_value()
    info["override"] = override
    info["forced"] = False
    if override != "auto":
        tier = override
        prof = PROFILES[tier]
        info["tier"] = tier
        info["tier_label"] = prof["label"] + "（手动）"
        info["tier_range"] = prof["range"]
        info["lama_max_side"] = prof["lama_max_side"]
        info["outfit_max_side"] = prof["outfit_max_side"]
        info["outfit_steps"] = prof["outfit_steps"]
        info["outfit_guidance"] = prof["outfit_guidance"]
        info["recommended_models"] = list(prof["recommended_models"])
        info["notes"] = list(info["notes"]) + [f"已手动覆盖为 {prof['label']}（{prof['range']}）。"]
        info["forced"] = True
        info["supports_sdxl"] = bool(info["cuda"] and tier == "high" and hw["vram_gb"] >= 7.5)
    return info


def profile_summary() -> str:
    p = active_profile()
    gpu_part = f"{p['name']} · {p['vram_gb']:.1f} GB" if p["cuda"] else "CPU"
    return f"{gpu_part} · {p['tier_label']}档（{p['tier_range']}）"


def refresh_lama_profile() -> None:
    """设置页切换档位后，把已有 LaMa 单例的 max_side 同步到新档位。"""
    try:
        from app.engines import lama

        if lama._ENGINE is not None:  # noqa: SLF001
            lama._ENGINE.max_side = int(active_profile()["lama_max_side"])  # noqa: SLF001
    except Exception:  # noqa: BLE001
        pass