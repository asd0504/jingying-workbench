"""模型目录：按显存分档的本地模型推荐（只做元数据展示与部署引导，不自动下载）。

所有条目仅描述推荐模型、显存档位、体积级别与许可证；安装包与启动流程不会下载任何权重。
已接入应用内置管线的模型由 `scripts/download_models.py` 管理，本目录用于「模型部署」页
覆盖 NVIDIA 4GB–24GB 的推荐矩阵与外部后端（Ollama / stable-diffusion.cpp / ComfyUI）。

字段约定（v0.11.3 起）：
- family / variant：模型族与具体变体；同一 family 下不同 variant 的许可可能不同，不得共用。
- backend：内置（builtin / builtin-planned）或外部后端（stable-diffusion.cpp / ollama / external）。
- distribution：app_managed=内置管线、应用按需下载；external_backend=外部后端自行部署；
  catalog_only=仅目录说明，不提供下载。
- license_tier：许可分层（见 LICENSE_TIERS），non_commercial / unknown / conditional 需在界面提示。
"""

from __future__ import annotations

import copy

VRAM_TIER_ORDER = ["v4", "v6", "v8", "v12", "v16", "v24"]

TIER_MIN_GB = {"v4": 4.0, "v6": 6.0, "v8": 8.0, "v12": 12.0, "v16": 16.0, "v24": 24.0}

# ---------------- 许可分层与分发方式 ----------------
LICENSE_TIERS = ("permissive", "openrail", "conditional", "non_commercial", "unknown")

LICENSE_TIER_LABELS = {
    "permissive": "宽松开源（可商用，保留声明）",
    "openrail": "OpenRAIL（可商用，带使用限制）",
    "conditional": "有条件许可（需核对条款）",
    "non_commercial": "非商用 / 商用需另签",
    "unknown": "许可待核（勿商用）",
}

# 需要在界面明确警示、且不提供一键下载的许可分层
RESTRICTED_TIERS = ("conditional", "non_commercial", "unknown")

DISTRIBUTIONS = ("app_managed", "external_backend", "catalog_only")

