# 模型权重目录

模型权重**不提交到 git**（已在 `.gitignore` 中排除），下载脚本为 `scripts/download_models.py`，下载后做 SHA256 校验。

## 已下载（2026-12-28）

| 文件 | 大小 | SHA256 | 来源 | 许可 |
| --- | --- | --- | --- | --- |
| `lama.pt` | 206,134,115 bytes（≈196.6 MiB） | `79ed9fa18680ca19a269eb88fc4f708fb6580197b2220a51d3e000eb0ffdf33b` | `JosephCatrambone/big-lama-torchscript`（LaMa big-lama 的 TorchScript 移植）；HF 镜像下载 `https://hf-mirror.com/JosephCatrambone/big-lama-torchscript/resolve/main/lama.pt` | Apache-2.0（模型卡标注；原论文/仓库 `advimman/lama`） |

重新下载 / 校验：

```powershell
.venv\Scripts\python.exe scripts\download_models.py
.venv\Scripts\python.exe scripts\download_models.py --check
```

模型调用约定（实测）：`torch.jit.load` 后调用 `model(image, mask)`；`image` 为 RGB float `[1,3,H,W]` 且**只做 `/255`、不做 ImageNet 归一化**，`mask` 为 `[1,1,H,W]` 的 0/1（1 表示待修复），输出为 `[1,3,H,W]` 的 `[0,1]` 图像。H/W 需补齐到 8 的倍数。

## 后续计划（M3 去马赛克等，尚未下载）

| 模型 | 约大小 | 用途 | 官方仓库（使用前核对许可） |
| --- | --- | --- | --- |
| ProPainter | 数百 MB | 视频时空修复（精细模式，6GB 需低分辨率/短 chunk） | `sczhou/ProPainter` |
| Real-ESRGAN x4plus / general | ≈18~65 MB | 通用纹理超分/去块 | `xinntao/Real-ESRGAN` |
| CodeFormer | ≈0.36 GB | 人脸修复（高保真生成） | `sczhou/CodeFormer` |
| GFPGAN v1.4 | ≈0.35 GB | 人脸修复轻量备选 | `TencentARC/GFPGAN` |
| RapidOCR（可选） | 数十 MB | OCR 文本水印候选 | `RapidAI/RapidOCR` |

注意：
- 各模型许可不同（研究/非商用条款需逐一核对）；发布安装包默认不内置权重。
- 开发期权重放本目录；安装后可放 `%LOCALAPPDATA%\JingYing\models` 或通过 `JINGYING_MODEL_DIR` 指定。

- 目录用法：`JINGYING_MODEL_DIR` 可覆盖默认模型目录；`JINGYING_LAMA_PATH` 可直接指定 LaMa 权重文件路径。