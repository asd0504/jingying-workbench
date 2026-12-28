# 模型权重目录

模型权重**不提交到 git**（已在 `.gitignore` 中排除）。由 `scripts/` 中的下载脚本按需下载到本目录，并做 SHA256 校验。

| 文件/模型 | 约大小 | 用途 | 官方仓库（下载时核对许可） |
| --- | --- | --- | --- |
| LaMa big-lama | ≈200 MB | 图片/视频 ROI 补全主力 | `advimman/lama` |
| ProPainter | 数百 MB | 视频时空修复（精细模式，6GB 需低分辨率/短 chunk） | `sczhou/ProPainter` |
| Real-ESRGAN x4plus / general | ≈18~65 MB | 通用纹理超分/去块 | `xinntao/Real-ESRGAN` |
| CodeFormer | ≈0.36 GB | 人脸修复（高保真生成） | `sczhou/CodeFormer` |
| GFPGAN v1.4 | ≈0.35 GB | 人脸修复轻量备选 | `TencentARC/GFPGAN` |
| RapidOCR（可选） | 数十 MB | OCR 文本水印候选 | `RapidAI/RapidOCR` |

注意：
- 各模型许可不同（研究/非商用条款需逐一核对）；发布安装包默认不内置权重。
- 下载脚本实现时再填入具体直链与 SHA256（不凭记忆写死，以下载时官方发布为准）。
- 目录建议：开发期放本目录；安装后放 `%LOCALAPPDATA%\JingYing\models` 或用户设置指定的 J 盘目录。