# status: integrated=应用内置/注册表已接入；external=通过外部后端；catalog=目录推荐（手动部署）
CATALOG: list[dict] = [
    # ---------------- 去水印 / 修复 ----------------
    {
        "id": "lama", "name": "LaMa", "category": "restore", "min_vram_gb": 0,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "197 MB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "lama", "variant": "big-lama",
        "backend": "builtin", "distribution": "app_managed", "status": "integrated",
        "source": "https://hf-mirror.com/JosephCatrambone/big-lama-torchscript",
        "notes": "主力去水印/补全模型；8GB 内可全分辨率，速度稳定。",
    },
    {
        "id": "mi-gan", "name": "MI-GAN", "category": "restore", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12"], "size": "约 0.2 GB",
        "license": "MIT（仅原始代码）；预训练权重非商用（StyleGAN2/Co-Mod-GAN 条款）",
        "license_tier": "non_commercial",
        "family": "mi-gan", "variant": "migan-512",
        "backend": "builtin-planned", "distribution": "catalog_only", "status": "catalog",
        "source": "https://github.com/Picsart-AI-Research/MI-GAN",
        "notes": "速度最快，补齐偏糊；适合小面积、低显存场景。仓库 MIT 只覆盖代码，权重仅限研究/评估，不可商用或再分发。",
    },
    {
        "id": "mat", "name": "MAT", "category": "restore", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "约 1 GB",
        "license": "待核（仓库未检出明确 LICENSE）", "license_tier": "unknown",
        "family": "mat", "variant": "places2",
        "backend": "builtin-planned", "distribution": "catalog_only", "status": "catalog",
        "source": "https://github.com/fenglinglwb/MAT",
        "notes": "大掩码修复质量强，但比 LaMa 慢，偶有色偏。许可文本未确认，接入前需向作者核实。",
    },
    {
        "id": "zits", "name": "ZITS", "category": "restore", "min_vram_gb": 12,
        "tiers": ["v12", "v16", "v24"], "size": "约 1 GB+",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "zits", "variant": "places2",
        "backend": "builtin-planned", "distribution": "catalog_only", "status": "catalog",
        "source": "https://github.com/DQiaole/ZITS_inpainting",
        "notes": "结构推理最好，依赖重、耗时与显存占用高；仅高显存档可选。",
    },
    # ---------------- 超分 / 高清 ----------------
    {
        "id": "real-esrgan-x4plus", "name": "Real-ESRGAN x4plus", "category": "upscale", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 67 MB",
        "license": "BSD-3-Clause", "license_tier": "permissive",
        "family": "real-esrgan", "variant": "x4plus",
        "backend": "builtin-planned", "distribution": "catalog_only", "status": "catalog",
        "source": "https://github.com/xinntao/Real-ESRGAN",
        "notes": "首选 AI 超分：RTX 3060 12GB 峰值约 4.3 GiB，4GB 档可紧跑。",
    },
    {
        "id": "real-esrgan-general-x4v3", "name": "Real-ESRGAN general x4v3", "category": "upscale", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 5 MB",
        "license": "BSD-3-Clause", "license_tier": "permissive",
        "family": "real-esrgan", "variant": "general-x4v3",
        "backend": "builtin-planned", "distribution": "catalog_only", "status": "catalog",
        "source": "https://github.com/xinntao/Real-ESRGAN",
        "notes": "轻量快速，约 2–3GB 显存占用；适合 4GB 档。",
    },
    {
        "id": "real-cugan", "name": "Real-CUGAN（ncnn/Vulkan）", "category": "upscale", "min_vram_gb": 0,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 5–30 MB/模型",
        "license": "MIT", "license_tier": "permissive",
        "family": "real-cugan", "variant": "ncnn-vulkan",
        "backend": "external", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/nihui/realcugan-ncnn-vulkan",
        "notes": "偏二次元视频，Vulkan 版可跨 NVIDIA / AMD / Intel 与 CPU。",
    },
    {
        "id": "swinir", "name": "SwinIR", "category": "upscale", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "约 0.1 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "swinir", "variant": "classical-x4",
        "backend": "builtin-planned", "distribution": "catalog_only", "status": "catalog",
        "source": "https://github.com/JingyunLiang/SwinIR",
        "notes": "细节质量高，但 4–6GB 跑起来很慢；适合 8GB 以上。",
    },
    {
        "id": "seedvr2-3b", "name": "SeedVR2 3B", "category": "upscale", "min_vram_gb": 12,
        "tiers": ["v12", "v16", "v24"], "size": "数 GB 级",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "seedvr2", "variant": "3b",
        "backend": "external", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/ByteDance-Seed/SeedVR",
        "notes": "视频超分质量强，FP16 单步峰值约 8 GiB；12GB 档更舒适。",
    },
    # ---------------- 文生图 ----------------
    {
        "id": "sd15", "name": "SD1.5 + LCM-LoRA", "category": "image", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 2.7 GB",
        "license": "CreativeML OpenRAIL-M", "license_tier": "openrail",
        "family": "stable-diffusion", "variant": "sd1.5-lcm-lora",
        "backend": "builtin", "distribution": "app_managed", "status": "integrated",
        "source": "https://hf-mirror.com/stable-diffusion-v1-5/stable-diffusion-v1-5",
        "notes": "已接入内置离线文生图与 safety_checker 复核；4–6GB 档首选。",
    },
    {
        "id": "sdxl", "name": "SDXL / SDXL-Lightning", "category": "image", "min_vram_gb": 6,
        "tiers": ["v6", "v8", "v12", "v16", "v24"], "size": "约 6.9 GB",
        "license": "CreativeML OpenRAIL++-M", "license_tier": "openrail",
        "family": "stable-diffusion", "variant": "sdxl-1.0-inpainting-lightning",
        "backend": "builtin", "distribution": "app_managed", "status": "integrated",
        "source": "https://hf-mirror.com/diffusers/stable-diffusion-xl-1.0-inpainting-0.1",
        "notes": "已接入换装/修复；8GB 以上全精度、6GB 走 Lightning/offload。",
    },
    {
        "id": "z-image-turbo", "name": "Z-Image-Turbo 6B", "category": "image", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "GGUF 约 4–12 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "z-image", "variant": "turbo-6b",
        "backend": "stable-diffusion.cpp", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/Tongyi-MAI/Z-Image",
        "notes": "官方建议 16GB；4–6GB 需 GGUF + offload，速度慢但可出图。",
    },
    {
        "id": "flux2-klein-4b", "name": "FLUX.2 Klein 4B", "category": "image", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "FP8/GGUF 约 4–13 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "flux2", "variant": "klein-4b",
        "backend": "stable-diffusion.cpp", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/black-forest-labs/flux2",
        "notes": "4 步生成，8GB 可跑 FP8/GGUF；6GB 需要更低量化与 offload。仅 4B / 4B Base 为 Apache-2.0，9B 系与 FLUX.2 [dev] 为 FLUX Non-Commercial License，需另立条目。",
    },
    {
        "id": "flux1-schnell", "name": "FLUX.1 schnell", "category": "image", "min_vram_gb": 6,
        "tiers": ["v6", "v8", "v12", "v16", "v24"], "size": "GGUF Q2/Q4 约 4–7 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "flux1", "variant": "schnell",
        "backend": "stable-diffusion.cpp", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/black-forest-labs/flux",
        "notes": "Apache-2.0、4 步；8GB 建议 Q4_K_S + 量化文本编码器，6GB 用 Q2/Q3。",
    },
    {
        "id": "qwen-image-2.1", "name": "Qwen-Image 2.1", "category": "image", "min_vram_gb": 12,
        "tiers": ["v12", "v16", "v24"], "size": "Q4 整包约 9.9 GB 文件",
        "license": "Qwen Research License（仅非商用；商用需另签）", "license_tier": "non_commercial",
        "family": "qwen-image", "variant": "2.1",
        "backend": "stable-diffusion.cpp", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/QwenLM/Qwen-Image-2.1",
        "notes": "中文文字渲染优势明显；12GB 可跑 Q4+offload。官方许可为非商用研究/评估（非 Apache-2.0，旧版 Qwen-Image 20B 才是）；再分发须附协议与 Notice，商用须向官方另签许可。",
    },
    # ---------------- 视频生成 ----------------
    {
        "id": "wan21-1.3b", "name": "Wan 2.1 T2V-1.3B", "category": "video", "min_vram_gb": 6,
        "tiers": ["v6", "v8", "v12", "v16", "v24"], "size": "官方 fp32 约 26.9 GiB；GGUF 约 6.7 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "wan2.1", "variant": "t2v-1.3b",
        "backend": "builtin", "distribution": "app_managed", "status": "integrated",
        "source": "https://hf-mirror.com/Wan-AI/Wan2.1-T2V-1.3B-Diffusers",
        "notes": "已接入离线文生视频；6GB 靠逐层 offload 可跑 480p，速度慢。",
    },
    {
        "id": "wan22-5b", "name": "Wan 2.2 TI2V-5B", "category": "video", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "GGUF Q4 约 2.6 GB（含编码器约 9.5 GB）",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "wan2.2", "variant": "ti2v-5b",
        "backend": "stable-diffusion.cpp", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/Wan-Video/Wan2.2",
        "notes": "8GB + offload 可跑 448×800/81 帧（约 200 秒）；12GB 可用 FP8 576×1024。",
    },
    {
        "id": "ltx-video-2b", "name": "LTX-Video 2B", "category": "video", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "数 GB",
        "license": "LTXV Open Weights License（权重）/ Apache-2.0（代码）", "license_tier": "conditional",
        "family": "ltx-video", "variant": "2b",
        "backend": "stable-diffusion.cpp", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/Lightricks/LTX-Video",
        "notes": "8GB 起、推荐 12GB；速度较快，适合 8GB 档尝鲜。代码 Apache-2.0，但模型权重另按 LTXV Open Weights License，商业主体需核对营收与用途门槛。",
    },
    {
        "id": "wan22-14b", "name": "Wan 2.2 A14B", "category": "video", "min_vram_gb": 16,
        "tiers": ["v16", "v24"], "size": "GGUF/FP8 数十 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "wan2.2", "variant": "a14b",
        "backend": "stable-diffusion.cpp", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/Wan-Video/Wan2.2",
        "notes": "16GB 可尝试 GGUF Q4/Q5 + 4-step LoRA；24GB 可用 FP8。",
    },
    {
        "id": "hunyuanvideo-1.5", "name": "HunyuanVideo 1.5 8.3B", "category": "video", "min_vram_gb": 16,
        "tiers": ["v16", "v24"], "size": "数十 GB",
        "license": "Tencent Hunyuan Community License", "license_tier": "conditional",
        "family": "hunyuanvideo", "variant": "1.5-8.3b",
        "backend": "stable-diffusion.cpp", "distribution": "external_backend", "status": "catalog",
        "source": "https://github.com/Tencent-Hunyuan/HunyuanVideo-1.5",
        "notes": "约 14GB + offload 可跑，建议 16GB 以上。许可地域不含欧盟/英国/韩国；月活超 1 亿需另行向腾讯申请；输出不得用于改进其他模型；分发须附协议与 Notice 文本。",
    },
    # ---------------- 对话 ----------------
    {
        "id": "qwen3-4b", "name": "Qwen3 4B Q4", "category": "chat", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 2.5 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "qwen3", "variant": "4b-q4",
        "backend": "ollama", "distribution": "external_backend", "status": "external",
        "source": "https://ollama.com/library/qwen3",
        "notes": "4GB 档本地对话首选；通过 Ollama 管理。",
    },
    {
        "id": "qwen3.5-4b", "name": "Qwen3.5 4B Q4", "category": "chat", "min_vram_gb": 4,
        "tiers": ["v4", "v6", "v8", "v12", "v16", "v24"], "size": "约 3.3–4.0 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "qwen3.5", "variant": "4b-q4",
        "backend": "ollama", "distribution": "external_backend", "status": "external",
        "source": "https://ollama.com/library",
        "notes": "6GB 档体验更好；按 Ollama 实际模型标签为准。",
    },
    {
        "id": "qwen3.5-9b", "name": "Qwen3.5 9B Q4", "category": "chat", "min_vram_gb": 8,
        "tiers": ["v8", "v12", "v16", "v24"], "size": "约 6.6–7.6 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "qwen3.5", "variant": "9b-q4",
        "backend": "ollama", "distribution": "external_backend", "status": "external",
        "source": "https://ollama.com/library",
        "notes": "8GB 档本地对话主力，需留上下文余量。",
    },
    {
        "id": "gemma4-12b", "name": "Gemma 4 12B Q4", "category": "chat", "min_vram_gb": 12,
        "tiers": ["v12", "v16", "v24"], "size": "约 7.7–8.0 GB",
        "license": "Gemma Terms of Use", "license_tier": "conditional",
        "family": "gemma", "variant": "4-12b-q4",
        "backend": "ollama", "distribution": "external_backend", "status": "external",
        "source": "https://ollama.com/library",
        "notes": "12GB 档可用；按 Ollama 实际模型标签为准。受 Gemma Terms of Use 约束（含禁止用途清单）。",
    },
    {
        "id": "gpt-oss-20b", "name": "gpt-oss 20B Q4", "category": "chat", "min_vram_gb": 16,
        "tiers": ["v16", "v24"], "size": "约 14 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "gpt-oss", "variant": "20b-q4",
        "backend": "ollama", "distribution": "external_backend", "status": "external",
        "source": "https://ollama.com/library/gpt-oss",
        "notes": "16GB 档本地大模型；24GB 可放宽上下文。",
    },
    {
        "id": "qwen3.8-27b", "name": "Qwen3.8 27B Q4", "category": "chat", "min_vram_gb": 24,
        "tiers": ["v24"], "size": "约 18 GB",
        "license": "Apache-2.0", "license_tier": "permissive",
        "family": "qwen3.8", "variant": "27b-q4",
        "backend": "ollama", "distribution": "external_backend", "status": "external",
        "source": "https://ollama.com/library",
        "notes": "24GB 档本地对话；按 Ollama 实际模型标签为准。",
    },
]

