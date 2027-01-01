"""模型权重注册表与下载/校验脚本。

用法：
    python scripts/download_models.py                      # 下载 LaMa（默认）
    python scripts/download_models.py --name sd15-inpaint  # 下载 SD1.5 Inpainting FP16
    python scripts/download_models.py --name realisticvision-inpaint
    python scripts/download_models.py --check              # 仅校验本地模型
    python scripts/download_models.py --list               # 列出全部模型包

模型权重不随安装包分发，也不会在启动时自动下载；仅在用户主动点击或执行本脚本时下载。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

MODELS = {
    "lama": {
        "filename": "lama.pt",
        "size": 206134115,
        "sha256": "79ed9fa18680ca19a269eb88fc4f708fb6580197b2220a51d3e000eb0ffdf33b",
        "urls": [
            "https://hf-mirror.com/JosephCatrambone/big-lama-torchscript/resolve/main/lama.pt",
            "https://huggingface.co/JosephCatrambone/big-lama-torchscript/resolve/main/lama.pt",
        ],
        "note": "LaMa big-lama TorchScript（Apache-2.0，模型卡见源仓库）",
    },
    "real-esrgan-x4plus": {
        "filename": "RealESRGAN_x4plus.pth",
        "size": 67040989,
        "sha256": "4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1",
        "urls": [
            "https://hf-mirror.com/lllyasviel/Annotators/resolve/main/RealESRGAN_x4plus.pth",
            "https://huggingface.co/lllyasviel/Annotators/resolve/main/RealESRGAN_x4plus.pth",
        ],
        "note": "Real-ESRGAN x4plus 照片/写实 4× 超分（BSD-3-Clause，经镜像分发，SHA256 已核对）",
    },
    "real-esrgan-x4v3": {
        "filename": "realesr-general-x4v3.pth",
        "size": 4885111,
        "sha256": "8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292",
        "urls": [
            "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth",
        ],
        "note": "Real-ESRGAN general x4v3 轻量 4× 超分（BSD-3-Clause，官方 Release，SHA256 已核对）",
    },
    "yunet-face": {
        "filename": "face_detection_yunet_2023mar.onnx",
        "size": 232589,
        "sha256": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
        "urls": [
            "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
        ],
        "note": "OpenCV YuNet 人脸检测与五点关键点 ONNX（Apache-2.0，OpenCV Zoo，约 227 KB，SHA256 已核对）",
    },
    "codeformer-v010": {
        "filename": "codeformer.pth",
        "size": 376637898,
        "sha256": "1009e537e0c2a07d4cabce6355f53cb66767cd4b4297ec7a4a64ca4b8a5684b7",
        "urls": [
            "https://github.com/sczhou/CodeFormer/releases/download/v0.1.0/codeformer.pth",
        ],
        "note": "CodeFormer v0.1.0 生成式人脸增强（NTU S-Lab License 1.0，仅非商用；不含 YuNet，不随安装包分发）",
    },
}

# SD1.5 Inpainting FP16（不含 safety_checker，节省约 608MB 与显存），来源 ModelScope 镜像
_SD15_REPO = "AI-ModelScope/stable-diffusion-inpainting"
_SD15_BASE_URLS = [
    "https://www.modelscope.cn/api/v1/models/{repo}/repo?Revision=master&FilePath={path}",
    "https://hf-mirror.com/stable-diffusion-v1-5/stable-diffusion-inpainting/resolve/main/{path}",
]
SD15_INPAINT_FILES = [
    ("model_index.json", 548, "636d700de8970a70f02b91d433ad949dc2ceb750f39ba0cf2cf39ef0b0b9d1e4"),
    ("scheduler/scheduler_config.json", 313, "8b457848b74deeeab2a967b75048dd2cb6f393cfc17751eca1b5ec655cff0183"),
    ("text_encoder/config.json", 617, "845df614cb9327ae7bbea027316246fae917827407da6df13572e41b5f93b4cc"),
    ("tokenizer/merges.txt", 524619, "9fd691f7c8039210e0fced15865466c65820d09b63988b0174bfe25de299051a"),
    ("tokenizer/special_tokens_map.json", 472, "c4864a9376a8401918425bed71fc14fc0e81f9b59ec45c1cf96cccb2df508eac"),
    ("tokenizer/tokenizer_config.json", 806, "00439066fcba73de57644cf41e4e3b9f2dbb09d7f3fc2005898ba52399045882"),
    ("tokenizer/vocab.json", 1059962, "e089ad92ba36837a0d31433e555c8f45fe601ab5c221d4f607ded32d9f7a4349"),
    ("vae/config.json", 552, "4cd0ce4803567837175fbb8412689fe77d069c1ef8171beb83979db309a8bad5"),
    ("vae/diffusion_pytorch_model.fp16.safetensors", 167335342, "4fbcf0ebe55a0984f5a5e00d8c4521d52359af7229bb4d81890039d2aa16dd7c"),
    ("text_encoder/model.fp16.safetensors", 246144864, "77795e2023adcf39bc29a884661950380bd093cf0750a966d473d1718dc9ef4e"),
    ("feature_extractor/preprocessor_config.json", 342, "2a1da83b5e1032aaeef397552ddb408dca0d8cd1dc58f61bf6abf38d6f33a0a2"),
    ("unet/config.json", 748, "669f6581087fac5b16c44e42c58b359a35eadf2af5691d7945480bd7ceac8e6d"),
    ("unet/diffusion_pytorch_model.fp16.safetensors", 1719154104, "24b788b4a777748377cc20364eea4ae113c8c42f4468c16bc8c02fdae5492af9"),
]

# ---------- 可选模型包（按需由用户下载，不默认安装） ----------

LCM_LORA_FILES = [
    (
        "pytorch_lora_weights.safetensors",
        134621556,
        "8f90d840e075ff588a58e22c6586e2ae9a6f7922996ee6649a7f01072333afe4",
    ),
]

# RealisticVision V5.1 Inpainting（9 通道 UNet，使用非 fp16 后缀的 safetensors）
RV_INPAINT_FILES = [
    ("model_index.json", 579, ""),
    ("scheduler/scheduler_config.json", 460, ""),
    ("feature_extractor/preprocessor_config.json", 520, ""),
    ("text_encoder/config.json", 612, ""),
    (
        "text_encoder/model.safetensors",
        246144864,
        "36e90da35726965bf4ab8d5e9f28cf3b91da1b2b357880eeeffe154c791a4728",
    ),
    ("tokenizer/merges.txt", 524619, ""),
    ("tokenizer/special_tokens_map.json", 472, ""),
    ("tokenizer/tokenizer_config.json", 737, ""),
    ("tokenizer/vocab.json", 1059962, ""),
    ("unet/config.json", 1547, ""),
    (
        "unet/diffusion_pytorch_model.safetensors",
        1719154104,
        "933f6f5ff322ca3cec10439452d3a2687ea16ac6489a6b6ebaa447c73aeab399",
    ),
    ("vae/config.json", 577, ""),
    (
        "vae/diffusion_pytorch_model.safetensors",
        167335350,
        "04d9c4ebc906838fd1f7d70dba8d7d12838c1ad67622aa5d0105783f53dca684",
    ),
]

# SDXL Inpainting 0.1（仅 fp16 权重，约 6.9 GB，仅建议 ≥8GB 显存实验性使用）
SDXL_INPAINT_FILES = [
    ("model_index.json", 690, ""),
    ("scheduler/scheduler_config.json", 479, ""),
    ("text_encoder/config.json", 746, ""),
    (
        "text_encoder/model.fp16.safetensors",
        246144867,
        "fc83cf401d930147807e7c44021c164bcc5508c9d4cc0ff35f4e354685ca9cd0",
    ),
    ("text_encoder_2/config.json", 758, ""),
    (
        "text_encoder_2/model.fp16.safetensors",
        1389382884,
        "a8622bd41f8d359df484fdf9de091edb9337a2fd747f0a5c9c320a62e24d1fd3",
    ),
    ("tokenizer/merges.txt", 524619, ""),
    ("tokenizer/special_tokens_map.json", 472, ""),
    ("tokenizer/tokenizer_config.json", 737, ""),
    ("tokenizer/vocab.json", 1059962, ""),
    ("tokenizer_2/merges.txt", 524619, ""),
    ("tokenizer_2/special_tokens_map.json", 460, ""),
    ("tokenizer_2/tokenizer_config.json", 725, ""),
    ("tokenizer_2/vocab.json", 1059962, ""),
    ("unet/config.json", 1932, ""),
    (
        "unet/diffusion_pytorch_model.fp16.safetensors",
        5135178560,
        "6470840731e98cc16713ddf3ac7ee458c9fdbcb881a98c6727cd4a938f227d3f",
    ),
    ("vae/config.json", 659, ""),
    (
        "vae/diffusion_pytorch_model.fp16.safetensors",
        167335338,
        "4ad62825e5c8b31eefb77355ba6693785619bf7d669d9b1a6fd9f19dec6d65b3",
    ),
]

# SD1.5 基础文生图模型（标准 4 通道 UNet，FP16，仅英文提示词；含模型本体 safety_checker 安全审查权重）
SD15_BASE_FILES = [
    ("model_index.json", 541, ""),
    ("scheduler/scheduler_config.json", 308, ""),
    ("feature_extractor/preprocessor_config.json", 342, ""),
    ("text_encoder/config.json", 617, ""),
    ("text_encoder/model.fp16.safetensors", 246144864, "77795e2023adcf39bc29a884661950380bd093cf0750a966d473d1718dc9ef4e"),
    ("tokenizer/merges.txt", 524619, ""),
    ("tokenizer/special_tokens_map.json", 472, ""),
    ("tokenizer/tokenizer_config.json", 806, ""),
    ("tokenizer/vocab.json", 1059962, ""),
    ("unet/config.json", 743, ""),
    ("unet/diffusion_pytorch_model.fp16.safetensors", 1719125304, "c83908253f9a64d08c25fc90874c9c8aef9a329ce1ca5fb909d73b0c83d1ea21"),
    ("vae/config.json", 547, ""),
    ("vae/diffusion_pytorch_model.fp16.safetensors", 167335342, "4fbcf0ebe55a0984f5a5e00d8c4521d52359af7229bb4d81890039d2aa16dd7c"),
    # 模型本体内容审查（SD1.5 safety_checker，约 580 MB；用于生成图片/视频帧的 NSFW 复核）
    ("safety_checker/config.json", 4723, ""),
    (
        "safety_checker/model.fp16.safetensors",
        608018440,
        "08902f19b1cfebd7c989f152fc0507bef6898c706a91d666509383122324b511",
    ),
]

# Wan2.1 T2V-1.3B Diffusers 版（官方 fp32 分片，约 26.9 GiB；仅收录推理必需文件）
WAN21_T2V_FILES = [
    ("model_index.json", 400, ""),
    ("scheduler/scheduler_config.json", 751, ""),
    ("text_encoder/config.json", 854, ""),
    ("text_encoder/model.safetensors.index.json", 22476, ""),
    ("text_encoder/model-00001-of-00005.safetensors", 4972389712, "c0ef3a140898e228a3520c9adec60743d2e8e5b3d229651bb37f1a3921919f99"),
    ("text_encoder/model-00002-of-00005.safetensors", 4899225672, "481c7b2b39771c44df6dd8d13ee12ed072d731b4a650bd092885d4d52db229ad"),
    ("text_encoder/model-00003-of-00005.safetensors", 4966309504, "f93148bcc04052a169e1e49bfcf6125df6cf9bf243cb9c627da75266cf8e35c3"),
    ("text_encoder/model-00004-of-00005.safetensors", 4999880704, "a451792c739c05bca4606190cc2dd16731411bac03b4cf6aacc5767321f857c9"),
    ("text_encoder/model-00005-of-00005.safetensors", 2885866152, "7e76e18d224531b8197a46231cb53daf7f2f6ca707130252becf933026ac4eea"),
    ("tokenizer/special_tokens_map.json", 7079, ""),
    ("tokenizer/spiece.model", 4548313, "e3909a67b780650b35cf529ac782ad2b6b26e6d1f849d3fbb6a872905f452458"),
    ("tokenizer/tokenizer_config.json", 61758, ""),
    ("tokenizer/tokenizer.json", 16837459, "20a46ac256746594ed7e1e3ef733b83fbc5a6f0922aa7480eda961743de080ef"),
    ("transformer/config.json", 465, ""),
    ("transformer/diffusion_pytorch_model.safetensors.index.json", 73296, ""),
    ("transformer/diffusion_pytorch_model-00001-of-00002.safetensors", 4998781576, "6d011927dbd2cc8afe53d57abab04a8fd86f615d83324770d985fb058ece3a24"),
    ("transformer/diffusion_pytorch_model-00002-of-00002.safetensors", 677289072, "b92ec2309b1f239af6f746431815a881afcc938abb26a4f08d9a2fd6c892f872"),
    ("vae/config.json", 724, ""),
    ("vae/diffusion_pytorch_model.safetensors", 507591892, "d6e524b3fffede1787a74e81b30976dce5400c4439ba64222168e607ed19e793"),
]

# RapidOCR PP-OCRv4 中英文 OCR 模型（3 个 ONNX，按需下载；总计约 16.2 MB）
RAPIDOCR_FILES = [
    (
        "ch_PP-OCRv4_det_infer.onnx",
        4745517,
        "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9",
    ),
    (
        "ch_PP-OCRv4_rec_infer.onnx",
        10857958,
        "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b",
    ),
    (
        "ch_ppocr_mobile_v2.0_cls_infer.onnx",
        585532,
        "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c",
    ),
]

# 可选模型包描述；供 model_manager / 设置页 / 下载脚本共用。
OPTIONAL_MODELS = {
    "lcm-lora-sdv1-5": {
        "name": "LCM-LoRA 加速包",
        "dirname": "lcm-lora-sdv1-5",
        "category": "accelerator",
        "repo": "latent-consistency/lcm-lora-sdv1-5",
        "variant": None,
        "min_tier": "low",
        "files": LCM_LORA_FILES,
        "note": "SD1.5 4–8 步加速 LoRA，低显存显卡推荐（OpenRAIL++-M，模型卡见源仓库）",
        "license": "OpenRAIL++-M",
    },
    "realisticvision-inpaint": {
        "name": "RealisticVision V5.1 写实换装包",
        "dirname": "realisticvision-inpaint",
        "category": "outfit",
        "repo": "Uminosachi/realisticVisionV51_v51VAE-inpainting",
        "variant": None,
        "min_tier": "mid",
        "files": RV_INPAINT_FILES,
        "note": "写实向 SD1.5 Inpainting（0.9B），中/高档可选（CreativeML OpenRAIL-M）",
        "license": "CreativeML OpenRAIL-M",
    },
    "sdxl-inpaint": {
        "name": "SDXL Inpainting 高质包（实验性）",
        "dirname": "sdxl-inpaint",
        "category": "outfit",
        "repo": "diffusers/stable-diffusion-xl-1.0-inpainting-0.1",
        "variant": "fp16",
        "min_tier": "high",
        "files": SDXL_INPAINT_FILES,
        "note": "3B 模型，约 6.9 GB；仅 ≥8GB 显存可选，开启 CPU offload，速度较慢（OpenRAIL++-M）",
        "license": "OpenRAIL++-M",
    },
    "sd15-base": {
        "name": "SD1.5 文生图基础模型",
        "dirname": "sd15-base",
        "category": "text2img",
        "repo": "stable-diffusion-v1-5/stable-diffusion-v1-5",
        "variant": "fp16",
        "min_tier": "low",
        "files": SD15_BASE_FILES,
        "note": "标准 4 通道 UNet，FP16 约 2.1 GB；搭配 LCM-LoRA 可在 4–8 步出图（CreativeML OpenRAIL-M）。提示词以英文效果最佳。",
        "license": "CreativeML OpenRAIL-M",
    },
    "wan21-t2v-1.3b": {
        "name": "Wan 2.1 T2V-1.3B 文生视频",
        "dirname": "wan21-t2v-1.3b",
        "category": "video",
        "repo": "Wan-AI/Wan2.1-T2V-1.3B-Diffusers",
        "variant": None,
        "min_tier": "low",
        "files": WAN21_T2V_FILES,
        "note": "离线首版文生视频（480p / 5 秒 / 16fps / 无声）；官方 fp32 分片约 26.9 GiB（含 T5 编码器），6GB 显存靠 offload 运行，耗时较长（Apache-2.0）。",
        "license": "Apache-2.0",
    },
    "rapidocr-v4": {
        "name": "RapidOCR PP-OCRv4 中英文 OCR",
        "dirname": "rapidocr-v4",
        "category": "ocr",
        "repo": "RapidAI/RapidOCR",
        "variant": None,
        "min_tier": "low",
        "files": RAPIDOCR_FILES,
        "note": "PP-OCRv4 轻量检测/识别/方向分类 3 个 ONNX 模型，约 16.2 MB；用于 OCR 自动选区与隐私打码的敏感文字识别，CPU 运行，不随安装包分发（Apache-2.0）。",
        "license": "Apache-2.0",
    },
}

OUTFIT_MODEL_KEYS = ["sd15-inpaint", "realisticvision-inpaint", "sdxl-inpaint"]
CORE_MODEL_KEYS = ["lama", "sd15-inpaint"]
ALL_MODEL_KEYS = [
    "lama",
    "real-esrgan-x4plus",
    "real-esrgan-x4v3",
    "yunet-face",
    "codeformer-v010",
    "sd15-inpaint",
    "lcm-lora-sdv1-5",
    "realisticvision-inpaint",
    "sdxl-inpaint",
    "sd15-base",
    "wan21-t2v-1.3b",
    "rapidocr-v4",
]

# 各功能模块可选模型（弹窗与页面共用）；顺序即推荐优先级
FEATURE_MODELS: dict[str, list[str]] = {
    "watermark": ["lama"],
    "mosaic": ["lama"],
    "video": ["wan21-t2v-1.3b"],
    "text2img": ["sd15-base"],
    "accelerator": ["lcm-lora-sdv1-5"],
    "outfit": ["sd15-inpaint", "realisticvision-inpaint", "sdxl-inpaint"],
    "superres": ["real-esrgan-x4plus", "real-esrgan-x4v3"],
    "face_restore": ["codeformer-v010"],
    "ocr": ["rapidocr-v4"],
    "face": ["yunet-face"],
    "privacy": ["yunet-face", "rapidocr-v4"],
}
FEATURE_TITLES: dict[str, str] = {
    "watermark": "去水印",
    "mosaic": "马赛克 / 遮挡修复",
    "video": "视频生成",
    "text2img": "文生图",
    "accelerator": "LCM-LoRA 加速包",
    "outfit": "AI 换装",
    "superres": "AI 超分",
    "face_restore": "授权人脸增强（CodeFormer）",
    "ocr": "OCR 自动选区",
    "face": "人脸检测与关键点",
    "privacy": "隐私打码（人脸 / 敏感文字识别）",
}


def feature_models(feature: str, tier: str | None = None) -> list[str]:
    """返回某功能的可选模型 key 列表；显存档位不足的模型排后并仍可查看。"""
    keys = list(FEATURE_MODELS.get(feature, []))
    if tier in ("low", "mid", "high"):
        order = {"low": 0, "mid": 1, "high": 2}
        keys.sort(key=lambda k: order.get(model_info(k).get("min_tier", "low"), 0) > order.get(tier, 0))
    return keys


def recommend_model(feature: str, tier: str | None = None) -> str:
    keys = feature_models(feature, tier)
    if not keys:
        raise ValueError(f"未知功能：{feature}")
    return keys[0]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(path: Path, spec: dict) -> bool:
    if not path.exists() or path.stat().st_size != spec["size"]:
        return False
    sha = spec.get("sha256") or ""
    if not sha:
        return True
    return sha256_file(path) == sha


def hf_urls(repo: str, rel_path: str) -> list[str]:
    from urllib.parse import quote

    q = quote(rel_path, safe="/")
    return [
        f"https://hf-mirror.com/{repo}/resolve/main/{q}",
        f"https://huggingface.co/{repo}/resolve/main/{q}",
    ]


def sd15_urls(rel_path: str) -> list[str]:
    from urllib.parse import quote

    return [
        _SD15_BASE_URLS[0].format(repo=_SD15_REPO, path=quote(rel_path, safe="")),
        _SD15_BASE_URLS[1].format(path=rel_path),
    ]


def urls_for_model(key: str, rel_path: str) -> list[str]:
    if key in MODELS:
        return list(MODELS[key]["urls"])
    if key == "sd15-inpaint":
        return sd15_urls(rel_path)
    if key == "rapidocr-v4":
        from urllib.parse import quote

        q = quote(f"onnx/PP-OCRv4/{'det' if rel_path.startswith('ch_PP-OCRv4_det') else 'rec' if rel_path.startswith('ch_PP-OCRv4_rec') else 'cls'}/{rel_path.replace('_infer', '_mobile') if rel_path != 'ch_ppocr_mobile_v2.0_cls_infer.onnx' else 'ch_ppocr_mobile_v2.0_cls_mobile.onnx'}", safe="")
        return [
            f"https://www.modelscope.cn/api/v1/models/RapidAI/RapidOCR/repo?Revision=master&FilePath={q}",
        ]
    if key in OPTIONAL_MODELS:
        return hf_urls(OPTIONAL_MODELS[key]["repo"], rel_path)
    raise ValueError(f"未知模型：{key}")


def model_files(key: str) -> list[tuple[str, int, str]]:
    """返回 [(相对路径, 字节数, SHA256 或空串)]。"""
    if key in MODELS:
        spec = MODELS[key]
        return [(spec["filename"], spec["size"], spec["sha256"])]
    if key == "sd15-inpaint":
        return list(SD15_INPAINT_FILES)
    if key in OPTIONAL_MODELS:
        return list(OPTIONAL_MODELS[key]["files"])
    raise ValueError(f"未知模型：{key}")


def model_size(key: str) -> int:
    return sum(size for _, size, _ in model_files(key))


def model_info(key: str) -> dict:
    """统一的模型元数据（供状态检查/设置页使用）。"""
    if key in MODELS:
        spec = MODELS[key]
        extra = {
            "lama": ("LaMa 去水印模型", "watermark", "Apache-2.0"),
            "real-esrgan-x4plus": ("Real-ESRGAN x4plus AI 超分", "superres", "BSD-3-Clause"),
            "real-esrgan-x4v3": ("Real-ESRGAN general x4v3 AI 超分", "superres", "BSD-3-Clause"),
            "yunet-face": ("YuNet 人脸检测与关键点", "privacy", "Apache-2.0"),
            "codeformer-v010": (
                "CodeFormer v0.1.0 授权人脸增强（非商用）",
                "face_restore",
                "NTU S-Lab License 1.0（非商用）",
            ),
        }[key]
        return {
            "key": key,
            "name": extra[0],
            "layout": "file",
            "filename": spec["filename"],
            "dirname": "",
            "category": extra[1],
            "optional": key != "lama",
            "min_tier": "low",
            "variant": None,
            "size": spec["size"],
            "file_count": 1,
            "note": spec.get("note", ""),
            "license": extra[2],
        }
    if key == "sd15-inpaint":
        return {
            "key": "sd15-inpaint",
            "name": "SD1.5 Inpainting（AI 换装）",
            "layout": "dir",
            "filename": "",
            "dirname": "sd15-inpaint",
            "category": "outfit",
            "optional": False,
            "min_tier": "low",
            "variant": "fp16",
            "size": model_size("sd15-inpaint"),
            "file_count": len(SD15_INPAINT_FILES),
            "note": "默认换装底座：FP16，13 个文件，约 2.0 GB",
            "license": "CreativeML OpenRAIL-M",
        }
    if key in OPTIONAL_MODELS:
        meta = OPTIONAL_MODELS[key]
        return {
            "key": key,
            "name": meta["name"],
            "layout": "dir",
            "filename": "",
            "dirname": meta["dirname"],
            "category": meta["category"],
            "optional": True,
            "min_tier": meta["min_tier"],
            "variant": meta.get("variant"),
            "size": model_size(key),
            "file_count": len(meta["files"]),
            "note": meta.get("note", ""),
            "license": meta.get("license", "见源仓库"),
        }
    raise ValueError(f"未知模型：{key}")


def download(
    url: str,
    dest: Path,
    expected_size: int,
    *,
    progress_cb=None,
    cancel_event=None,
) -> None:
    """下载单个文件到 dest；支持 .part 断点续传、进度回调与取消。"""
    part = dest.with_suffix(dest.suffix + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    existing = part.stat().st_size if part.exists() else 0
    if existing > expected_size > 0:
        part.unlink(missing_ok=True)
        existing = 0
    headers = {"User-Agent": "JingYing-model-downloader/1.0"}
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"
    req = urllib.request.Request(url, headers=headers)
    cancelled = False
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            code = getattr(resp, "status", None) or resp.getcode()
            if existing > 0 and code != 206:
                # 服务端不支持 Range：从头写入
                existing = 0
            total = (
                int(resp.headers.get("Content-Length") or 0) + existing
                if code == 206
                else int(resp.headers.get("Content-Length") or expected_size)
            )
            total = total or expected_size
            mode = "ab" if existing > 0 else "wb"
            with open(part, mode) as f:
                done = existing
                last_pct = -1
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        cancelled = True
                        raise RuntimeError("下载已取消")
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if progress_cb is not None:
                        progress_cb(done, total)
                    pct = int(done * 100 / max(1, total))
                    if progress_cb is None and (pct >= last_pct + 5 or done >= total):
                        last_pct = pct
                        print(f"\r下载中 {done / 1024**2:.1f}/{total / 1024**2:.1f} MB（{pct}%）", end="", flush=True)
        if progress_cb is None:
            print()
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            raise RuntimeError("下载已取消")
        if expected_size > 0 and part.stat().st_size != expected_size:
            part.unlink(missing_ok=True)
            raise RuntimeError(f"文件大小不符：{part.stat().st_size if part.exists() else file_size_safe(dest)} != {expected_size}")
        os.replace(part, dest)
    except BaseException:
        if not cancelled:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def file_size_safe(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return -1


def _download_one(
    dest: Path,
    size: int,
    sha256: str,
    urls: list[str],
    *,
    force: bool,
    check_only: bool,
    progress_cb=None,
    cancel_event=None,
) -> bool:
    spec = {"size": size, "sha256": sha256}
    if not force and verify(dest, spec):
        print(f"已存在且校验通过：{dest}")
        if progress_cb is not None:
            progress_cb(size, size)
        return True
    if check_only:
        print(f"校验失败或文件缺失：{dest}", file=sys.stderr)
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for url in urls:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("下载已取消")
        try:
            print(f"下载 {dest.name}（{size / 1024**2:.1f} MB）\n来源：{url}", flush=True)
            download(url, dest, size, progress_cb=progress_cb, cancel_event=cancel_event)
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("下载已取消")
            if verify(dest, spec):
                if sha256:
                    print(f"完成：{dest}\nSHA256：{sha256}", flush=True)
                else:
                    print(f"完成：{dest}（已校验大小）", flush=True)
                return True
            errors.append(f"{url} -> SHA256 校验失败")
        except Exception as exc:  # noqa: BLE001
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("下载已取消") from exc
            errors.append(f"{url} -> {exc}")
            print(f"\n该来源失败：{exc}", flush=True)
    print("所有来源均失败：\n" + "\n".join(errors), file=sys.stderr)
    return False


def _download_dir_model(
    key: str,
    target_root: Path,
    *,
    force: bool,
    check_only: bool,
    progress_cb=None,
    cancel_event=None,
) -> bool:
    files = model_files(key)
    total_all = sum(s for _, s, _ in files)
    ok_all = True
    offset = 0
    for rel, size, sha in files:
        dest = target_root / rel
        urls = urls_for_model(key, rel)
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("下载已取消")

        def on_progress(done_bytes: int, total_bytes: int, _offset=offset, _size=size, _rel=rel) -> None:
            if progress_cb is None:
                return
            frac = min(1.0, max(0.0, done_bytes / max(1, total_bytes)))
            progress_cb(int(_offset + frac * _size), total_all, _rel)

        ok = _download_one(
            dest,
            size,
            sha,
            urls,
            force=force,
            check_only=check_only,
            progress_cb=on_progress,
            cancel_event=cancel_event,
        )
        if not ok:
            ok_all = False
            if check_only:
                break
        offset += size
    return ok_all


def main() -> int:
    parser = argparse.ArgumentParser(description="下载净影模型权重（按需手动下载，不随安装包分发）")
    parser.add_argument("--name", default="lama", choices=ALL_MODEL_KEYS)
    parser.add_argument("--dir", default=os.environ.get("JINGYING_MODEL_DIR", ""))
    parser.add_argument("--check", action="store_true", help="只校验不下载")
    parser.add_argument("--force", action="store_true", help="即使已存在也重新下载")
    parser.add_argument("--list", action="store_true", help="列出全部模型包")
    args = parser.parse_args()

    if args.list:
        for key in ALL_MODEL_KEYS:
            info = model_info(key)
            print(f"{key:26s} {info['size'] / 1024**3:5.2f} GB  [{info['category']}] {info['name']} — {info['note']}")
        return 0

    if args.dir:
        target_dir = Path(args.dir)
    else:
        from app.runtime.paths import models_dir

        target_dir = models_dir()
    target_dir.mkdir(parents=True, exist_ok=True)

    if key_is_file_model(args.name):
        spec = MODELS[args.name]
        dest = target_dir / spec["filename"]
        ok = _download_one(
            dest, spec["size"], spec["sha256"], spec["urls"], force=args.force, check_only=args.check
        )
        return 0 if ok else 1

    info = model_info(args.name)
    return 0 if _download_dir_model(
        args.name, target_dir / info["dirname"], force=args.force, check_only=args.check
    ) else 1


def key_is_file_model(key: str) -> bool:
    return key in MODELS


if __name__ == "__main__":
    # 让 `python scripts/download_models.py` 与 `python -m scripts.download_models` 都能导入 app
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    raise SystemExit(main())
