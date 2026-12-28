# PROJECT.md — 净影（去水印与去马赛克工具）工作记忆

## 基本信息

- 项目路径：`J:\dev\watermark-mosaic-studio`
- 项目代号：净影（暂定），Windows 本地离线桌面软件
- 当前版本：v0.1 架构方案（M0）
- 最后更新：2026-12-28

## 当前状态

- [x] M0：创建项目目录与 git 仓库
- [x] M0：完成 `docs/ARCHITECTURE.md`（底层框架、运行原理、工作模式、依赖清单）
- [x] M0：建立 `pyproject.toml` / `.gitignore` / `models/README.md`
- [x] M1-环境：Python 3.12.16 `.venv` 与全部 Python 依赖安装完成（含 CUDA 版 PyTorch，已在 RTX 4050 上验证）
- [ ] 待用户确认：平台范围、功能优先顺序、模型分发方式、是否包含“加马赛克”
- [ ] M1：下载模型权重并开发图片去水印 MVP

## 已确认的技术决策

- 首选栈：Python 3.12（uv + 项目 `.venv`）+ PySide6（Qt6）+ OpenCV(headless)/NumPy/Pillow/SciPy + PyTorch CUDA + FFmpeg。
- 不直接用纯 Tauri + Rust：AI 模型生态在 Python；引擎层与 UI 解耦，未来可换表现层。
- 非破坏式编辑：原文件只读，工程用 `.wmproj.json`，默认另存新文件。
- 6GB 显存策略：FP16、ROI 局部推理、tile 分块、单模型驻留 + LRU 卸载、OOM 自动降级/CPU 回退。
- 视频去水印双引擎：快速模式 LaMa ROI + 光流时序融合；精细模式 ProPainter（仅低分辨率/短 chunk）。
- 模型权重不进 git；按需下载 + SHA256 校验；安装包默认不内置权重。

## 本机环境（实测）

- GPU：NVIDIA GeForce RTX 4050 Laptop GPU，6141 MiB，驱动 621.14
- C 盘仅剩约 5.0 GB，J 盘剩约 261.7 GB → **所有依赖/缓存/模型/临时帧放 J 盘**
- FFmpeg/ffprobe 7.1：`C:\Users\chuqi\.local\ffmpeg\bin\`（含 libx264/libx265/h264_nvenc/h264_amf/h264_qsv）
- uv：`C:\Users\chuqi\.local\bin\uv.exe`；全局无 Python 命令
- Git：`J:\dev\tools\Git\cmd\git.exe`；NSIS：`J:\dev\tools\nsis\3.10\nsis-3.10\makensis.exe`
- 建议环境变量：`UV_CACHE_DIR=J:\dev\.cache\uv`；`PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`

## 依赖安装记录（2026-12-28 已完成）

- 虚拟环境：`.venv`（Python 3.12.16，`uv venv --python 3.12 .venv`）
- 核心：PySide6 6.12.1、numpy 2.5.5、opencv-python-headless 5.1.0.95、Pillow 13.0.0、scipy 1.18.1、einops 0.8.2、platformdirs 4.16.0、psutil 7.2.2
- AI：`torch==2.11.0+cu128`、`torchvision==0.26.0+cu128`（官方 CUDA 12.8 轮子；CPU 版 2.16.0 已卸载）
- 测试：pytest 9.2.0、pytest-qt 4.5.0
- CUDA 验证通过：`torch.cuda.is_available() == True`，识别到 `NVIDIA GeForce RTX 4050 Laptop GPU`（6.0 GB），512×512 CUDA 张量运算正常。
- 重要坑：uv 0.13 的 `--index-url` 已废弃，且系统 `UV_DEFAULT_INDEX` 指向阿里云会导致安装成 CPU 版；必须用 `--default-index` + `--extra-index-url` + `--index-strategy unsafe-best-match` 并写死 `+cu128` 版本，见 `requirements-ai.txt`。
- 缓存与临时目录：`UV_CACHE_DIR=J:\dev\.cache\uv`、`TMP/TEMP=J:\dev\.cache\tmp`（避免占用 C 盘）。
- 模型权重尚未下载；FFmpeg 7.1 位于 `C:\Users\chuqi\.local\ffmpeg\bin\`。

## 变更记录

- 2026-12-28：创建项目目录结构、git 仓库；编写架构文档 v0.1、pyproject、依赖清单、模型说明。状态：M0 完成。
- 2026-12-28：完成 `.venv` 与全部 Python 依赖安装，验证 PyTorch CUDA 12.8 在 RTX 4050 上可用；记录 CUDA 版安装命令，修正 requirements-ai.txt。