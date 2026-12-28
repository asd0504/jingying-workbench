# 净影 · 去水印与去马赛克工具

本地离线的 Windows 桌面软件（Python + PySide6 + PyTorch CUDA + FFmpeg），用于处理自己拥有版权或已获授权的图片/视频素材。

> 当前阶段：**M0 架构方案已完成，尚未开始编码**。详细设计见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，工作记忆见 [PROJECT.md](PROJECT.md)。

## 规划能力

- 图片去水印：笔刷/矩形/套索选区，LaMa 补全，预览与高质量导出，批量处理
- 视频去水印：固定水印/关键帧跟踪，FFmpeg 管道逐帧修复，保留原音频
- 去马赛克：通用纹理（Real-ESRGAN）/ 人脸修复（CodeFormer、GFPGAN），支持图片与短视频
- 可选：OCR 自动识别文字水印、自动人脸/车牌打码（加马赛克）

## 重要说明

- 去水印是 AI 补全，无法保证与原图完全一致；去马赛克是不可逆信息丢失后的“合理重建”，不能还原真实身份或文字，请勿用于侵权或侵犯他人隐私。
- 本机 GPU 为 RTX 4050 Laptop 6GB：采用 FP16 + ROI 局部推理 + 分块策略；全部依赖与模型放 `J:` 盘（C 盘空间不足）。

## 目录

```
docs/ARCHITECTURE.md   底层框架、运行原理、工作模式、依赖清单
models/README.md       模型清单与下载说明
requirements-core.txt  核心 Python 依赖
pyproject.toml         项目元数据与依赖声明
app/                   应用代码（待开发）
```