CATALOG_BY_ID = {m["id"]: m for m in CATALOG}


def license_tier_label(model_or_tier: dict | str) -> str:
    """返回许可分层的中文说明。"""
    tier = model_or_tier.get("license_tier", "") if isinstance(model_or_tier, dict) else str(model_or_tier)
    return LICENSE_TIER_LABELS.get(tier, "许可待核（勿商用）")


def is_restricted_license(model_or_tier: dict | str) -> bool:
    """conditional / non_commercial / unknown 需要在界面警示，且不提供一键下载。"""
    tier = model_or_tier.get("license_tier", "") if isinstance(model_or_tier, dict) else str(model_or_tier)
    return tier not in ("permissive", "openrail")


def validate_catalog() -> None:
    """校验目录字段完整性；发现重复或缺失时抛出 ValueError（供测试与启动自检使用）。"""
    seen_ids: set[str] = set()
    seen_family_variant: set[tuple[str, str]] = set()
    for m in CATALOG:
        mid = m.get("id")
        if not mid or mid in seen_ids:
            raise ValueError(f"模型 id 重复或缺失：{mid!r}")
        seen_ids.add(mid)
        for key in ("name", "category", "license", "license_tier", "family", "variant", "backend", "distribution", "status"):
            if not str(m.get(key) or "").strip():
                raise ValueError(f"{mid} 缺少字段 {key}")
        if m["license_tier"] not in LICENSE_TIERS:
            raise ValueError(f"{mid} 的 license_tier 非法：{m['license_tier']!r}")
        if m["distribution"] not in DISTRIBUTIONS:
            raise ValueError(f"{mid} 的 distribution 非法：{m['distribution']!r}")
        fv = (m["family"], m["variant"])
        if fv in seen_family_variant:
            raise ValueError(f"{mid} 的 family+variant 重复：{fv}")
        seen_family_variant.add(fv)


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
