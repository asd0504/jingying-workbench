"""模型目录：按显存分档的本地模型推荐（只做元数据展示与部署引导，不自动下载）。

所有条目仅描述推荐模型、显存档位、体积级别与许可证；安装包与启动流程不会下载任何权重。
已接入应用内置管线的模型由 `scripts/download_models.py` 管理，本目录用于「模型部署」页
覆盖 NVIDIA 4GB–24GB 的推荐矩阵与外部后端（Ollama / stable-diffusion.cpp / ComfyUI）。
"""

from __future__ import annotations

import copy

VRAM_TIER_ORDER = ["v4", "v6", "v8", "v12", "v16", "v24"]

TIER_MIN_GB = {"v4": 4.0, "v6": 6.0, "v8": 8.0, "v12": 12.0, "v16": 16.0, "v24": 24.0}

# status: integrated=应用内置/注册表已接入；external=通过外部后端；catalog=目录推荐（手动部署）
CATALOG: list[dict] = [
    # ---------------- 去水印 / 修复 ----------------
    {
        "id": "lama", "name": "LaMa", "category": "restore", "min_vram_gb": 0,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "197 MB",
        "license": "Apache-2.0", "backend": "builtin", "status": "integrated",
        "source": "https://hf-mirror.com/JosephCatrambone/big-lama-torchscript",
        "notes": "主力去水印/补全模型；8GB 内可全分辨率，速度稳定。",
    },
    {
        "id": "mi-gan", "name": "MI-GAN", "category": "restore", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12"], "size": "约 0.2 GB",
        "license": "MIT", "backend": "builtin-planned", "status": "catalog",
        "source": "https://github.com/Picsart-AI-Research/MI-GAN",
        "notes": "速度最快，补齐偏糊；适合小面积、低显存场景。",
    },
    {
        "id": "mat", "name": "MAT", "category": "restore", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "约 1 GB",
        "license": "MIT", "backend": "builtin-planned", "status": "catalog",
        "source": "https://github.com/fenglinglwb/MAT",
        "notes": "大掩码修复质量强，但比 LaMa 慢，偶有色偏。",
    },
    {
        "id": "zits", "name": "ZITS", "category": "restore", "min_vram_gb": 12,
        "tiers": ["v12", "v16", "v24"], "size": "约 1 GB+",
        "license": "Apache-2.0", "backend": "builtin-planned", "status": "catalog",
        "source": "https://github.com/DQiaole/ZITS_inpainting",
        "notes": "结构推理最好，依赖重、耗时与显存占用高；仅高显存档可选。",
    },
    # ---------------- 超分 / 高清 ----------------
    {
        "id": "real-esrgan-x4plus", "name": "Real-ESRGAN x4plus", "category": "upscale", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 67 MB",
        "license": "BSD-3-Clause", "backend": "builtin-planned", "status": "catalog",
        "source": "https://github.com/xinntao/Real-ESRGAN",
        "notes": "首选 AI 超分：RTX 3060 12GB 峰值约 4.3 GiB，4GB 档可紧跑。",
    },
    {
        "id": "real-esrgan-general-x4v3", "name": "Real-ESRGAN general x4v3", "category": "upscale", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 5 MB",
        "license": "BSD-3-Clause", "backend": "builtin-planned", "status": "catalog",
        "source": "https://github.com/xinntao/Real-ESRGAN",
        "notes": "轻量快速，约 2–3GB 显存占用；适合 4GB 档。",
    },
    {
        "id": "real-cugan", "name": "Real-CUGAN（ncnn/Vulkan）", "category": "upscale", "min_vram_gb": 0,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 5–30 MB/模型",
        "license": "MIT", "backend": "external", "status": "catalog",
        "source": "https://github.com/nihui/realcugan-ncnn-vulkan",
        "notes": "偏二次元视频，Vulkan 版可跨 NVIDIA / AMD / Intel 与 CPU。",
    },
    {
        "id": "swinir", "name": "SwinIR", "category": "upscale", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "约 0.1 GB",
        "license": "Apache-2.0", "backend": "builtin-planned", "status": "catalog",
        "source": "https://github.com/JingyunLiang/SwinIR",
        "notes": "细节质量高，但 4–6GB 跑起来很慢；适合 8GB 以上。",
    },
    {
        "id": "seedvr2-3b", "name": "SeedVR2 3B", "category": "upscale", "min_vram_gb": 12,
        "tiers": ["v12", "v16", "v24"], "size": "数 GB 级",
        "license": "Apache-2.0", "backend": "external", "status": "catalog",
        "source": "https://github.com/ByteDance-Seed/SeedVR",
        "notes": "视频超分质量强，FP16 单步峰值约 8 GiB；12GB 档更舒适。",
    },
    # ---------------- 文生图 ----------------
    {
        "id": "sd15", "name": "SD1.5 + LCM-LoRA", "category": "image", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 2.7 GB",
        "license": "CreativeML OpenRAIL-M", "backend": "builtin", "status": "integrated",
        "source": "https://hf-mirror.com/stable-diffusion-v1-5/stable-diffusion-v1-5",
        "notes": "已接入内置离线文生图与 safety_checker 复核；4–6GB 档首选。",
    },
    {
        "id": "sdxl", "name": "SDXL / SDXL-Lightning", "category": "image", "min_vram_gb": 6,
        "tiers": ["v6", "v8", "v12", "v16", "v24"], "size": "约 6.9 GB",
        "license": "CreativeML OpenRAIL++-M", "backend": "builtin", "status": "integrated",
        "source": "https://hf-mirror.com/diffusers/stable-diffusion-xl-1.0-inpainting-0.1",
        "notes": "已接入换装/修复；8GB 以上全精度、6GB 走 Lightning/offload。",
    },
    {
        "id": "z-image-turbo", "name": "Z-Image-Turbo 6B", "category": "image", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "GGUF 约 4–12 GB",
        "license": "Apache-2.0", "backend": "stable-diffusion.cpp", "status": "catalog",
        "source": "https://github.com/Tongyi-MAI/Z-Image",
        "notes": "官方建议 16GB；4–6GB 需 GGUF + offload，速度慢但可出图。",
    },
    {
        "id": "flux2-klein-4b", "name": "FLUX.2 Klein 4B", "category": "image", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "FP8/GGUF 约 4–13 GB",
        "license": "Apache-2.0", "backend": "stable-diffusion.cpp", "status": "catalog",
        "source": "https://github.com/black-forest-labs/flux2",
        "notes": "4 步生成，8GB 可跑 FP8/GGUF；6GB 需要更低量化与 offload。",
    },
    {
        "id": "flux1-schnell", "name": "FLUX.1 schnell", "category": "image", "min_vram_gb": 6,
        "tiers": ["v6", "v8", "v12", "v16", "v24"], "size": "GGUF Q2/Q4 约 4–7 GB",
        "license": "Apache-2.0", "backend": "stable-diffusion.cpp", "status": "catalog",
        "source": "https://github.com/black-forest-labs/flux",
        "notes": "Apache-2.0、4 步；8GB 建议 Q4_K_S + 量化文本编码器，6GB 用 Q2/Q3。",
    },
    {
        "id": "qwen-image-2.1", "name": "Qwen-Image 2.1", "category": "image", "min_vram_gb": 12,
        "tiers": ["v12", "v16", "v24"], "size": "Q4 整包约 9.9 GB 文件",
        "license": "Apache-2.0", "backend": "stable-diffusion.cpp", "status": "catalog",
        "source": "https://github.com/QwenLM/Qwen-Image",
        "notes": "中文文字渲染优势明显；12GB 可跑 Q4+offload，16GB 更舒适。",
    },
    # ---------------- 视频生成 ----------------
    {
        "id": "wan21-1.3b", "name": "Wan 2.1 T2V-1.3B", "category": "video", "min_vram_gb": 6,
        "tiers": ["v6", "v8", "v12", "v16", "v24"], "size": "官方 fp32 约 26.9 GiB；GGUF 约 6.7 GB",
        "license": "Apache-2.0", "backend": "builtin", "status": "integrated",
        "source": "https://hf-mirror.com/Wan-AI/Wan2.1-T2V-1.3B-Diffusers",
        "notes": "已接入离线文生视频；6GB 靠逐层 offload 可跑 480p，速度慢。",
    },
    {
        "id": "wan22-5b", "name": "Wan 2.2 TI2V-5B", "category": "video", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "GGUF Q4 约 2.6 GB（含编码器约 9.5 GB）",
        "license": "Apache-2.0", "backend": "stable-diffusion.cpp", "status": "catalog",
        "source": "https://github.com/Wan-Video/Wan2.2",
        "notes": "8GB + offload 可跑 448×800/81 帧（约 200 秒）；12GB 可用 FP8 576×1024。",
    },
    {
        "id": "ltx-video-2b", "name": "LTX-Video 2B", "category": "video", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "数 GB",
        "license": "Apache-2.0", "backend": "stable-diffusion.cpp", "status": "catalog",
        "source": "https://github.com/Lightricks/LTX-Video",
        "notes": "8GB 起、推荐 12GB；速度较快，适合 8GB 档尝鲜。",
    },
    {
        "id": "wan22-14b", "name": "Wan 2.2 A14B", "category": "video", "min_vram_gb": 16,
        "tiers": ["v16", "v24"], "size": "GGUF/FP8 数十 GB",
        "license": "Apache-2.0", "backend": "stable-diffusion.cpp", "status": "catalog",
        "source": "https://github.com/Wan-Video/Wan2.2",
        "notes": "16GB 可尝试 GGUF Q4/Q5 + 4-step LoRA；24GB 可用 FP8。",
    },
    {
        "id": "hunyuanvideo-1.5", "name": "HunyuanVideo 1.5 8.3B", "category": "video", "min_vram_gb": 16,
        "tiers": ["v16", "v24"], "size": "数十 GB",
        "license": "Tencent Hunyuan Community License", "backend": "stable-diffusion.cpp", "status": "catalog",
        "source": "https://github.com/Tencent-Hunyuan/HunyuanVideo",
        "notes": "约 14GB + offload 可跑，建议 16GB 以上。",
    },
    # ---------------- 对话 ----------------
    {
        "id": "qwen3-4b", "name": "Qwen3 4B Q4", "category": "chat", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 2.5 GB",
        "license": "Apache-2.0", "backend": "ollama", "status": "external",
        "source": "https://ollama.com/library/qwen3",
        "notes": "4GB 档本地对话首选；通过 Ollama 管理。",
    },
    {
        "id": "qwen3.5-4b", "name": "Qwen3.5 4B Q4", "category": "chat", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 3.3–4.0 GB",
        "license": "Apache-2.0", "backend": "ollama", "status": "external",
        "source": "https://ollama.com/library",
        "notes": "6GB 档体验更好；按 Ollama 实际模型标签为准。",
    },
    {
        "id": "qwen3.5-9b", "name": "Qwen3.5 9B Q4", "category": "chat", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "约 6.6–7.6 GB",
        "license": "Apache-2.0", "backend": "ollama", "status": "external",
        "source": "https://ollama.com/library",
        "notes": "8GB 档本地对话主力，需留上下文余量。",
    },
    {
        "id": "gemma4-12b", "name": "Gemma 4 12B Q4", "category": "chat", "min_vram_gb": 12,
        "tiers": ["v12", "v16", "v24"], "size": "约 7.7–8.0 GB",
        "license": "Gemma Terms of Use", "backend": "ollama", "status": "external",
        "source": "https://ollama.com/library",
        "notes": "12GB 档可用；按 Ollama 实际模型标签为准。",
    },
    {
        "id": "gpt-oss-20b", "name": "gpt-oss 20B Q4", "category": "chat", "min_vram_gb": 16,
        "tiers": ["v16", "v24"], "size": "约 14 GB",
        "license": "Apache-2.0", "backend": "ollama", "status": "external",
        "source": "https://ollama.com/library/gpt-oss",
        "notes": "16GB 档本地大模型；24GB 可放宽上下文。",
    },
    {
        "id": "qwen3.8-27b", "name": "Qwen3.8 27B Q4", "category": "chat", "min_vram_gb": 24,
        "tiers": ["v24"], "size": "约 18 GB",
        "license": "Apache-2.0", "backend": "ollama", "status": "external",
        "source": "https://ollama.com/library",
        "notes": "24GB 档本地对话；按 Ollama 实际模型标签为准。",
    },
]

