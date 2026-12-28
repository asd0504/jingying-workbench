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
- [ ] 待用户确认：平台范围、功能优先顺序、模型分发方式、是否包含“加马赛克”
- [ ] M1：安装依赖并开发图片去水印 MVP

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

## 依赖安装预案（尚未执行）

```powershell
$env:UV_CACHE_DIR='J:\dev\.cache\uv'
Set-Location 'J:\dev\watermark-mosaic-studio'
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements-core.txt
# CUDA 版 torch（索引以安装当天官方可用为准，例如 cu124）
uv pip install --python .venv\Scripts\python.exe torch torchvision --index-url https://download.pytorch.org/whl/cu124
```

## 变更记录

- 2026-12-28：创建项目目录结构、git 仓库；编写架构文档 v0.1、pyproject、依赖清单、模型说明。状态：M0 完成，等待确认后进入 M1。