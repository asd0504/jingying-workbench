# PROJECT.md — 净影（去水印与去马赛克工具）工作记忆

## 基本信息

- 项目路径：`J:\dev\watermark-mosaic-studio`
- 项目代号：净影，Windows 本地离线桌面软件
- 当前版本：v0.2.0（M1 图片去水印 + M2 视频去水印固定选区可用）
- 最后更新：2026-12-28

## 当前状态

- [x] M0：创建项目目录与 git 仓库；编写 `docs/ARCHITECTURE.md`、`pyproject.toml`、`.gitignore`、`models/README.md`
- [x] M1-环境：Python 3.12.16 `.venv` 与全部 Python 依赖安装完成（含 CUDA 版 PyTorch，已在 RTX 4050 上验证）
- [x] 模型：下载 `models/lama.pt`（LaMa big-lama TorchScript，206,134,115 bytes，SHA256 已校验）
- [x] M1：图片去水印（PySide6 GUI + CLI + LaMa ROI 补全 + 预览/对比/导出）
- [x] M2（基础）：视频去水印（FFmpeg rawvideo 管道 + 固定 ROI + 光流时序平滑 + 音轨保留 + 进度/取消）
- [ ] M2（增强）：移动水印关键帧跟踪、ProPainter 精细引擎、批量图片队列、工程文件 `.wmproj.json`
- [ ] M3：去马赛克（Real-ESRGAN / CodeFormer / GFPGAN，图片+视频）
- [ ] M4：OCR 自动选区、隐私打码（是否保留待确认）、模型管理页、PyInstaller + NSIS 安装包
- 用户已明确：**图片和视频都做**（目前两项核心去水印均已实现并可运行）
- 未确认项：是否保留“加马赛克/隐私打码”；模型分发方式（当前为按需下载脚本）；平台默认为 Windows

## 已确认的技术决策

- 技术栈：Python 3.12（uv + `.venv`）+ PySide6（Qt6）+ OpenCV(headless)/NumPy/Pillow/SciPy + PyTorch CUDA 12.8 + FFmpeg 7.1。
- 不直接用纯 Tauri + Rust：AI 模型生态在 Python；UI / 引擎 / 运行时分层，未来可替换表现层。
- 非破坏式编辑：原文件只读，导出默认另存新文件；GUI 导出对话框默认 `原名_clean.png` / `原名_clean.mp4`。
- 6GB 显存策略：只用 ROI 局部推理（外扩上下文 96px），长边 > 960 自动缩放，OOM 自动降到 480 重试；模型单例驻留。当前 LaMa 使用 FP32（TorchScript FFT 路径稳定），未启用 FP16。
- 视频：快速模式 = LaMa ROI + Farneback 光流时序融合（0.35 权重、场景剧变自动跳过）；ProPainter 精细模式待 M2 增强。
- 模型权重不进 git；`scripts/download_models.py` 下载并校验 SHA256。

## 本机环境（实测）