CATALOG_BY_ID = {m["id"]: m for m in CATALOG}


def all_models() -> list[dict]:
    return copy.deepcopy(CATALOG)


def by_category(category: str) -> list[dict]:
    return [copy.deepcopy(m) for m in CATALOG if m["category"] == category]


def model_by_id(model_id: str) -> dict:
    if model_id not in CATALOG_BY_ID:
        raise KeyError(f"未知模型目录项：{model_id}")
    return copy.deepcopy(CATALOG_BY_ID[model_id])


def recommendations(profile: dict) -> dict[str, list[dict]]:
    """按 active_profile() 的 vram_tier 返回各分类可用模型（min_vram ≤ 档位）。"""
    tier = str(profile.get("vram_tier") or "v4")
    if tier not in TIER_MIN_GB:
        tier = "v4"
    have = TIER_MIN_GB[tier]
    out: dict[str, list[dict]] = {"image": [], "video": [], "upscale": [], "restore": [], "chat": []}
    for m in CATALOG:
        if m["min_vram_gb"] <= have and (tier in m["tiers"] or m["min_vram_gb"] <= have):
            out.setdefault(m["category"], []).append(copy.deepcopy(m))
    return out


def coverage_summary() -> list[dict]:
    """每个显存档位覆盖到的模型数量，供部署页/诊断展示。"""
    rows = []
    for tier in VRAM_TIER_ORDER:
        items = [m for m in CATALOG if tier in m["tiers"]]
        rows.append({
            "tier": tier,
            "min_gb": TIER_MIN_GB[tier],
            "count": len(items),
            "categories": sorted({m["category"] for m in items}),
        })
    return rows