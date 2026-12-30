# 模型权重目录

模型权重**不提交到 git**（已在 `.gitignore` 中排除），下载脚本为 `scripts/download_models.py`，下载后做 SHA256 校验。

## 已下载（2026-12-28）

### 1. LaMa（去水印）

| 文件 | 大小 | SHA256 | 来源 | 许可 |
| --- | --- | --- | --- | --- |
| `lama.pt` | 206,134,115 bytes（≈196.6 MiB） | `79ed9fa18680ca19a269eb88fc4f708fb6580197b2220a51d3e000eb0ffdf33b` | `JosephCatrambone/big-lama-torchscript`（LaMa big-lama 的 TorchScript 移植）；HF 镜像下载 `https://hf-mirror.com/JosephCatrambone/big-lama-torchscript/resolve/main/lama.pt` | Apache-2.0（模型卡标注；原论文/仓库 `advimman/lama`） |

### 2. SD1.5 Inpainting（离线 AI 换装）

目录 `models/sd15-inpaint/`，共 13 个文件、2,134,223,289 bytes（≈2035 MiB）。来源：ModelScope `AI-ModelScope/stable-diffusion-inpainting`（主源，`Revision=master`），HF 镜像为备源；`scripts/download_models.py --name sd15-inpaint` 下载并逐个校验 SHA256。

| 文件 | 字节数 | 校验状态 |
| --- | --- | --- |
| `model_index.json` | 548 | 已通过 |
| `scheduler/scheduler_config.json` | 313 | 已通过 |
| `text_encoder/config.json` + `model.fp16.safetensors` | 617 + 246,144,864 | 已通过 |
| `tokenizer/vocab.json` + `merges.txt` + `tokenizer_config.json` + `special_tokens_map.json` | 1,059,962 + 524,619 + 806 + 472 | 已通过 |
| `vae/config.json` + `diffusion_pytorch_model.fp16.safetensors` | 552 + 167,335,342 | 已通过 |
| `feature_extractor/preprocessor_config.json` | 342 | 已通过 |
| `unet/config.json` + `diffusion_pytorch_model.fp16.safetensors` | 748 + 1,719,154,104 | 已通过（UNet SHA256 `24b788b4a777748377cc20364eea4ae113c8c42f4468c16bc8c02fdae5492af9`） |

推理约定：diffusers `StableDiffusionInpaintPipeline`，CUDA FP16（CPU 回退 FP32），本地 `local_files_only=True`，不加载 safety_checker；RTX 4050 Laptop 6GB 实测 512px/8 步可跑（显存峰值约 2.2GB），768px/24 步约 10–20 秒（不含首次加载约 20 秒）。CUDA 上**不能**开启 attention slicing（`"max"` 会把速度拖慢几十倍），仅在 CPU 回退时启用。也可用 `JINGYING_SD15_DIR` 覆盖模型目录。

```powershell
.venv\Scripts\python.exe scripts\download_models.py --name lama
.venv\Scripts\python.exe scripts\download_models.py --name sd15-inpaint
.venv\Scripts\python.exe scripts\download_models.py --name sd15-inpaint --check
```

重新下载 / 校验（LaMa）：

```powershell
.venv\Scripts\python.exe scripts\download_models.py
.venv\Scripts\python.exe scripts\download_models.py --check
```

模型调用约定（实测）：`torch.jit.load` 后调用 `model(image, mask)`；`image` 为 RGB float `[1,3,H,W]` 且**只做 `/255`、不做 ImageNet 归一化**，`mask` 为 `[1,1,H,W]` 的 0/1（1 表示待修复），输出为 `[1,3,H,W]` 的 `[0,1]` 图像。H/W 需补齐到 8 的倍数。

## 已接入的按需模型（v0.10.0 / v0.11.0，可能尚未下载，首次点击功能按需弹窗）

| 模型包 key | 文件 / 约大小 | 用途 | 下载源 / 许可 |
| --- | --- | --- | --- |
| `real-esrgan-x4plus` | `RealESRGAN_x4plus.pth` ≈64 MiB | 快速高清 → AI 超分（写实质量） | lllyasviel/Annotators（hf-mirror/HF）/ BSD-3-Clause |
| `real-esrgan-x4v3` | `realesr-general-x4v3.pth` ≈4.7 MiB | 快速高清 → AI 超分（轻量快速） | xinntao/Real-ESRGAN Release / BSD-3-Clause |
| `yunet-face` | `face_detection_yunet_2023mar.onnx` 232,589 B | 隐私打码自动人脸检测 | OpenCV Zoo GitHub raw / Apache-2.0 |
| `rapidocr-v4` | 目录 `rapidocr-v4/`（3 个 ONNX 共约 16.2 MiB） | OCR 自动选区、隐私打码敏感文字 | ModelScope `RapidAI/RapidOCR`（PP-OCRv4 mobile det/rec/cls）/ Apache-2.0 |
| `codeformer-v010` | `codeformer.pth` 376,637,898 B（约 359 MiB） | 授权人脸增强（实验，仅图片） | GitHub `sczhou/CodeFormer` v0.1.0 / NTU S-Lab License 1.0，**仅非商用**；关键点另需 `yunet-face` |

```powershell
.venv\Scripts\python.exe scripts\download_models.py --name real-esrgan-x4plus
.venv\Scripts\python.exe scripts\download_models.py --name real-esrgan-x4v3
.venv\Scripts\python.exe scripts\download_models.py --name yunet-face
.venv\Scripts\python.exe scripts\download_models.py --name rapidocr-v4
.venv\Scripts\python.exe scripts\download_models.py --name codeformer-v010
```

## 后续计划（尚未接入）

| 模型 | 约大小 | 用途 | 官方仓库（使用前核对许可） |
| --- | --- | --- | --- |
| ProPainter | 数百 MB | 视频时空修复（精细模式，6GB 需低分辨率/短 chunk） | `sczhou/ProPainter` |
| GFPGAN v1.4 | ≈0.35 GB | 人脸修复轻量备选；完整官方管线含 NVIDIA/DFDNet 非商用组件，暂未接入 | `TencentARC/GFPGAN` |

注意：
- 各模型许可不同（研究/非商用条款需逐一核对）；发布安装包默认不内置任何模型权重（`rapidocr_onnxruntime` pip 包自带的 3 个 ONNX 模型在构建后由 `scripts/prune_dist.py` 裁剪，点击功能时再按需下载）。
- 开发期权重放本目录；安装后可放 `%LOCALAPPDATA%\JingYing\models` 或通过 `JINGYING_MODEL_DIR` 指定；OCR 目录可用 `JINGYING_OCR_DIR` 覆盖，YuNet 可用 `JINGYING_YUNET_PATH` 覆盖。

- 目录用法：`JINGYING_MODEL_DIR` 可覆盖默认模型目录；`JINGYING_LAMA_PATH` 可直接指定 LaMa 权重文件路径。