- GPU：NVIDIA GeForce RTX 4050 Laptop GPU，6141 MiB，驱动 621.14
- C 盘仅约 5 GB 可用，J 盘约 261 GB → 依赖/缓存/模型/临时文件全放 J 盘
- FFmpeg/ffprobe 7.1：`C:\Users\chuqi\.local\ffmpeg\bin\`（含 libx264/libx265/h264_nvenc/h264_amf/h264_qsv）
- uv：`C:\Users\chuqi\.local\bin\uv.exe`；全局无 Python 命令
- Git：`J:\dev\tools\Git\cmd\git.exe`；NSIS：`J:\dev\tools\nsis\3.10\nsis-3.10\makensis.exe`
- 环境变量：`UV_CACHE_DIR=J:\dev\.cache\uv`；`TMP/TEMP=J:\dev\.cache\tmp`；可选 `JINGYING_MODEL_DIR`、`JINGYING_LAMA_PATH`
- 运行环境：`.venv`（Python 3.12.16）

## 依赖安装记录（2026-12-28 已完成）

- 核心：PySide6 6.12.1、numpy 2.5.5、opencv-python-headless 5.1.0.95、Pillow 13.0.0、scipy 1.18.1、einops 0.8.2、platformdirs 4.16.0、psutil 7.2.2
- AI：`torch==2.11.0+cu128`、`torchvision==0.26.0+cu128`；验证 `torch.cuda.is_available() == True`，RTX 4050 6.0 GB
- 测试：pytest 9.2.0、pytest-qt 4.5.0
- 重要坑：
  - uv 0.13 的 `--index-url` 已废弃，且系统 `UV_DEFAULT_INDEX` 指向阿里云会静默装成 CPU 版；必须用 `--default-index https://download.pytorch.org/whl/cu128 --extra-index-url https://mirrors.aliyun.com/pypi/simple/ --index-strategy unsafe-best-match` 并写死 `+cu128` 版本（见 `requirements-ai.txt`）。
  - GitHub release 下载 LaMa 仅 ~110 KB/s；改用 HF 镜像 `hf-mirror.com/JosephCatrambone/big-lama-torchscript/resolve/main/lama.pt` 约 11 MB/s，18 秒完成，SHA256 与 LFS oid 一致。
  - **模型输入不做 ImageNet 归一化**：该 TorchScript 模型只接受 `/255` 的 `[0,1]` RGB，误做 ImageNet 归一化会导致输出花屏。`mask` 为 0/1（1=待修复），宽高补齐到 8 的倍数，输出范围 `[0,1]`。

## 项目结构与使用

- 入口：双击 `启动净影.bat`，或 `.venv\Scripts\python.exe -m app.main`
- CLI：`python -m app.cli image/video/info`（矩形 `x,y,w,h`，可重复 `--rect`）
- 代码：
  - `app/runtime/device.py`：设备探测
  - `app/runtime/ffmpeg.py`：ffmpeg/ffprobe 定位、`probe_video`、`extract_frame`、rawvideo 读写管道
  - `app/engines/lama.py`：`LamaEngine`（ROI 合并、缩放/OOM 重试、羽化混合）、`make_rect_mask`、单例 `get_lama_engine`
  - `app/engines/image_ops.py`：EXIF 方向、透明通道、导出
  - `app/engines/video_pipeline.py`：`inpaint_video_frame`（固定矩形 ROI + 光流平滑）、`process_video`（临时文件、取消、音频保留、原子替换）
  - `app/ui/canvas.py`：矩形/画笔/橡皮擦、撤销、覆盖层、视频多矩形
  - `app/ui/main_window.py`：模式切换、时间轴、后台 QThread 任务、预览/对比/导出、进度/取消
  - `app/ui/theme.py`：清爽蓝白主题 QSS
  - `app/cli.py`：命令行
- 测试：`tests/`（8 个用例，2026-12-28 实测 `8 passed in 24.26s`）

## 实测记录（2026-12-28）

- 图片 960×540 单处水印（约 240×85）：含模型加载 1.74s，输出自然、无水印残留。
- 视频 480×270 / 24fps / 48 帧 / AAC 音轨：整段 7.0s（含模型加载），输出 48 帧、音轨保留，水印区域清除正常。
- GUI：原生 Windows 平台启动/加载/框选/预览/导出全流程通过；`outputs/samples/` 留有样例素材与对比图（已被 gitignore）。
- 注意：`QT_QPA_PLATFORM=offscreen` 在本机 PySide6 下字体列表为空（中文显示方块），仅用于无界面逻辑测试；实际程序用默认 windows 平台显示正常。

## 变更记录

- 2026-12-28：创建项目目录结构、git 仓库；编写架构文档 v0.1、pyproject、依赖清单、模型说明。状态：M0 完成。
- 2026-12-28：完成 `.venv` 与全部 Python 依赖安装，验证 PyTorch CUDA 12.8 在 RTX 4050 上可用；记录 CUDA 版安装命令，修正 requirements-ai.txt。
- 2026-12-28：下载并校验 LaMa 模型；实现图片/视频去水印引擎、CLI、PySide6 GUI（矩形/画笔/橡皮擦、时间轴、预览对比、导出、进度/取消）、模型下载脚本与 8 个自动化测试；README/PROJECT 更新至 v0.2.0。状态：M1 完成、M2 固定选区基础版完成。