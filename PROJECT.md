# PROJECT.md — 净影（桌面工作台）工作记忆

## 基本信息

- 项目路径：`J:\dev\watermark-mosaic-studio`
- 项目代号：净影，Windows 本地优先桌面工作台
- 当前版本：v0.6.0（十模块离线工作台：去水印 / 快速高清 / 格式转换 / 分离音视频 / AI 换装 / 文稿净化 / 批量处理 / 小组联动 / 设置与模型 / API 与 MCP；六套主题）
- 最后更新：2026-12-28

## 当前状态

- [x] M0：创建项目目录与 git 仓库；编写架构文档、`pyproject.toml`、`.gitignore`、`models/README.md`
- [x] M1-环境：Python 3.12.16 `.venv` 与依赖安装完成（CUDA 版 PyTorch 已在 RTX 4050 上验证）
- [x] 模型：`models/lama.pt`（206,134,115 bytes）、`models/sd15-inpaint/`（13 文件 / 2,134,223,289 bytes）均已下载并通过 SHA256 校验
- [x] M1：图片去水印（PySide6 GUI + CLI + LaMa ROI 补全 + 预览/对比/导出）
- [x] M2（基础）：视频去水印（FFmpeg rawvideo 管道 + 固定 ROI + 光流时序平滑 + 音轨保留 + 进度/取消）
- [x] v0.3 工作台：六模块左侧导航统一壳；快速高清（仅 Lanczos，不做 AI 超分）、格式转换、分离音视频、AI 换装（仅限 AI 图，本地 SD1.5 Inpainting）、文稿净化（格式修正 + 去 AI 格式和水印合并输出）；新增 CLI `convert/hd/split/doc`
- [x] 在线+离线双模式方案文档：`docs/ONLINE_OFFLINE_PLAN.md`（仅方案，Provider/API Key/双模式 UI 尚未实现；httpx/keyring 已装预留）
- [x] v0.4.0（2026-12-28）：格式转换扩展视频常用输出（M4V/FLV/WMV/MPG/TS）与文稿转换模块 `doc_convert.py`（DOCX/TXT/MD/HTML/RTF 互转）；六套主题（`theme_tokens.py`/`theme.py`，QSettings 记忆）；「API 与 MCP」页（OpenAI 兼容配置、keyring 存 Key、连接测试/对话、MCP 配置复制/另存/自检）；`app/mcp_server.py`（stdio JSON-RPC，8 工具）；CLI `api` 子命令；`docs/MCP_PLUGIN.md` 与 `mcp.json.example`
- [x] v0.5.0（2026-12-28，按上一轮建议完成离线优化，**先不做在线内容**）：批量任务队列与 `.jingying.json` 工程（`batch.py`、`batch_page.py`，6 工作流含 `hd_webp`、`doc_html` 预设）；全局拖放分派与「最近文件」（`recent.py`、`prefs.py`）；单实例唤醒（`main.py` QLockFile + QLocalSocket/Server）；GIF 按视频处理（`media_kind` 优先 `.gif`）；模型状态检查/校验/按需下载带进度取消（`model_manager.py`、`download_models.py` 进度回调）；「设置与模型」页（模型管理、临时目录、诊断导出）；各任务页「打开输出位置」与最新表格/菜单 QSS；打包脚本与说明（`scripts/build_windows.ps1`、`docs/PACKAGING.md`，**未实际构建**）；`tests/test_v050.py` 13 例
- [x] v0.6.0（2026-12-28）：新增「小组联动」模块（`app/engines/group.py`、`app/ui/pages/group_page.py`）：局域网 HTTP 服务 + 浏览器成员页（房间码加入、选分工、拖拽/多文件上传、任务板、原文件/结果下载）；成员分工与调整；上传文件可分配成员 + 10 种功能（去水印/快速高清/格式转换/文稿净化/文稿→HTML/分离音视频/高清→WebP/AI 换装/质检整理/上传整理）；自动任务复用 `run_workflow` 顺序处理并可重试/取消，人工任务在对应功能页打开或手动标记完成；会话持久化到 `outputs/group_session/`（`session.json`、`uploads/`、`outputs/`）；导航变为 10 页（小组联动在索引 7，设置与模型 8，API 与 MCP 9）；`tests/test_v060.py` 5 例；版本号统一 0.6.0
- [ ] 在线图像类 AI（在线换装、云端超分/去水印）尚未接入：目前 API 仅覆盖文本对话与连通性测试（用户明确先不做在线内容）
- [x] 每半小时进度报告定时任务：用户已取消并已删除
- [ ] M2（增强）：移动水印关键帧跟踪、ProPainter 精细引擎（批量图片队列/工程文件已由 v0.5.0 的批量页覆盖）
- [ ] M3：去马赛克（Real-ESRGAN / CodeFormer / GFPGAN，图片+视频）；AI 超分模式（暂不做）
- [ ] M4：OCR 自动选区、隐私打码；Windows 安装包实际构建验证（脚本已备、PyInstaller 未装）
- 用户已明确：**图片和视频都做**；720p→1080p 用 Lanczos 保留为「快速高清」模式，暂不做超分；文稿格式修正与去 AI 格式/水印合成一个模块输出
- 未确认项：在线 Provider/API Key、在线首版范围、默认模式、换装是否支持服装参考图；是否保留“加马赛克/隐私打码”；模型分发方式（当前为下载脚本）；平台默认为 Windows

## 已确认的技术决策

- 技术栈：Python 3.12（uv + `.venv`）+ PySide6（Qt6）+ OpenCV(headless)/NumPy/Pillow/SciPy + PyTorch CUDA 12.8 + FFmpeg 7.1 + python-docx/lxml + diffusers/transformers/accelerate/safetensors。
- 不直接用纯 Tauri + Rust：AI 模型生态在 Python；UI / 引擎 / 运行时分层。
- 非破坏式编辑：原文件只读，导出默认另存新文件；同名输出自动追加 `_1`、`_2`，不覆盖。
- 6GB 显存策略：LaMa 只用 ROI 局部推理（外扩 96px），长边 > 960 自动缩放，OOM 降到 480 重试，模型单例驻留，FP32。SD1.5 Inpainting 使用 CUDA FP16 + VAE slicing/tiling，**CUDA 上关闭 attention slicing**（否则慢几十倍），OOM 时降到 640/512 重试；768px/24 步实测约 10–20 秒。
- 快速高清 = FFmpeg/Pillow Lanczos 重采样（图片可选 UnsharpMask，视频 libx264 CRF18 + 可选 unsharp），不是 AI 超分。
- 转换/分离优先 FFmpeg 流复制（无损），不兼容自动回退重编码；输出用同目录 `.part` 临时文件原子替换。
- 文稿净化：输入 `.docx/.txt/.md`，输出 `.docx/.txt`；DOCX 重建为标准中文排版（A4、宋体小四黑字、1.5 倍行距、首行缩进 2 字符、黑体标题 18/15/14pt），丢弃原图片/页眉页脚/水印/文本框结构；支持保留 DOCX 标题级别与表格文字；不覆盖原文件。
- AI 换装门禁：必须勾选「这是 AI 生成图」；`detect_ai_image()` 检查 PNG/EXIF 元数据（Stable Diffusion/ComfyUI/Midjourney/即梦/豆包等）作为线索但不强制；蒙版外像素用原图贴回。
- 模型权重不进 git；`scripts/download_models.py` 下载并校验 SHA256；v0.5.0 起 `model_manager.py` 统一查状态/校验/按需下载，支持 `JINGYING_MODEL_DIR`/`JINGYING_LAMA_PATH`/`JINGYING_SD15_DIR` 覆盖。
- v0.5.0 批量：暂停只在两个文件之间生效；取消会取消当前任务并停止剩余任务；重试仅针对 failed/pending；`hd_webp` 对短边已达 1080 的图片跳过放大直接转 WebP；`doc_html` 强制先净化再转 HTML。输出命名 `{stem}_hd{ext}`、`{stem}_converted{ext}`、`{stem}_净化.{fmt}`、`{stem}_hd.webp`、`{stem}_净化.html`，重名追加 `_1`。
- v0.5.0 单实例：第二个实例只做 `QLockFile(C:\Users\chuqi\.jingying_workbench.lock)` + QLocalSocket 通知，不加载重型模块；首个实例监听名称 `JingYingWorkbenchSingleInstance-v1`，收到连接后唤起窗口；`JINGYING_MULTI_INSTANCE=1` 可跳过检查调试。
- v0.5.0 QSettings：`QSettings("JingYing","JingYingWorkbench")`，keys `theme`、`recentFiles`、`tempDir`；临时目录修改同时写 env TMP/TEMP、`tempfile.tempdir` 与下次启动读取。
- v0.5.0 打包：仅提供 PyInstaller onedir 脚本与说明，因 `.venv` 未装 PyInstaller 且体积大未执行构建；NSIS 已有，但 `.nsi` 脚本未写。
- v0.6.0 小组联动：纯标准库 `ThreadingHTTPServer`，绑定 `0.0.0.0`（默认端口 8765，0=自动分配）；6 位房间码（排除易混字符）；成员页内嵌 HTML/JS/CSS，无外网资源；上传为原始请求体（`Content-Length` + `?filename=`），不解析 multipart，流式写入 `.part` 再原子替换，默认单文件上限 2 GB；上传文件名去路径/控制字符并加随机前缀；仅允许 `ALL_INPUT_SUFFIXES`；下载仅通过 `upload_id` + `kind=source|output` 且校验路径在会话目录内。
- v0.6.0 任务与权限：每个上传保存最新任务 + 最近 20 条 history；任务状态 pending/running/done/failed；自动任务（`auto=True`）只能由发起端 `process_auto_tasks` 处理，成员 HTTP 更新会被拒绝；人工任务仅分配给本人的成员可通过 HTTP 标 running/done，发起端可手动标完成；自动任务失败不中断其他任务，可再次点击「处理待处理任务」重试（runnable 含 pending/failed）。
- v0.6.0 保存目录：默认 `J:\dev\watermark-mosaic-studio\outputs\group_session`（gitignored），GUI 可更换；启动时若目录已有 `session.json` 则沿用其中小组名称；停止服务不删除会话记录与文件。

## 本机环境（实测）

- GPU：NVIDIA GeForce RTX 4050 Laptop GPU，6141 MiB，驱动 621.14
- C 盘仅约 5 GB 可用，J 盘约 261 GB → 依赖/缓存/模型/临时文件全放 J 盘
- FFmpeg/ffprobe 7.1：`C:\Users\chuqi\.local\ffmpeg\bin\`（含 libx264/libx265/h264_nvenc/h264_amf/h264_qsv）
- uv：`C:\Users\chuqi\.local\bin\uv.exe`；全局无 Python 命令
- Git：`J:\dev\tools\Git\cmd\git.exe`；NSIS：`J:\dev\tools\nsis\3.10\nsis-3.10\makensis.exe`
- 环境变量：`UV_CACHE_DIR=J:\dev\.cache\uv`；`TMP/TEMP=J:\dev\.cache\tmp`；可选 `JINGYING_MODEL_DIR`、`JINGYING_LAMA_PATH`
- 运行环境：`.venv`（Python 3.12.16）

## 依赖安装记录（2026-12-28 已完成）

- 核心：PySide6 6.12.1、numpy 2.5.5、opencv-python-headless 5.1.0.95、Pillow 13.0.0、scipy 1.18.1、einops 0.8.2、platformdirs 4.16.0、psutil 7.2.2；新增 python-docx 1.2.0、lxml 6.2.1
- AI：`torch==2.11.0+cu128`、`torchvision==0.26.0+cu128`；新增 diffusers 0.43.0、transformers 5.27.1、accelerate 1.16.0、safetensors 0.8.0（hf-hub 2.8.0 等 39 包）；未替换 torch/numpy/PySide6
- 在线预留（尚未使用）：httpx 0.29.0、keyring 25.7.0、pywin32-ctypes 0.2.3
- 测试：pytest 9.2.0、pytest-qt 4.5.0
- 重要坑：
  - uv 0.13 的 `--index-url` 已废弃，且系统 `UV_DEFAULT_INDEX` 指向阿里云会静默装成 CPU 版；必须用 `--default-index https://download.pytorch.org/whl/cu128 --extra-index-url https://mirrors.aliyun.com/pypi/simple/ --index-strategy unsafe-best-match` 并写死 `+cu128` 版本（见 `requirements-ai.txt`）。
  - GitHub release 下载 LaMa 仅 ~110 KB/s；改用 HF 镜像 `hf-mirror.com/JosephCatrambone/big-lama-torchscript/resolve/main/lama.pt` 约 11 MB/s，18 秒完成，SHA256 与 LFS oid 一致。
  - **模型输入不做 ImageNet 归一化**：该 TorchScript 模型只接受 `/255` 的 `[0,1]` RGB，误做 ImageNet 归一化会导致输出花屏。`mask` 为 0/1（1=待修复），宽高补齐到 8 的倍数，输出范围 `[0,1]`。
  - SD1.5 模型下载：hf-mirror.com API 返回 401/429、huggingface.co HEAD 失败；改用 ModelScope 文件接口 `https://www.modelscope.cn/api/v1/models/AI-ModelScope/stable-diffusion-inpainting/repo?Revision=master&FilePath=...`（支持 Range 206），约 8 MB/s；13 个文件全部 SHA256 校验通过；目录开启系统文件压缩所以目录大小显示偏小属正常。
  - SD1.5 在 6GB CUDA 上不要用 `enable_attention_slicing("max")`：首次 512px/8 步 105 秒；关闭后（搭配 VAE slicing/tiling、TF32）首次含加载 27 秒、已加载 8 步/512px 约 2.5 秒、24 步/768px 约 10–20 秒；显存峰值约 2.2GB。torch 2.11 会提示 `torch_dtype` 弃用但仍可用。

## 项目结构与使用

- 入口：桌面快捷方式「净影工作台」（`C:\Users\chuqi\Desktop\净影工作台.lnk` → `wscript.exe scripts\launch_gui.vbs` 隐藏启动 `.venv\Scripts\pythonw.exe -m app.main`），或 `.venv\Scripts\python.exe -m app.main`（单实例）；`启动净影.bat` 保留
- CLI：`python -m app.cli image/video/info/convert/hd/split/doc`
  - `convert 输入 输出 [--no-fast] [--quality 92]`
  - `hd 输入 [输出] [--short-side 1080 | --scale 1.5] [--crf 18] [--no-sharpen]`
  - `split 输入 [--out-dir] [--audio-format copy|mp3|m4a|wav|flac|opus|ogg] [--audio-track 0] [--no-video] [--no-audio]`
  - `doc 输入 [输出] [--no-fix] [--no-ai]`（输出扩展名决定 docx/txt）
- 代码：
  - `app/runtime/device.py`：设备探测
  - `app/runtime/ffmpeg.py`：ffmpeg/ffprobe 定位、`probe_video`、`extract_frame`、rawvideo 读写管道
  - `app/engines/lama.py`：`LamaEngine`（ROI 合并、缩放/OOM 重试、羽化混合）、`make_rect_mask`、单例 `get_lama_engine`
  - `app/engines/image_ops.py`：EXIF 方向、透明通道、导出
  - `app/engines/video_pipeline.py`：`inpaint_video_frame`（固定矩形 ROI + 光流平滑）、`process_video`（临时文件、取消、音频保留、原子替换）
  - `app/engines/common.py`：`probe_av`、`run_ffmpeg`（`-progress pipe:1`、取消）、`unique_path`、`atomic_output`、`CancelledError`
  - `app/engines/convert.py`：图片 Pillow 转换 + 音视频 FFmpeg 流复制/重编码
  - `app/engines/quick_hd.py`：Lanczos 快速高清（`compute_target` 优先 `scale`，`quick_hd` 默认短边 1080 仅当未指定倍率）
  - `app/engines/av_split.py`：无损分离无声 MP4 / 音频，copy 失败回退转码
  - `app/engines/doc_clean.py`：文稿提取、清洗、重建标准 DOCX/TXT（AI 声明/标签/Markdown/Emoji/页眉页脚水印/中文标点空格）
  - `app/engines/outfit.py`：SD1.5 Inpainting 换装、AI 元数据检测、中文服装词翻译、模型文件校验
  - `app/engines/doc_convert.py`（v0.4.0）：文稿格式转换引擎（DOCX/TXT/MD/HTML/RTF 互转，统一 Block 结构）
  - `app/engines/api_settings.py`（v0.4.0）：OpenAI 兼容配置（`%APPDATA%\JingYing\api_config.json` 仅存 Base URL/模型；Key 走 keyring，支持 `JINGYING_API_KEY`）、`chat_completion`/`test_connection`/`mcp_server_config`
  - `app/mcp_server.py`（v0.4.0）：stdio MCP Server，8 工具；`app/ui/pages/api_page.py`：API 与 MCP 页
  - `app/ui/theme_tokens.py` + `app/ui/theme.py`（v0.4.0）：6 套主题 token 与 QSS 生成、`apply_theme()`；左下角主题下拉，QSettings 记忆
  - `app/ui/worker.py`：通用 `Worker(QThread)`（progress/succeeded/failed）
  - `app/ui/pages/`：`shared.py`（BaseTaskPage/MainCard/SideCard）、`hd_page.py`、`convert_page.py`、`av_page.py`、`doc_page.py`、`outfit_page.py`、`batch_page.py`（v0.5.0）、`group_page.py`（v0.6.0 小组联动）、`settings_page.py`（v0.5.0）、`api_page.py`
  - `app/ui/recent.py` + `app/ui/prefs.py`（v0.5.0）：最近文件（最多 8 条）与启动临时目录偏好
  - `app/engines/batch.py`、`app/engines/group.py`（v0.6.0）、`app/engines/model_manager.py`（v0.5.0）、`scripts/__init__.py`
  - `scripts/launch_gui.vbs`、`scripts/build_windows.ps1`、`docs/PACKAGING.md`（打包脚本未验证）
  - `app/ui/canvas.py`：矩形/画笔/橡皮擦、撤销、覆盖层、视频多矩形
  - `app/ui/main_window.py`：左侧导航 10 模块 + 最近文件按钮 + QStackedWidget + 主题下拉；全局拖放分派（单文件→对应页，多文件/文件夹→批量页）；保留去水印测试属性；`closeEvent` 关闭所有页任务（含小组联动服务）
  - `app/main.py`（v0.5.0）：单实例锁前置检查 + QLocalServer 唤醒已有窗口 + `apply_saved_temp_dir()`
  - `app/cli.py`：命令行（image/video/info/convert/hd/split/doc/api）
- 测试：`tests/`（旧 8 例 + `test_workbench.py` 10 例 + `test_workbench_gui.py` 6 例 + `test_v040.py` 8 例 + `test_v050.py` 13 例 + `test_v060.py` 5 例 + `test_v070.py` 10 例；v0.7.0 全量 `60 passed` 以实际运行记录为准）

## 实测记录（2026-12-28）

- 图片 960×540 单处水印（约 240×85）：含模型加载 1.74s，输出自然、无水印残留。
- 视频 480×270 / 24fps / 48 帧 / AAC 音轨：整段 7.0s（含模型加载），输出 48 帧、音轨保留，水印区域清除正常。
- GUI：原生 Windows 平台启动/加载/框选/预览/导出全流程通过；`outputs/samples/` 留有样例素材与对比图（已被 gitignore）。
- 注意：`QT_QPA_PLATFORM=offscreen` 在本机 PySide6 下字体列表为空（中文显示方块），仅用于无界面逻辑测试；实际程序用默认 windows 平台显示正常。
- 工作台引擎测试：`test_workbench.py` 9 项快速测试 11.93s 通过 + SD1.5 实际生成 4 步/512px 通过（蒙版外均值变化 <2，蒙版内有变化）；全量 10 项耗时约 52s。
- 工作台 GUI 测试（offscreen）：`test_workbench_gui.py` 4 项 10.08s 通过：6 页导航；格式转换 JPG；快速高清自定义 2.0×（960×540，修复了默认短边覆盖倍率的 bug）；分离音视频；文稿净化 md→预览/导出 txt；AI 换装门禁（未勾选确认禁止生成）。
- CLI 实测：`convert`（jpg→webp）、`hd --short-side 720`、`hd --scale 2.0`（480×270→960×540）、`split`、`doc`（md→txt/docx）全部成功。
- 文稿净化实测：`ONLINE_OFFLINE_PLAN.md` 净化输出 txt 13,076 bytes、docx 43,528 bytes；Markdown/AI 标记 152 处、排版/标点修正 26 处；DOCX 标题级别保留，重建文档无原页眉/页脚/图片。
- SD1.5 换装实测：RTX 4050 6GB，512px/8 步首次 26.9s（含加载，峰值 2221MB），已加载 512px/8 步 2.5s，768px/24 步 ~10–20s；合成图输出正常保存。
- v0.5.0 实测（2026-12-28）：全量 pytest **45 passed, 5 warnings in 78.25s**（含新增批量失败/重试 GUI 测试）；快捷方式连续启动两次实测 first=2、after_second=2 进程、窗口=1（未新增进程）；诊断导出写入 `outputs/diagnostics/`；临时目录设置已实测写入并恢复；PyInstaller 未安装，打包未实际构建。
- v0.6.0 实测（2026-12-28）：全量 pytest **50 passed, 5 warnings in 93.18s**（含新增 `test_v060.py` 5 例）；小组联动页 GUI 端到端通过（启动临时端口 → HTTP 加入/上传 → 调整成员分工 → 分配格式转换 → 自动处理完成 → 送入批量）；未做真机跨设备局域网实测（依赖 Windows 防火墙允许 Python 专用网络）。
- v0.7.0 实测（2026-12-29）：全量 pytest **60 passed, 5 warnings in 299.87s**（旧 50 + `test_v070.py` 10）；PyInstaller 重建 `dist\JingYing`：7,163 文件 / 4.79 GB（`file_manifest.json`、`latest.json` 已生成，`_internal/models` 不存在）；安装包 `dist\净影工作台-0.7.0-安装包.exe` 1.89 GB；静默安装到 `J:\dev\test_install\JingYing` exit=0（约 311 s），安装后 7,166 文件 / 4.8 GB，无 `_internal\models`，含 updater/ffmpeg/ffprobe/卸载脚本，启动窗口标题「净影 · 桌面工作台」正常；更新器 C# 冒烟通过（成功替换+写回清单，缺文件预检失败且目标不变）。未实测：真实 HTTPS 更新端到端、真实数 GB 模型下载、GUI 手动安装/卸载点击流。坑：安装器 footer 魔数需 8 字节（`JYPAYLD1`），曾因 `JYPAYLOAD` 9 字符只写 8 字节导致「未包含有效载荷」，已修复并重建；`build_installer.ps1 -ReusePayload` 可复用已压缩载荷跳过 7z 压缩。

## 变更记录

- 2026-12-28：创建项目目录结构、git 仓库；编写架构文档 v0.1、pyproject、依赖清单、模型说明。状态：M0 完成。
- 2026-12-28：完成 `.venv` 与全部 Python 依赖安装，验证 PyTorch CUDA 12.8 在 RTX 4050 上可用；记录 CUDA 版安装命令，修正 requirements-ai.txt。
- 2026-12-28：下载并校验 LaMa 模型；实现图片/视频去水印引擎、CLI、PySide6 GUI（矩形/画笔/橡皮擦、时间轴、预览对比、导出、进度/取消）、模型下载脚本与 8 个自动化测试；README/PROJECT 更新至 v0.2.0。状态：M1 完成、M2 固定选区基础版完成。
- 2026-12-28：v0.3.0 工作台落地：新增 `convert/quick_hd/av_split/doc_clean/outfit` 引擎、`common.py`、5 个功能页 + `Worker`、左侧 6 模块导航、CLI 4 个子命令；安装 python-docx/lxml/diffusers/transformers/accelerate/safetensors；下载并校验 SD1.5 Inpainting 13 文件；编写 `docs/WORKBENCH_PLAN.md`、`docs/ONLINE_OFFLINE_PLAN.md`；新增 14 个自动化测试（引擎 10 + GUI 4），修复自定义倍率被默认短边覆盖、CUDA attention slicing 过慢、crf 忽略、文件不存在报错不统一、中文括号与半角标点空格、章节序号空格等问题；README/models/ARCHITECTURE 同步。状态：六模块可用，在线模式待接 Provider。
- 2026-12-28：v0.4.0：新增视频输出格式 M4V/FLV/WMV/MPG/TS 与 `doc_convert.py`（DOCX/TXT/MD/HTML/RTF 互转，接入 convert_file 与格式转换页）；新增 6 套主题（极简白/奶油杏/雾霭蓝/森屿绿/暮霞紫/静夜黑）与左下角主题切换、QSettings 记忆；新增 `api_settings.py`、`api_page.py`、`mcp_server.py`（stdio，8 工具）、CLI `api` 子命令、`docs/MCP_PLUGIN.md`、`mcp.json.example`；新增 `tests/test_v040.py` 8 例，GUI 测试更新为 7 页并加主题/API 页 1 例；原生截图验证六主题与深色各页。状态：功能已落地，在线图像类 AI（在线换装/云端超分）仍待接。
- 2026-12-28：v0.5.0（离线优化，先不做在线）：新增批量任务队列/预设工作流与 `.jingying.json` 工程页；最近文件、全局拖放分派、各页打开输出位置；单实例前置锁 + 本地套接字唤醒；GIF 改按视频处理；模型状态/校验/按需下载（进度/取消）与设置诊断页；主题补齐表格/菜单/列表 QSS；打包脚本与 `docs/PACKAGING.md`；版本号统一 0.5.0；新增 `tests/test_v050.py` 13 例（含批量失败重试 GUI）。状态：功能已落地并测试，在线仍不做，安装包未实际构建。
- 2026-12-28：v0.6.0：新增「小组联动」模块与同网络文件上传：`group.py`（会话存储/房间码/浏览器客户端页/HTTP 服务/自动任务执行/上传与路径安全/大小上限）、`group_page.py`（服务启停、局域网地址与房间码复制、成员与分工调整、上传任务表、分配任务、一键处理/取消/重试、手动完成、功能页打开、送入批量、打开上传目录）；主窗口导航更新为 10 页（索引 7 小组联动）；新增 `tests/test_v060.py` 5 例，既有 GUI 测试页索引同步；版本号统一 0.6.0；README/PROJECT/ARCHITECTURE 更新。状态：全量 50 passed，在线仍不做，安装包仍未构建，跨设备真机局域网待实测。
- 2026-12-29：v0.7.0：显存档位（low≤4.5GB / mid 5–7.5GB / high≥8GB，覆盖 RTX 5060 桌面端、5060 Laptop、3050 Laptop 4/6GB；`JINGYING_GPU_PROFILE`/设置页可覆盖）、模型注册表扩展为 5 包（新增 `lcm-lora-sdv1-5`、`realisticvision-inpaint`、`sdxl-inpaint`，均不默认下载、断点续传/校验）、换装引擎多模型+LCM+SDXL offload+OOM 降档、安装版模型默认 `%LOCALAPPDATA%\JingYing\models`；重写设置页（档位/换装模型/模型目录/5 模型/更新/诊断）与换装页按需下载；新增 `app/runtime/updater.py`（HTTPS/本地清单、增量计划、暂存、回滚）与 C# `JingYingUpdater.exe`；新增自解压 C# 安装器（内嵌 7za、仅程序本体、默认目标与磁盘回退、快捷方式/卸载）；`build_windows.ps1` 移除模型并生成清单，`build_installer.ps1 -ReusePayload` 可复用载荷；版本号统一 0.7.0，新增 `tests/test_v070.py` 10 例；全量 60 passed，安装包已构建并静默安装/启动验证通过。坑：安装器 footer 魔数改 8 字节 `JYPAYLD1`。状态：离线轻量安装包与应用内更新框架已落地；在线 AI 仍不做；真实 HTTPS 更新与真实大模型下载待发版前实测。
- 2026-12-29：v0.8.0（单版本合并交付）：新增「模型选择与下载」统一弹窗（`app/ui/model_dialog.py`，已选模型就绪直接复用，未下载展示用途/许可证/显存档位/磁盘空间并支持后台下载、取消保留 .part），去水印入口增加未下载拦截；模型注册表新增 `sd15-base`（SD1.5 文生图基础模型 ≈2.0 GiB）与 `wan21-t2v-1.3b`（Wan 2.1 T2V-1.3B Diffusers fp32 ≈26.9 GiB），全部模型仍不随安装包分发、由用户点击后按需下载；新增视频生成模块（`app/engines/video_gen.py`、`video_page.py`）：离线 Wan 2.1 文生视频（5s/16fps/480p、FFmpeg H.264 输出、低显存逐层 offload）与在线火山方舟 Seedance（异步任务+轮询+流式下载、首次费用确认），预留可灵/即梦/自定义 Provider；新增文生图模块（`app/engines/text2img.py`、`text2img_page.py`）：离线 SD1.5 + LCM-LoRA（默认 6 步 CFG1.5，显存不足启用 model offload，1-4 张）与在线 Seedream/OpenAI 兼容（b64/url 按魔数存 PNG/JPG/WebP），预留 Provider 仅保存配置不接通；`api_settings.py` 新增视频/文生图服务配置与独立 API Key（keyring 用户名 `video_api_key`/`image_api_key`）、`api_page.py` 新增两张配置卡；主窗口导航扩展为 12 页（末尾追加视频生成/文生图）；设置页统管 7 个模型；版本号统一 0.8.0；新增 `tests/test_v080.py` 12 例；全量 pytest **64 passed, 8 skipped**（LaMa 未下载导致 8 例跳过；真实 Wan/SD 权重与真实云端 API 未实测，仅 fake pipeline + mock httpx）；PyInstaller 重建 7,163 文件 / 4.79 GB（`file_manifest.json` / `latest.json` 版本 0.8.0，无 `_internal\models`，含更新器）；README/ARCHITECTURE 第 16 章已更新。限制：Wan 2.1 fp32 约 27 GiB，6GB 显存逐层 offload 会很慢；离线文生图提示词建议英文；马赛克模块尚未实现。

- 2026-12-29：v0.8.1（模型安全审查 + 内容审查）：新增 `app/engines/model_security.py`（白名单模型、来源仅 hf-mirror/huggingface/modelscope HTTPS、权重 SHA256 必填、清单路径防穿越、禁可执行/脚本扩展名、目录清单外可执行文件拦截、safetensors 头部/区间校验、`pickletools` 危险操作码静态扫描、许可证确认 QSettings 记录）；`model_manager.download_model()` 下载前强制快审与许可证确认；统一模型弹窗新增安全审查结果与许可证复选框，设置页每模型新增「安全审查」按钮与「安全审查全部模型（深度）」按钮，下载前弹安全确认。新增 `app/engines/content_safety.py`（提示词四类规则审查覆盖全部生成入口；SD1.5 `safety_checker` 模型本体复核）。`sd15-base` 文件清单新增 `safety_checker/config.json` 与 `safety_checker/model.fp16.safetensors`（608,018,440 B，SHA256 `08902f19...`），共 15 文件约 2.7 GB；离线文生图管线加载 safety_checker 并检查 `nsfw_content_detected`，命中抛 `ContentBlockedError` 且不保存；在线文生图、离线视频采样帧、AI 换装成图在审查模型就绪时复核，结果带 `content_review` 字段。新增 `tests/test_v081.py` 12 例，全量 **76 passed, 8 skipped**；真实 safety_checker 权重未下载，未实测真实模型推理。版本号统一 0.8.1，README/ARCHITECTURE 第 17 章已更新。实测：safety_checker 文件大小来自 hf-mirror HEAD 响应（X-Linked-Size / X-Linked-Etag），测试用 fake checker 验证拦截逻辑。

- 2026-12-29：v0.8.2（提示词审查调整）：按用户要求清除提示词规则中的「色情露骨」拦截类别（`_CATEGORY_LABELS`/`_PROMPT_TERMS` 删除 `sexual_explicit` 及其 26 个中英文词），保留未成年人性内容、血腥暴力、违法/自伤三类；SD1.5 safety_checker 模型本体输出复核保持不变。`tests/test_v081.py` 更新断言（nsfw/nude 等提示词规则放行；child porn 等仍拦截），12 passed。版本号统一 0.8.2，README/ARCHITECTURE 说明同步更新。

- 2026-12-30：v0.9.0（NVIDIA 4–24GB 全覆盖 + 对话助手 + GitHub + 模型部署 + 重排版与性能/磁盘优化）：
  - 显卡档位：`gpu_profile.py` 新增 `v4/v6/v8/v12/v16/v24` 六档（4/6/8/12/16/24GB，兼容旧 low/mid/high）与 `gpu_matrix()`；`classify_gpu`/`active_profile` 覆盖 RTX 3050 Laptop 4/6G、4050 Laptop 6G、5060 桌面/笔记本 8G、3060 12G、4080 16G、4090 24G；设置页下拉新增六档，诊断输出档位。
  - 模型目录与外部后端：新增 `app/engines/model_catalog.py`（30+ 模型按图像/视频/超分/修复/对话与显存档位标注，全部不自动下载）、`deploy.py`（检测 Ollama `/api/tags`、stable-diffusion.cpp 路径、ComfyUI `/system_stats`，配置路径与部署步骤）、`sd_cpp.py`（命令行调用外部 sd.cpp 生成图片，`-m/-p/-n/-W/-H/--steps/--seed/-o`）；文生图离线模式新增外部 sd.cpp 复选框与模型文件选择。
  - 对话助手：`app/engines/chat.py` + `chat_page.py`；本地 Ollama（默认 `http://127.0.0.1:11434/v1`，无需 Key）与在线 OpenAI 兼容 API 双模式、消息历史、快捷指令、模型列表刷新、Ctrl+Enter 发送。
  - GitHub：`github_integration.py` 实现 OAuth Device Flow（请求设备码/轮询 token/拒绝与 slow_down 处理）、Token 存 keyring（环境变量优先）、Releases 查询与 `github:owner/repo` 解析为 `latest.json` 地址；设置页新增 Client ID/仓库/登录/检查 Releases/设为更新源/退出登录；`updater.load_manifest_from_source()` 支持 `github:` 源。GitHub Models 已退役，不作为对话推理后端。
  - 重排版与性能：主窗口侧栏分组「处理工具/创作/效率/系统」，页面顺序 14 页（去水印、快速高清、格式转换、分离音视频、AI 换装、文稿净化、批量处理、小组联动、视频生成、文生图、对话助手、模型部署、设置与模型、API 与 MCP）；除去水印外页面懒加载（占位控件 + 属性首次访问实例化），主窗口不顶层导入 torch/diffusers/transformers；`device.py` 延迟导入 torch，摘要优先 nvidia-smi；新增 `housekeeping.py`（占用统计与旧更新/备份/.part 清理）接入设置页；`scripts/prune_dist.py` 裁剪 `__pycache__`/`.pdb/.lib`/torch 头文件与测试目录，`build_windows.ps1` 增加 `--exclude-module` 并调用裁剪。版本号统一 0.9.0。
  - 测试：新增 `tests/test_v090.py` 26 例（GPU 六档、模型目录、外部后端检测、sd.cpp 适配、对话本地/在线、GitHub Device Flow/Release、缓存清理、裁剪、页面构造），更新旧 GUI 页索引到 14 页；v0.9.0 全量 pytest **102 passed, 8 skipped in 53.34s**（懒加载后测试也明显变快）；启动实测 MainWindow 1.23s、仅实例化 1/14 页、未加载 torch/diffusers（旧版启动 5.7s 且顶层导入 torch）。
  - 文档：README 更新 v0.9.0 功能表；本记录追加。构建：`scripts\prune_dist.py` 对 `dist\JingYing` 裁剪掉重复 `.py`、`__pycache__`、`torch/testing`、`torch/include|share`、`PySide6/translations`、`scipy` 等，删除 6,344 个文件/目录、释放 **199.3 MB**（4,907.3 → 4,708.0 MB，468 文件 / 4.60 GB）；裁剪后冻结版启动冒烟通过（offscreen 10s 存活，工作集 93.4 MB），manifest 与 `latest.json` 已重算（0.9.0，468 文件）；v0.9.0 安装包重建完成 `dist\净影工作台-0.9.0-安装包.exe` **1.86 GB（1907.5 MB）**。`build_windows.ps1` 后续构建已加 `--exclude-module scipy`。

- 2026-12-30：v0.10.0 第一批（代码、文档与版本号完成；**未重打安装包**；12:10 停止点）：
  - 前后对比：新增 `app/ui/compare_view.py`（分屏/并排/按住看原图/滚轮缩放/拖动/双击重置/空格看原图/QImage/QPixmap/ndarray 输入 + `show_compare_dialog`）；去水印页新增「前后对比…」按钮。
  - 断点续跑：新增 `app/runtime/checkpoint.py`（30s `chunk_plan`、文件指纹、参数哈希、检查点读写/兼容校验/清理/concat 列表）；`video_pipeline.py` 新增 `_process_video_chunked`，长视频按 30 秒分片编码、每片完成落盘检查点，中断/取消保留分片可续跑（短视频仍走原单管道）；`ffmpeg.py` 新增 `open_chunk_writer`、`concat_chunks`。
  - 文稿差异：新增 `app/engines/doc_diff.py`（行级+字符级 diff，HTML 红删绿增与图例）；文稿净化页新增「差异高亮」Tab 与导出 HTML 报告。
  - AI 超分：新增 `app/engines/superres.py`（RRDBNet x4plus nb=23 / anime nb=6、SRVGGNetCompact x4v3，`weights_only=True` 加载，分块+权重融合推理，FP16 CUDA / CPU float32，图片 `upscale_image_file` 4x 后 Lanczos 到目标倍率，视频 `upscale_video_file` rawvideo 管道 + H.264 + 原音轨 + 进度/取消）；注册 `real-esrgan-x4plus`（RealESRGAN_x4plus.pth 67,040,989 B，SHA256 4fa0d389…682f1，hf-mirror/huggingface lllyasviel/Annotators，BSD-3-Clause）与 `real-esrgan-x4v3`（realesr-general-x4v3.pth 4,885,111 B，SHA256 8dc7edb9…6292，GitHub xinntao/Real-ESRGAN Release，BSD-3-Clause），均为 `layout=file`、不随包分发、不自动下载；`model_security` 来源白名单新增 `github.com`；两模型快速审查 passed。
  - 快速高清页：增强方式（快速高清 / AI 超分）、AI 模型下拉、目标倍数按输出宽度计算；AI 模式先走 `ensure_model_ready(self, "superres", keys=[...])` 按需弹窗下载，再导出；输出后缀 `_ai_hd`。
  - 第二批补充（11:45–12:10）：快速高清页与格式转换页新增「前后对比…」（图片 / 视频首帧，复用 `show_compare_dialog`）；`superres.py` 新增 `_upscale_video_chunked`（30 秒分片、`superres-v1` 参数哈希检查点、跳过已完成分片、中断/取消保留、完成后 concat + 原音轨并清理检查点；`upscale_video_file` 新增 `resume=True, chunk_seconds=30.0`，长视频自动分片、短视频仍单管道）；批量处理新增工作流 `ai_superres`（`WORKFLOWS` 7 个，`_STEP_MODULES` 含 `superres`，批量页复用高清参数面板，默认 `model_key=real-esrgan-x4plus`，模型未下载时明确报错）；小组联动新增自动分工 `ai_superres`（AI 超分 Real-ESRGAN）；版本号升至 0.10.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`、README）。
  - 测试：`tests/test_v010.py` **33 例**（新增 AI 超分分片续跑/跳过已完成分片/保留原音轨、批量 `ai_superres` 工作流与模型缺失提示、批量页工作流参数、小组分工、快速高清/格式转换页对比按钮）；`tests/test_v050.py` 工作流数 6→7；设置页模型列表补齐 2 个 Real-ESRGAN（修复 `test_v070::test_settings_page_v070_sections`）；全量回归 **135 passed, 8 skipped in 51.89s**（版本号冒烟 0.10.0，导入 app 不加载 torch）。手动验证：真实 x4v3 权重在 CUDA 上对 60×40 图片超分到 120×80 成功（12.6s 含加载）；对 64×48 3 帧视频（含 AAC 音轨）2× 超分到 128×96 且保留原音轨（5.2s）。真实 x4plus 仅验证权重加载（CPU），未跑 CUDA 前向。临时权重放在 `J:\dev\.cache\tmp\esrgan\`，未放入 `models/`，下载器下载流程未实测。
  - 未完成：v0.10.0 安装包重建与冻结版冒烟；真实 x4plus CUDA 前向与真实模型下载器实测；第二批 v0.11.0（OCR 自动选区、隐私打码页、去码 CodeFormer 待许可证确认、移动水印跟踪）。


- 2026-12-30：v0.11.0 第二批（OCR 自动选区 / OCR 候选、隐私打码、移动水印跟踪；**文档、版本号、安装包与冻结版冒烟均已完成**）：
  - OCR：新增 `app/engines/ocr.py`（`OcrEngine` 延迟加载 RapidOCR、`OcrLine`/`WatermarkCandidate`、边角/短文本/小字号启发式打分、候选扩边合并、视频多帧聚类 `cluster_video_candidates`、`find_ocr_models` 支持 `JINGYING_OCR_DIR`）；新增 `app/ui/ocr_dialog.py` 候选勾选对话框；去水印页新增「OCR 自动选区」并写入选区（图片 mask / 视频 regions）。注册 `rapidocr-v4`（3 个 ONNX 共约 16.2 MB，SHA256 固定，ModelScope RapidAI/RapidOCR，Apache-2.0），`FEATURE_MODELS` 新增 ocr/face/privacy。
  - 移动跟踪：新增 `app/engines/tracker.py`（`TemplateTracker` 局部模板匹配、平滑 0.85、速度外推、失败保持、模板缓慢更新；`track_sequence`、`keyframes_from_boxes`）；`video_pipeline.process_video(..., moving=False)`，移动模式跳过 30 秒分片检查点路径、首帧选区逐帧跟踪修复并关闭光流平滑；去水印页新增「移动水印跟踪」复选框（仅视频显示）。移动模式明确不支持分片断点续跑。
  - 隐私打码：新增 `app/engines/privacy.py`（YuNet 优先/Haar 回退人脸检测、身份证/手机/银行卡/邮箱/车牌正则、mosaic/blur/solid 遮挡、图片保留 alpha 的 `mask_image_file`、rawvideo 管道保留原音轨的 `mask_video_file`、手动区域解析与区域合并）；新增 `app/ui/pages/privacy_page.py` 完整页面；主窗口新增第 15 页（索引 14，位于「处理工具」分组末尾），原 0–13 索引不变；批量处理新增 `privacy_mask` 自动工作流（WORKFLOWS 8 个），小组联动新增自动 `privacy_mask` 与人工 `privacy` 分工。注册 `yunet-face`（232,589 B，OpenCV Zoo，Apache-2.0）。修复 `merge_privacy_regions` 内部额外外扩 2px 且未裁剪坐标的问题（改为不额外外扩并裁剪到画面内）。
  - 真实模型验证：用 `scripts/download_models.py --dir J:\dev\.cache\tmp\models_v011_test` 实际下载 `yunet-face` 与 `rapidocr-v4` 并 `--check` 通过；真实 OCR 识别合成图正文与右下「示例水印」，水印候选只剩「示例水印」0.88；YuNet 对真实人脸图（512×512）返回人脸框 `(188,156,186,260)`，`backend()=="yunet"`；隐私图片/视频手动打码、移动跟踪 FakeEngine 视频、批量流程均验证。进一步用真实模型跑通隐私视频端到端：以真实人脸图叠加「联系电话 13812345678」生成 12 帧/512×512/含 AAC 音轨测试视频，`mask_video_file(detect_faces=True, detect_text=True)` 输出 12 帧、`faces=1`、`text_matches=1` 且保留原音轨。
  - 测试与文档：新增 `tests/test_v011.py` 26 例（含构建裁剪 `rapidocr_onnxruntime/models` 校验）；旧测试页面数 14→15（`test_workbench_gui.py`、`test_v060.py`）、工作流数 7→8（`test_v050.py`）；全量回归 **161 passed, 8 skipped in 70.52s**（首次运行约 3.5 分钟，含 torch 冷启动导入）。版本号统一升至 0.11.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`、README）；`pyproject.toml`/`requirements-core.txt` 增加 rapidocr-onnxruntime、onnxruntime；README 更新十五模块、模型清单、限制说明；ARCHITECTURE 追加第 18 节；`build_windows.ps1` 增加 OCR/隐私/跟踪隐藏导入与 `--collect-all rapidocr_onnxruntime`，`prune_dist.py` 构建后删除 `rapidocr_onnxruntime/models` 以继续满足「模型不随包分发、按需下载」。
  - 构建与安装验证：`build_windows.ps1` 重新构建冻结目录成功，PyInstaller 分析/收集正常，`prune_dist.py` 删除 6,344 个文件/缓存目录、释放 **144.7 MB**（4,900.5 → 4,755.8 MB，568 文件）；确认 `dist\JingYing\_internal\rapidocr_onnxruntime\models` 未随包（models=True→False）、`config.yaml` 与 `onnxruntime` 3 个 DLL/PYD 齐全；PYZ 校验包含 `app.engines.ocr/privacy/tracker`、`app.ui.pages.privacy_page`、`app.ui.ocr_dialog`、`rapidocr_onnxruntime.main`、`onnxruntime`。冻结版 offscreen 冒烟 10 秒存活、工作集 **94.9 MB**。`build_installer.ps1` 生成 `dist\净影工作台-0.11.0-安装包.exe` **1,911.10 MB（1.87 GB）**（payload 1,909.8 MB，533 文件）；静默安装（`/S --no-launch --no-shortcut`，因 C 盘余量不足自动落到 `J:\Programs\JingYing`，耗时约 5 分钟）后 `file_manifest.json` 确认 0.11.0/568 文件、无 OCR 模型；安装版 offscreen 冒烟 10 秒存活、工作集 95.5 MB；随后执行自带 `uninstall.ps1` 清理测试安装并确认目录与注册表项均已移除（未留快捷方式）。`dist\release\latest.json` 已更新为 0.11.0（568 文件）。
  - 未完成/待确认：**去码修复（CodeFormer/GFPGAN）仍未开始，卡在许可证与合规选型确认**；v0.10.0 安装包未单独重建（已由 v0.11.0 安装包覆盖包含）；移动水印真实视频未实测，逐帧轨迹预览未做；OCR/隐私在冻结版内的真实模型调用未单独执行（源码真实模型链路已验证，冻结版仅启动冒烟与模块/文件校验）。

- 2026-12-30：v0.11.0 去码/人脸修复选型确认与提交前整理：
  - 许可证核对：CodeFormer 官方 `LICENSE` 为 NTU S-Lab License 1.0，仅明确允许非商用源码/二进制使用与再分发，商用需联系作者；官方未单独授予预训练权重商用许可，检测、人脸解析、Real-ESRGAN 等辅助组件/权重仍需逐项保留许可声明。GFPGAN 顶层虽为 Apache-2.0，但 LICENSE 明确排除第三方组件，其中 NVIDIA StyleGAN2 相关条款限定研究/评估等非商用用途、DFDNet 为 CC BY-NC-SA 4.0，完整官方管线不能视为可直接商用。
  - 用户确认选择 **CodeFormer 路线**：后续如实现，仅作为用户自行下载权重的可选实验能力，不随安装包分发、不默认下载；下载前展示非商用许可、来源、SHA256 与授权确认，设置/模型审查中标记 `non_commercial`。功能定位限定为本人或已授权的老照片/低清人脸增强修复，不宣传为“还原被马赛克销毁的信息”或绕过隐私遮挡；处理他人人脸前提示取得单独同意，输出标注 AI 生成/增强。
  - 本次仅把选型结论与此前补齐的 `models/README.md`（`yunet-face`、`rapidocr-v4` 下载/校验/许可说明）纳入 v0.9.0–v0.11.0 综合提交；CodeFormer 引擎、模型注册、UI 与测试尚未实现，不提前标记完成。

- 2026-12-30 下午：v0.11.1 CodeFormer 授权人脸增强首版实现（未提交）：
  - 新增 `app/engines/vendor/codeformer_arch.py` 与官方 `CODEFORMER_LICENSE.txt`：从官方 VQGAN/CodeFormer 推理结构裁剪 BasicSR registry、判别器、训练损失和 Gumbel 等未用依赖，保留参数模块名以便加载官方 `codeformer.pth`；本地实例化约 94,112,707 参数。
  - 新增 `app/engines/face_restore.py`：YuNet 五点关键点、FFHQ 512 相似变换对齐、CodeFormer `w=fidelity, adain=True` 延迟推理、椭圆羽化掩码逆变换贴回、多人脸逐张处理、进度/取消、图片文件往返与 alpha 保留；复用隐私模块图片读写。
  - `scripts/download_models.py` 注册 `codeformer-v010`（376,637,898 B，GitHub Release v0.1.0，`face_restore` 分类，NTU S-Lab License 1.0 非商用），`FEATURE_MODELS["face_restore"]` 与 YuNet `face` 关键点依赖；`ALL_MODEL_KEYS` 变为 12。SHA256 `1009e537e0c2a07d4cabce6355f53cb66767cd4b4297ec7a4a64ca4b8a5684b7` 暂来自第三方社区清单，因官方直连约 30–40 KB/s 主动停止下载，尚未在本机完整下载并独立复核。
  - 快速高清页新增第三模式「授权人脸增强（CodeFormer，实验）」：保真度 0–1（默认 0.5）、素材授权勾选、仅图片、CodeFormer/YuNet 分别按需确认下载、输出后缀 `_face_restore`、前后对比和 AI 生成提示；设置页与主窗口 tooltip 同步说明；`build_windows.ps1` 增加 engine/vendor 隐藏导入。未接批量、小组联动、视频逐帧、Real-ESRGAN 背景增强和人脸解析。
  - 新增 `tests/test_face_restore.py` 8 例（注册/安全快速审查、对齐、羽化贴回、多人脸与进度、无人脸、取消、文件往返、UI 授权与视频禁用）；更新 `tests/test_v010.py` 高清模式数 2→3。全量 `QT_QPA_PLATFORM=offscreen pytest -q`：**169 passed, 8 skipped in 58.44s**。真实权重推理、真实人脸端到端效果、冻结打包和安装包尚未验证/重建。
  - 版本号升至 **0.11.1**（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；README、`models/README.md`、`docs/ARCHITECTURE.md` 第 19 节已同步合规边界、模型信息、限制与测试结果。改动尚未 git commit。

- 2026-12-30 傍晚：v0.11.1 Windows 冻结构建与安装包完成（未提交、未发布更新源）：
  - `scripts/build_windows.ps1` 构建成功：PyInstaller COLLECT 完成，`prune_dist.py` 删除 6,344 个文件/缓存目录、释放 144.7 MB（4,900.5 → 4,755.8 MB）；更新器、`file_manifest.json` 与 `dist/release/latest.json` 均生成。构建日志：`J:\dev\.cache\logs\jingying-0.11.1-build.log`。
  - 构建后发现 CodeFormer 许可证原文未作为数据文件收集；已在 `build_windows.ps1` 增加 `app/engines/vendor/CODEFORMER_LICENSE.txt` → `licenses/codeformer` 的 `--add-data`，并对当前冻结目录补入同一文件后重算清单。最终 `dist\JingYing` 物理文件 570 个（清单受管文件 569 个，差额为清单自身），共 4,986,934,800 字节；`_internal\models` 不存在，`_internal\licenses\codeformer\CODEFORMER_LICENSE.txt` 与更新器存在。
  - PyInstaller xref 依赖图包含 `app.engines.face_restore`、`app.engines.vendor.codeformer_arch`；冻结版 offscreen 启动 25 秒存活，stdout/stderr 均为 0 字节。因 CodeFormer 为点击后延迟导入，本次未在冻结包内执行真实权重推理。
  - `scripts/build_installer.ps1` 生成 `dist\净影工作台-0.11.1-安装包.exe`：2,003,938,437 字节（1.866 GiB），SHA256 `d3056ce465bddf408c0daab15009b1b06052d839a6c3a469033e4f21fb12bb33`；`payload.7z`（2,002,583,157 字节）7z 完整性测试通过，许可证可从载荷中解压，载荷不含 `_internal\models`。旧 `净影工作台-0.11.0-安装包.exe` 保留。
  - 构建脚本自动把 `dist/release/latest.json` 生成为 0.11.1/569 个受管文件；构建前 0.11.0 清单备份为 `dist/release/latest-0.11.0-before-v0.11.1-build.json`。尚未上传/发布线上更新源，尚未执行静默安装、安装后启动和卸载冒烟。
  - 构建计划已回填：`docs/V0.11.1-CodeFormer构建计划.md`。

- 2026-12-30 18:05：v0.11.1 真实模型与安装卸载复验通过，并完成本地提交准备：
  - YuNet 下载到 `J:\dev\.cache\tmp\models_v0111_test\face_detection_yunet_2023mar.onnx`（232,589 字节，SHA256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`）。
  - CodeFormer 从官方 Release 下载到 `J:\dev\.cache\tmp\models_v0111_test\codeformer.pth`：376,637,898 字节，SHA256 `1009e537e0c2a07d4cabce6355f53cb66767cd4b4297ec7a4a64ca4b8a5684b7`；下载器 `--check` 与 `audit_model(deep=True)` 均通过，无错误/警告。
  - 真实 E2E 使用 RandomUser 公开示例肖像 `women/68.jpg`，128×128 主动降为 64×64、JPEG q18；YuNet 检测 1 张脸，CodeFormer 真实加载推理成功，输出尺寸一致，平均像素差 4.653。对比证据归档在 `outputs/samples/codeformer/2026-12-30-real-e2e/`（该目录为本地产物，不入库）。受同时进行的安装包解压磁盘竞争影响，脚本记录耗时约 1,039.6 秒，不代表独占性能基准。
  - 安装包静默安装到 `J:\Programs\JingYing-v0.11.1-smoke`：退出码 0，清单版本 0.11.1/569，`_internal\models` 不存在，CodeFormer 许可证和更新器存在；安装版 offscreen 启动 25 秒存活。随后静默卸载退出码 0，安装目录与 `HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\JingYing` 均清除。
  - 仍未覆盖：侧脸/多人重叠/老照片划痕等复杂样本、统一模型下载弹窗 GUI 走查、冻结安装包内点击 CodeFormer 的 GUI 推理、干净系统跨电脑抽测、线上 Release/更新源发布和 `git push`。
  - 构建计划第 3 节进度更新为 44/48；本批 CodeFormer、测试、文档、进度表和构建脚本修正随后形成本地 Git 提交 `e86bc0c`。

- 2026-12-30 19:12：v0.11.1 GitHub 仓库与 Release 发布：
  - 创建公开仓库 `https://github.com/asd0504/jingying-workbench`，本地 `master` 分支更名为 `main` 并推送 14 个提交；`v0.11.1` 标签已推送。
  - 发布正式 Release `https://github.com/asd0504/jingying-workbench/releases/tag/v0.11.1`。安装包资产实际上传名为 `JingYing-Workbench-0.11.1-Setup.exe`（GitHub Release 资产名会把中文文件名规范化为 `-`），中文展示标签为「净影工作台 0.11.1 Windows 安装包」；资产大小 2,003,938,437 字节，SHA256 与本地一致，HEAD 下载校验返回 200 且 `Content-Length` 一致。
  - 发布过程中因脚本文件名兼容问题产生过一个空草稿（release id `503799419`），已确认无资产后删除；正式 Release id 为 `503799914`。
  - `dist/release/latest.json` 与 `files/` 硬链接增量目录仍只在本地准备完成；尚未配置 HTTPS 静态更新源，未发布应用内增量更新。

- 2026-12-30 19:35：v0.11.1 CodeFormer 复杂样本走查（源码真实模型，非冻结包 GUI）：
  - 使用 CodeFormer 官方 `whole_imgs` 7 张公开样本（多人合影、低清老照片、眼镜、3/4 侧脸、发型边缘）与 1 张由 `04.jpg` 合成的划痕/噪点/褪色样本，共 8 组；YuNet 均检测到人脸，合计 18 张，无推理异常。产物在 `outputs/samples/codeformer/2026-12-30-complex-walkthrough/`（Git 忽略），含原图、输出、对比图、放大图、`walkthrough-metrics.json` 与 `fidelity-metrics.json`。
  - 性能：本进程首次 4 脸推理记录约 237.7s（疑似首次 CUDA/依赖初始化、磁盘或安全软件扫描竞争，根因未确认）；同进程后续 4 脸约 0.8–1.0s、单脸约 0.2s。第二个进程首次 4 脸 f=0.1 为 7.18s，随后恢复亚秒级；不能作为独占性能基准。
  - 画质结论：多人未观察到串脸；低清合影会产生皮肤纹理/牙齿/眼部“生成感”，f=0.1 可能改变表情、年龄和发型遮挡细节，f=0.5/0.9 身份保持更好但仍有磨皮、肤色与颈部不一致；刘海/发际线/耳饰边缘可能出现贴回边界或纹理差异。跨脸划痕和严重遮挡不属于 CodeFormer 修复能力，划痕会残留或形成黑白伪影，需额外 inpainting/手动修复；后脑勺等非人脸按设计忽略。极端侧脸、严重遮挡和真实破损老照片仍未覆盖。
  - 建议：身份敏感场景默认保真度可评估从 0.5 上调至 0.7–0.9，并在 UI 明确“不处理划痕/遮挡/缺失区域重建”；后续若要支持划痕修复，应增加独立 inpaint 预处理或手动遮罩修复，而不是依赖 CodeFormer。

- 2026-12-30 19:58：v0.11.1 正式安装到本机：
  - 安装前经用户确认关闭正在运行的开发版 `dist\JingYing\JingYing.exe`（PID 24844）。因 C 盘仅剩约 3.4 GB，使用安装器静默参数 `/S --no-launch /D=J:\Programs\JingYing` 安装到 J 盘；安装器退出码 0，日志 `J:\dev\.cache\logs\jingying-install-v0111-local.log`。
  - 安装目录 `J:\Programs\JingYing` 共 572 个文件、约 4.64 GB；`file_manifest.json` 为 0.11.1/569 个受管文件，无 `_internal\models`，含 CodeFormer 许可证、`_internal\tools\updater\JingYingUpdater.exe`、`_internal\tools\ffmpeg\bin\ffmpeg.exe/ffprobe.exe` 与卸载脚本。
  - 已创建桌面和开始菜单快捷方式「净影工作台」，卸载注册表项为 `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\JingYing`，DisplayVersion=0.11.1，UninstallString 指向安装目录 `uninstall.ps1`。
  - 安装版以 `QT_QPA_PLATFORM=offscreen` 启动 20 秒存活（PID 18676，工作集约 95.2 MB），随后由校验脚本关闭；未做安装包内真实模型 GUI 点击推理。旧的「净影工作台-v0.11.1-GUI冒烟」开始菜单快捷方式仍指向源码 `dist` 目录，未删除。
  - 2026-12-30 20:20 经用户明确选择永久删除旧安装包：删除 `dist` 下 0.7.0、0.8.0、0.8.1、0.8.2、0.9.0、0.11.0 共 6 个旧版安装包，保留 `净影工作台-0.11.1-安装包.exe`；未删除冻结目录、增量更新目录和 `payload` 构建中间产物。

- 2026-12-30 21:00：v0.11.2 安装版无响应热修（构建中）：
  - 用户反馈正式版点击「AI 换装」后页面未跳转并出现无响应。Windows 事件记录两次退出：20:31 `JingYing.exe` 异常 `0xc0000409`、异常数据 7、偏移 `0x221d5`；20:35 带 `PYTHONFAULTHANDLER` 重启进程约 45 秒退出，退出码无符号换算为 `0xE06D7363`，重定向 stdout/stderr 无 Python 堆栈。WER 模块显示崩溃前已加载 `torch_cuda.dll`、`cudnn64_9.dll`、`nvcuda.dll` 与网络套接字模块；独立 PyTorch CUDA 2048² 矩阵计算通过，排除基础 CUDA 不可用。
  - 源码诊断模式（`python -X faulthandler -m app.main`，日志 `J:\dev\.cache\logs\jingying-source-20261230-203649.*`）未退出，但复现连续切页时长时间 `Responding=False`。冷启动分段计时：`import torch` 约 5.26s，AI 换装页构造约 6.65–6.68s（主要为同步 CUDA 探测），其他可疑页面约 0.02–1.52s；`OutfitPage` 构造会经 `outfit_defaults() → active_profile() → detect_gpu()` 在 Qt 主线程导入 torch。
  - 代码修复：`app/runtime/device.py` 抽出 `query_nvidia_smi()`；`gpu_profile.detect_gpu()` 默认走 nvidia-smi、加锁缓存且 `active_profile()` 界面路径不再回退导入 torch，深度 torch 探测保留为 `detect_gpu_with_torch()`。`MainWindow._switch_page()` 首次构造前先显示占位页/标题并处理事件、使用等待光标，增加 `_page_switching` 重入保护，页面显示回调异常写日志而不是静默吞掉。
  - 新增 `app/runtime/log_setup.py`：冻结版/源码版日志写入 `%LOCALAPPDATA%\JingYing\logs\jingying.log`、`fault.log`、`stdout.log`、`stderr.log`，启用 faulthandler、`sys.excepthook` 与 `threading.excepthook`；`app/main.py` 获取单实例锁后立即初始化。版本号升至 `0.11.2`，README 更新 v0.11.1 已完成事实与 v0.11.2 修复说明。
  - 新增 `tests/test_v0112_startup_responsiveness.py` 3 例：子进程断言显卡档位和换装页构造不导入 torch、导航重入守卫、用户数据目录文件日志。相关 45 例通过；全量 `172 passed, 8 skipped in 348.55s`。
  - 21:00–21:47 完成冻结构建和安装包：`scripts/build_windows.ps1` 与 `scripts/build_installer.ps1` 均成功；冻结目录裁剪后 569 个受管文件、4.64 GB，`dist/release/latest.json` 与安装目录清单均为 0.11.2。安装包 `dist/净影工作台-0.11.2-安装包.exe` 大小 `2,003,943,286` 字节，SHA256 `35C2D7A251FCD82F4313EB61CE781515819DD621593613423B99EBD55D97EB52`；构建日志 `J:\dev\.cache\logs\jingying-0.11.2-build-20261230-210003.log`、`jingying-0.11.2-installer-20261230-210003.log`。
  - 21:52–22:13 静默覆盖安装到 `J:\Programs\JingYing`，安装器退出码 0；注册表 DisplayVersion=0.11.2，安装清单 569 文件，桌面快捷方式仍指向正式目录。安装日志 `J:\dev\.cache\logs\jingying-install-v0112-20261230-215202.log`。
  - 22:14:55 启动正式版 PID 24232；30 秒后进程存活、`Responding=True`、窗口标题「净影 · 桌面工作台」、工作集约 159 MB。`%LOCALAPPDATA%\JingYing\logs\jingying.log` 写入 `version=0.11.2 frozen=True` 启动记录；`fault.log` 记录一次 `0x8001010d` 首帧 COM 异常但进程未退出。桌面自动化隔离会话未能绑定主桌面窗口，尚未自动点击「AI 换装」；冻结包内真实点击与模型推理仍需人工/GUI 会话确认（对应未完成项 #50）。

- 2026-12-31 10:21：v0.11.2 安装版 GUI 验收实测与冻结包真实模型取证（仅读与点击验证，未改代码）：
  - A1 通过：桌面自动化绑定安装版 `J:\Programs\JingYing\JingYing.exe`（PID 24236，窗口「净影 · 桌面工作台」），点击侧栏「AI 换装」立即响应并切换为「净影 · AI 换装」，页面提示换装模型未就绪（缺 13 个文件、约 1.99 GB，不自动下载）；随后连续点击「视频生成」「文生图」「模型部署」再回「AI 换装」，每次标题正确、无卡顿、进程未退出；关闭窗口正常退出。`jingying.log` 记录 `version=0.11.2 frozen=True`、`executable=J:\Programs\JingYing\JingYing.exe`；`fault.log` 仍每次启动记一条 `Windows fatal exception: code 0x8001010d`（`main.py line 106/115`）但进程存活。
  - A2 进行：同一安装版进入「隐私打码」页（「自动人脸打码」与「OCR 敏感文字」默认勾选；模型目录 `J:\dev\.cache\tmp\models_v0111_test`，OCR 三件 ONNX 已成功下载）。640×360 合成图 `J:\dev\.cache\tmp\privacy_test.png` 预览返回「人脸 0 处，敏感文字 2 处，共 2 个遮挡区域」；再载入 1204×645 多人脸样本 `outputs\samples\codeformer\2026-12-30-complex-walkthrough\source\02.png` 返回「人脸 4 处，敏感文字 0 处，共 4 个遮挡区域」。证明冻结包内 YuNet 与 RapidOCR 的真实推理链路可用；CodeFormer、LaMa、Real-ESRGAN、SD1.5 inpaint 等其余模型在冻结包内尚未逐一点击验证。测试窗口已点击标题栏「关闭」退出，并已释放桌面控制。
  - 未做/待确认：v0.11.2 尚未 git commit、打 tag、推送 GitHub 或发布 Release；A4 增量更新源 HTTPS 静态根 URL 待定，`dist/release/latest.json` 仅在本地；旧开始菜单快捷方式「净影工作台-v0.11.1-GUI冒烟.lnk」仍指向源码 `dist`，未删除（删除需用户确认）。

- 2026-12-31 10:35：v0.11.2 本地提交完成，B 组 b1 模型许可复核：
  - 重跑 `tests/test_v0112_startup_responsiveness.py`：3 passed in 12.56s。随后 `git commit` 提交 10 个文件为 `354c1a6 fix: 修复 AI 换装页卡死并加固启动日志（v0.11.2）`（348 插入 / 42 删除，新增 `app/runtime/log_setup.py`、`tests/test_v0112_startup_responsiveness.py`）。按约定**未打 tag、未 push、未发布 Release**，`origin/main` 仍停在 `5d23882`。
  - 按清单 b1 联网复核 `app/engines/model_catalog.py` 许可字段，输出 `docs/MODEL_LICENSE_REVIEW_20261231.md`：发现 4 处与官方原文不一致——`qwen-image-2.1` 实为 Qwen Research License（非商用，商用需另签，旧版 20B Qwen-Image 才是 Apache-2.0）；`ltx-video-2b` 代码 Apache-2.0 但权重为 LTXV Open Weights License；`mi-gan` MIT 仅覆盖代码、权重受 StyleGAN2/Co-Mod-GAN 非商用条款约束；`mat` 仓库未检出明确 LICENSE。`hunyuanvideo-1.5` 许可名称正确但需补充地域（不含 EU/UK/韩国）、月活 >1 亿另签、输出不得用于改进其他模型等限制；`flux2-klein-4b` Apache-2.0 仅限 4B/4B Base（9B 系为 FLUX Non-Commercial License）。`z-image-turbo`、`seedvr2-3b`、`qwen3.8-27b` 与本轮检索一致。其余条目列为“待核/沿用”。
  - 未改代码：`model_catalog.py` 许可文案修正与 b2 字段（family/variant/backend/distribution/license_tier）待用户确认后再提交。新文档为未跟踪文件，暂未 commit。

- 2026-12-31 11:05：b1/b2 落地（模型目录许可修正 + 字段扩展 + 部署页提示，版本号升至 0.11.3 源码，未构建）：
  - `app/engines/model_catalog.py`：新增 `LICENSE_TIERS`（permissive / openrail / conditional / non_commercial / unknown）、`LICENSE_TIER_LABELS`、`RESTRICTED_TIERS`、`DISTRIBUTIONS`（app_managed / external_backend / catalog_only）与 `license_tier_label()`、`is_restricted_license()`、`validate_catalog()`；26 条目录全部补齐 `family`、`variant`、`distribution`、`license_tier`（`backend` 字段原有，沿用并归一）。修正 4 条许可文案：`qwen-image-2.1` → Qwen Research License（non_commercial，source 改为 QwenLM/Qwen-Image-2.1）；`ltx-video-2b` → LTXV Open Weights License（权重）/ Apache-2.0（代码）（conditional）；`mi-gan` → MIT 仅代码、权重非商用（non_commercial）；`mat` → 许可待核（unknown）。补充 `hunyuanvideo-1.5`（conditional，地域与 1 亿 MAU 限制、来源改为 HunyuanVideo-1.5）、`flux2-klein-4b`（仅 4B 为 Apache）、`gemma4-12b`（conditional，Gemma Terms of Use）备注。许可分层分布：permissive 18、openrail 2、conditional 3、non_commercial 2、unknown 1。
  - `app/ui/pages/deploy_page.py`：按当前档位推荐列表对受限条目加 `⚠非商用 / ⚠有条件许可 / ⚠许可待核` 标记；新增 `license_label` 汇总显示受限模型名称、许可原文与中文说明（橙色文字），提示文字补充“仅作目录说明、不提供下载”。
  - 测试：新增 `tests/test_v0113_model_catalog_license.py` 5 例（目录校验与唯一性、4 条许可修正、distribution 与 status/backend 一致性、许可分层辅助函数、高显存档位下部署页许可提示）。全量 `QT_QPA_PLATFORM=offscreen pytest -q`：**177 passed, 8 skipped in 558.04s**（日志 `J:\dev\.cache\logs\jingying-pytest-20261231-v0113.log`）。
  - 版本号：`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`（`SERVER_VERSION` 从 0.11.1 同步到 0.11.3）均升至 0.11.3；README 增加 v0.11.3 说明。**仅源码改动，未构建冻结目录/安装包、未覆盖安装**（安装版仍为 v0.11.2）；下次构建时按 0.11.3 出包。
  - 文档 `docs/MODEL_LICENSE_REVIEW_20261231.md` 一并纳入本地提交；仍未打 tag、未 push。

- 2026-12-31 10:45：B 组 b3 抠图/分割模型评估与 C 组 c1 v0.12 创意画布实施计划（仅文档，未改代码）：
  - `docs/B3_MATTING_SEGMENTATION_EVAL.md`：联网核对 BiRefNet（ZhengPeng7，MIT，BiRefNet-portrait 885 MB、社区 BiRefNet_lite ONNX 约 224 MB，2026-12 官方发布 BiRefNet-V2 全部 MIT）、SAM2.1（Meta，代码与权重 Apache-2.0，tiny 38.9M / 约 156 MB，small 46M / 约 184 MB，base+ 80.8M / 约 324 MB）、MobileSAM（Apache-2.0，ViT-T，支持 ONNX 导出，社区 encoder/decoder ONNX 约 43 MB）。结论：三者许可均为 permissive，走 ONNX Runtime 独立推理（复用 rapidocr 已引入的 onnxruntime），不引入 torch 新依赖、不随包分发；不建议使用 BiRefNet HF 的 trust_remote_code。设计新增 `app/engines/matting.py`、`segment.py`，下载注册新增 `birefnet-lite`、`mobile-sam-encoder`、`mobile-sam-decoder`（ALL_MODEL_KEYS 12→15，FEATURE_MODELS 增 matting/segment），模型目录建议新增第 6 分类 `cutout`（需同步 recommendations 默认字典与 test_v090 断言）；界面不新增侧栏页面，先在去水印/隐私打码蒙版工具条加「一键主体」「AI 点选」并入独立抠图对话框；分 P0 预研（权重导出与一致性抽查、SHA256）→ P1 抠图 MVP → P2 MobileSAM 点选/框选 → P3 SAM2.1 视频跟踪。待确认：是否新增 cutout 分类、ONNX 来源取官方自导还是社区导出、入口方式、P3 排期。
  - `docs/V0.12-CREATIVE_CANVAS_PLAN.md`：v0.12 创意画布实施计划。技术路线 QGraphicsView/QGraphicsScene 原生（PySide6 6.8，不引入 QtWebEngine/NodeGraphQt 主路线），新增 `app/canvas/`（model/io/runner/cache）与 `app/ui/canvas/`（scene/node_item/edge_item/view/minimap/commands）+ `app/ui/pages/canvas_page.py`；主窗口接入第 16 页（index 15，放「创作」组 [8,9,10,15]），更新 `_page_titles`、`nav_tips`、`_page_factories`、`canvas_page` 属性，并同步 `tests/test_workbench_gui.py:27-28`、`tests/test_v060.py:260` 的 15→16 断言。定义 `.jycanvas` schema_version=1（viewport/assets/nodes/edges，相对路径与 sha256，不含大张量）；首批 7 类节点 image_input / text_note / mask_edit / inpaint_lama / upscale / outfit / export；QUndoStack 撤销重做（Add/Remove/Move 合并/Edge/Param/Rename）；runner 仅支持单链（入度出度≤1、无环），逐节点执行、sha256 缓存键与 LRU 2GB 上限、Worker 线程与 CancelledError 取消；autosave 2 秒防抖 + 5 份 .bak；测试计划 tests/test_v012_canvas.py 及打包隐藏导入；里程碑 M0–M9 与风险表。待确认：是否新增第 16 页、首批节点范围、工程与缓存目录默认位置、是否先做 M1（模型+IO+单测）。

- 2026-12-31（用户确认 b3/c1 待确认项后）：v0.12 创意画布 M1 完成（纯逻辑，无 Qt）：
  - 新增 pp/canvas/__init__.py、pp/canvas/model.py（7 类节点注册表 image_input/text_note/mask_edit/inpaint_lama/upscale/outfit/export 与参数默认值；Graph/Node/Edge/Asset 数据类与 to_dict/from_dict；validate_graph；单链 primary_chain：恰好一个起始节点、主输出必须连接、无环、mask 辅助边须来自上游、导出节点无输出）。
  - 新增 pp/canvas/io.py：工程目录 project.jycanvas（schema_version=1）、原子保存 + 备份轮转 bak1..bak5、autosave 与 newer_than_main 判断、resolve_asset 越界校验（拒绝绝对路径与 ..）、import_asset 复制 + sha256 + 尺寸、sanitize_name、list_projects；修复 sanitize_name 仅由非法字符替换出的下划线组成的名字（如 "///"）也被拒绝。
  - 新增 	ests/test_v012_canvas.py 13 例：注册表、序列化往返、删节点清边、连线拒绝（无端口/类型不匹配/自环/重复/目标占用）、成环与重复 id/非法状态校验、单链错误分支、下游 mask 成环拒绝、工程新建/往返、备份轮转、损坏 JSON/不支持 schema/非法图保存拒绝、名称清洗与路径越界、资源导入与自动保存、项目列表。QT_QPA_PLATFORM=offscreen pytest -q tests/test_v012_canvas.py → 13 passed in 0.77s。
  - 计划书 docs/V0.12-CREATIVE_CANVAS_PLAN.md 里程碑表 M1 已勾选。本地提交 cda21e3（未 push、未打 tag）。下一步：M2 画布场景/节点/连线/视图 UI 原型（app/ui/canvas/*），或 b3 P0（BiRefNet-lite / MobileSAM ONNX 下载与推理预研）。

- 2026-12-31（M2 画布 UI 原型）：新增 `app/ui/graph/` 图元层并全部有单测：
  - 目录改名说明：工程原有 `app/ui/canvas.py`（ImageCanvas 蒙版编辑器），新建同名包 `app/ui/canvas/` 会遮蔽旧模块导致 `from app.ui.canvas import ImageCanvas` 失败，故新包定名 `app/ui/graph/`（`app/ui/canvas.py` 未动）；计划书 §2.2 已补实现注记。
  - `commands.py`：AddNode/RemoveNode（连带恢复关联边）/MoveNode（按节点 id 合并）/AddEdge/RemoveEdge/ChangeParam（按 node+key 合并）/Rename 命令，redo/undo 保持数据模型与图元同步。
  - `node_item.py`：QGraphicsObject 圆角卡片（标题栏、状态圆点与状态色边框、缩略图、文字备注、参数摘要、端口圆点、运行中进度条、选中高亮、tooltip 状态/缓存键/错误）；`port_at` 端口命中；拖动结束提交移动命令；双击发 nodeDoubleClicked。
  - `edge_item.py`：三次贝塞尔连线，随节点移动实时更新（`update_path`），按端口类型着色，选中高亮，加宽点击热区。
  - `scene.py`：GraphScene 持有 Graph 与 QUndoStack（上限 200），`create_node/request_edge（非法连接回滚并 edgeRejected 提示）/remove_node/remove_edge/commit_node_move/set_param/rename_node/delete_selected/set_node_status/selected_nodes`，动态 sceneRect。
  - `view.py`：GraphView 滚轮锚点缩放 0.1–4.0、中键/右键/空格+左键平移、RubberBand 框选、端口拖线预览（虚线随鼠标，松开吸附目标或取消）、Esc 取消/Delete 删除/Ctrl+Z/Y 撤销重做/Ctrl+S 保存请求/Ctrl+Enter 运行请求/Ctrl+0 复位、`fit_nodes`。
  - `minimap.py`：Minimap 180×120 自绘节点包围盒与视口矩形，点击/拖动跳转，随视图滚动/缩放刷新。
  - 测试：`tests/test_v012_canvas.py` 新增 4 例 GUI 用例（图元/连线/移动跟随/非法连接提示/缩放限幅/小地图绘制；撤销重做栈；移动合并；框选删除与工程保存重载），`QT_QPA_PLATFORM=offscreen pytest -q tests/test_v012_canvas.py` → 17 passed in 1.08s；离屏渲染预览图确认卡片/连线/端口/小地图绘制正常。计划书里程碑表 M2 已勾选。本地提交 `87d9e11`（未 push、未打 tag）。
  - 下一步：M3 页面接入（`app/ui/pages/canvas_page.py` 工具栏/属性面板/菜单快捷键、主窗口第 16 页「创意画布」与 15→16 断言更新）。

- 2026-12-31（M3–M8 完成，v0.12.0 出包）：创意画布接入主窗口并打包验收：
  - 已完成（代码提交 d9123ff）：`app/ui/pages/canvas_page.py`、`app/canvas/cache.py`（缓存键 + LRU 2GB）、`app/canvas/runner.py`（单链执行器，LaMa 去水印/Real-ESRGAN 超分/outfit/export 引擎）、`app/ui/graph/mask_dialog.py`、主窗口第 16 页「创意画布」（创作组 [8,9,10,15]）、2 秒防抖自动保存、测试更新（`tests/test_v012_canvas.py`、`tests/test_workbench_gui.py`、`tests/test_v060.py`）；版本号 0.12.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；`scripts/build_windows.ps1` 补充 `app.canvas.*`、`app.ui.graph.*`、`app.ui.pages.canvas_page` 隐藏导入；README 增补 v0.12.0 说明。
  - 测试：专项 `tests/test_v012_canvas.py` + `tests/test_v0113_model_catalog_license.py` 31 passed；`tests/test_workbench_gui.py::test_workbench_navigation` 1 passed；全量 `QT_QPA_PLATFORM=offscreen pytest -q`：**203 passed, 8 skipped in 302.82s**（日志 `J:\dev\.cache\logs\jingying-pytest-20261231-v0120.log`）。
  - 构建：`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0120.log`），PyInstaller 打包后 prune 移除 6344 文件释放 144.7MB，产物 `dist\JingYing` 569 文件 4.64GB，`file_manifest.json` version 0.12.0；`dist\release\latest.json` 更新为 0.12.0（旧清单备份 `latest-0.11.2.json`）。冻结版 `dist\JingYing\JingYing.exe` 启动后 12 秒存活验证通过（旧版 latest.json 备份后覆盖）。
  - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0120.log`），`dist\净影工作台-0.12.0-安装包.exe` 2,003,902,807 bytes（1.87GB），SHA256 `64CC32D03852856FDB23EF936376192D757DF6A35D9ED21A98530F6D43FF69B5`；旧安装包 0.11.1/0.11.2 保留。未覆盖本机安装版（`J:\Programs\JingYing` 仍 0.11.2，待用户确认）。
  - 文档：`docs/V0.12-CREATIVE_CANVAS_PLAN.md` M1–M8 勾选并追加 §11「实施结果（v0.12.0，2026-12-31）」；`docs/ARCHITECTURE.md` 追加 §24 创意画布。未做：cutout 节点（BiRefNet，依赖 B3 P1）、M9（生成节点/多分支/批量）；未 push、未打 tag。

- 2026-12-31（v0.13.0 创意画布 M9 完成、出包并覆盖安装）：分支扇出/分支对比/批量运行/生成节点：
  - 代码提交 `e741707`：`app/canvas/model.py` 支持同一输出端口扇出多分支并新增 `execution_plan` 拓扑校验（`primary_chain` 保留兼容）；新增 `face_restore` / `text2img` / `video_gen` 三类节点；`app/canvas/runner.py` 新增三类引擎、`run_batch` 批量执行（单样本失败续跑，导出到 `exports/batch/NN_名称/`）、`image_input`/`mask_edit` 内容标识键使下游缓存随输入图与蒙版变化；`app/ui/graph/compare_dialog.py` 分支对比对话框；`CanvasPage` 新增「批量运行…」「分支对比」工具栏与 text 参数多行输入；版本号 0.13.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；`scripts/build_windows.ps1` 补充 compare_dialog/text2img/video_gen 隐藏导入。
  - 测试：新增 `tests/test_v013_canvas.py` 12 例；全量 `QT_QPA_PLATFORM=offscreen pytest -q`：**215 passed, 8 skipped in 329.55s**（日志 `J:\dev\.cache\logs\jingying-pytest-20261231-v0130-rerun.log`；首次全量在既有 v0112 用例处出现一次 Qt 离屏偶发 Aborted，重跑通过；随后 canvas/model 微调后专项 43 passed）。
  - 构建：`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0130.log`），`dist\JingYing` 569 文件 4.64GB，`file_manifest.json` 与 `dist\release\latest.json` 均为 0.13.0（旧清单备份 `dist\release\latest-0.12.0.json`）；冻结版 exe 启动 12 秒存活通过。
  - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0130.log`），`dist\净影工作台-0.13.0-安装包.exe` 2,003,882,296 bytes（1.87GB），SHA256 `E71709EBAA8CEE6061BDF56C59C1221194598107C8D0901FEDFA7259738EAAE0`；旧安装包 0.11.1/0.11.2/0.12.0 保留。
  - 覆盖安装：静默安装到 `J:\Programs\JingYing`（`/S --no-launch /D=J:\Programs\JingYing`），退出码 0，注册表 DisplayVersion=0.13.0，安装清单 0.13.0/572 文件，安装版 exe 离屏启动 15 秒存活通过；安装日志 `J:\dev\.cache\logs\jingying-install-v0130-20261231.log`。
  - 文档：`docs/V0.12-CREATIVE_CANVAS_PLAN.md` M9 勾选并追加 §12；`docs/ARCHITECTURE.md` 追加 §25；README 增加 v0.13.0 说明。未做：cutout（BiRefNet，依赖 B3 P1）、多分支异步并发、视频结果缩略图。

- 2026-12-31（v0.14.0 模型部署 2.0 保守版完成、出包并覆盖安装）：
  - 背景：用户截图反馈「对话助手」本地 Ollama 报 `[WinError 10061]`；排查确认本机未安装 Ollama、11434 无监听（非工作台故障）。用户确认方案 A（保守版）：允许部署页点击后调用 `ollama pull`（体积确认、进度与取消），同步改造对话助手错误提示与模型下拉联动，作为 v0.14.0 实施并完成测试→出包→覆盖安装→push。
  - 代码：`app/engines/deploy.py` 新增 Ollama 四态检测（未安装/已安装未运行/运行中暂无模型/就绪，`state`/`state_label`/`checked_at`）、`ollama_tag_for_model`/`normalize_ollama_tag`/`is_model_installed`/`recommended_ollama_models`、`start_ollama`（已安装未运行时无窗口启动 `ollama serve` 并轮询）、`pull_model`（POST `/api/pull` 流式进度回调 + `cancel_event` 取消 + error 转 RuntimeError）、`install_commands_text`/`pull_command`/`diagnostic_summary`；不下载二进制/模型。`app/ui/pages/deploy_page.py` 新增部署就绪清单（✅/⬜ 四项）、复制诊断摘要、Ollama 状态徽章与已装模型/检测时间、启动服务按钮、Ollama 本地模型卡片（推荐列表、可编辑标签下拉、拉取所选模型 + QMessageBox.question 体积确认 + 后台进度/取消、复制安装/拉取命令、复制拉取命令、重新检测、打开下载页），失败/取消仅状态栏反馈。`app/ui/pages/chat_page.py` 新增非阻塞 `error_banner`（去模型部署处理/改用在线 API/重试），覆盖 `_on_worker_failed` 不再弹框；本地模式按四态更新状态与模型下拉（已安装模型填充，保存模型未安装自动选第一个已安装）；`_on_send` 发送前探测并阻止未就绪发送（保留输入）；`_on_retry`；`on_page_shown` 保留输入刷新。`app/ui/main_window.py` 新增 `go_to_page(title)`。
  - 版本/文档：版本号 0.14.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；README 增加 v0.14.0 说明；`docs/ARCHITECTURE.md` 追加 §26；`tests/test_v014_deploy.py` 新增 15 例。
  - 测试：专项 15 passed；关联回归（test_v014 + test_v090 + test_v0113 + test_workbench_gui）52 passed；全量 `QT_QPA_PLATFORM=offscreen pytest -q`：**230 passed, 8 skipped in 427.98s**（日志 `J:\dev\.cache\logs\jingying-pytest-20261231-v0140.log`）。
  - 构建：`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0140.log`），`dist\JingYing` 569 文件 4.64GB，`file_manifest.json` 与 `dist\release\latest.json` 均为 0.14.0（旧清单备份 `dist\release\latest-0.13.0.json`）；冻结版 exe 离屏启动 12 秒存活通过。
  - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0140.log`），`dist\净影工作台-0.14.0-安装包.exe` **2,003,910,693 bytes**（1.87GB，较 0.13.0 的 2,003,882,296 bytes 仅 +28,397 bytes / 约 27.7 KB，体积基本不变），SHA256 `BB308362C00D991F33177BC1831520AA51108237A79C0B797A8562463016C48B`；旧安装包 0.11.1/0.11.2/0.12.0/0.13.0 保留。
  - 覆盖安装：静默安装到 `J:\Programs\JingYing`（`/S --no-launch /D=J:\Programs\JingYing`），21:14:25 开始、21:36:13 完成，注册表 DisplayVersion=0.14.0，安装清单 0.14.0/569 文件，目录 572 文件，安装版 exe 离屏启动 15 秒存活通过；安装日志 `J:\dev\.cache\logs\jingying-install-v0140-20261231.log`。
  - 未做/说明：不捆绑 Ollama 与模型、不静默下载；未打 tag（仅 push main）；`test_workbench_gui` 等既有测试通过；设计上「拉取模型」按钮仅 Ollama 运行中可点，安装/启动后点「重新检测」即刷新。


- 2026-12-31（v0.15.0 对话长剧情记忆完成、出包并覆盖安装）：
  - 背景：用户要求“设置长期记忆功能，上下文记忆功能，我想要长对话”，并确认“可以通过上文记忆回答对话式长剧情”的增强方案。
  - 代码：新增 `app/engines/chat_memory.py`（`%LOCALAPPDATA%/JingYing/chat/` 下的 `sessions.json`/`memories.json`/`settings.json` 原子写入与 `RLock` 保护；多会话 CRUD、首条消息自动标题、删除末会话自动补“新对话”、Markdown 导出；长对话滚动摘要：characters/relationships/timeline/scene/foreshadowing 五字段 + cursor，`summary_pending_range`/`needs_summary` 按 recent_rounds=10、summary_step_messages=4 触发，原文完整保留；长期记忆库偏好/角色/世界观/关系/剧情/事实六类，去重、停用、启再用；`build_memory_prompt_block` 分组截断，`build_context_messages` 按开关注入长期记忆与剧情摘要；`extract_memory_candidates` 提取最多 6 条候选并与已有记忆去重）。`app/engines/chat.py`：`build_messages(..., history_limit=0)` 限制原文历史条数。新增 `app/ui/chat_memory_dialog.py`（记忆列表启停、新增、删除、清空二次确认）。`app/ui/pages/chat_page.py`：会话下拉/新建/重命名/删除/导出/记忆管理；启用长期记忆、自动摘要开关、“记住此设定”、“从对话提取记忆”与记忆状态条；启动恢复活动会话；发送前仍做 Ollama 三态预检，用发送前历史 + 长期记忆 + 摘要 + 最近 N 轮拼装请求；回复后经 QTimer 异步触发自动摘要与每 6 条消息自动提取（第 6/12/18…条），默认候选需确认后写入，失败只写状态栏；重试撤回失败用户消息，清空重置会话消息与摘要。`scripts/build_windows.ps1` 新增 `app.engines.chat_memory`、`app.ui.chat_memory_dialog` hidden-import；`tests/conftest.py` 新增 autouse `_isolate_chat_data`（`JINGYING_CHAT_DIR` → tmp）。
  - 版本/文档：版本号 0.15.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；`README.md` 新增 v0.15.0 段落；`docs/ARCHITECTURE.md` 追加 §27。
  - 测试：新增 `tests/test_v015_chat_memory.py` 16 例；专项 16 passed；关联回归（v015 + v014 + v090 + workbench_gui + v0112）66 passed；全量 `QT_QPA_PLATFORM=offscreen pytest -q`：**246 passed, 8 skipped in 252.13s**（日志 `J:\dev\.cache\logs\jingying-pytest-20261231-v0150.log`）。
  - 构建：`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0150.log`），`dist\JingYing` 569 文件 4.64GB，`file_manifest.json` 与 `dist\release\latest.json` 均为 0.15.0（旧清单备份 `dist\release\latest-0.14.0.json`）；冻结版 exe 离屏启动 12 秒存活通过。
  - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0150.log`），`dist\净影工作台-0.15.0-安装包.exe` **2,003,976,186 bytes**（1.87GB，较 0.14.0 的 2,003,910,693 bytes +65,493 bytes / 约 64 KB），SHA256 `68F8EA9DBE272B8206200C306FEA68F2E077B92165C206D3E801D7DE4EF19E5E`；旧安装包 0.11.1/0.11.2/0.12.0/0.13.0/0.14.0 保留。
  - 覆盖安装：静默安装到 `J:\Programs\JingYing`（`/S --no-launch /D=J:\Programs\JingYing`），22:49:47 开始、23:11:50 完成，注册表 DisplayVersion=0.15.0，安装清单 0.15.0/569 文件，目录 572 文件，安装版 exe 离屏启动 15 秒存活通过；安装日志 `J:\dev\.cache\logs\jingying-install-v0150-20261231.log`。
  - 数据位置与说明：会话/记忆/设置存于 `%LOCALAPPDATA%\JingYing\chat\`；记忆数据不随安装包分发、覆盖安装不清除；只保留最近 recent_rounds 轮原文进请求，更早内容压缩进五字段摘要，原文仍完整保存在本地可导出；自动提取默认需确认后写入，未开启在线 API 时提取/摘要失败仅状态栏提示不影响聊天；未打 tag（仅 push main）。

- 2027-01-01（v0.16.0 快捷键与可自定义按键完成、出包并覆盖安装）：
  - 背景：用户提出“增加快捷键功能”，确认“需要可自定义按键”；按确认方案实现全局 21 条与各页 21 条共 42 条默认快捷键（详见 README v0.16.0 段落与 docs/ARCHITECTURE.md §28）。
  - 代码：新增 `app/ui/shortcuts.py`（ShortcutSpec/SHORTCUT_SPECS 42 条、ShortcutManager 读写 QSettings 的 `shortcuts/enabled` 与 `shortcuts/bindings`、normalize_key/pretty_key/sequence_for_key、scopes_overlap 作用域冲突、焦点规则 is_editing_widget/shortcut_allowed_in_focus、Invalid/Conflict 异常；覆盖加载冲突时回退默认）；新增 `app/ui/shortcut_dialog.py`（ShortcutDialog 一览/双击改键/单项恢复默认/全部恢复默认二次确认/总开关/内联冲突提示，KeyCaptureDialog 按键捕获与 Esc 取消/BackSpace 清除）。`app/ui/main_window.py` 新增 NAV_ORDER、SHORTCUT_TOOLTIP_MAP、QShortcut 创建与分发（_trigger_shortcut 检查总开关/作用域/焦点）、`_refresh_shortcuts` 仅激活“全局+当前页”快捷键以规避同窗口同键 ambiguous、`_apply_shortcut_tooltips` 动态追加并缓存原始 tooltip（索引 0 控件挂 MainWindow 上，页面对象取 self）、`_switch_page` 末尾刷新、`_call_page_shortcut` 调各页按钮/方法；去水印工具按钮、对话发送/新建/导出、画布撤销/重做/保存/运行/适应视图统一接入。`app/ui/graph/view.py` 移除硬编码 Ctrl+S/Ctrl+Enter/Ctrl+Z/Ctrl+Y/Ctrl+0；`app/ui/pages/canvas_page.py` tooltip 去硬编码键；`app/ui/pages/chat_page.py` 移除 eventFilter 硬编码 Ctrl+Enter；`app/ui/pages/settings_page.py` 新增“快捷键”卡片（总开关、管理按键…、提示）。`tests/conftest.py` 新增 autouse `_isolate_shortcut_settings`；新增 `tests/test_v016_shortcuts.py` 13 例。
  - 版本/文档：版本号 0.16.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；`scripts/build_windows.ps1` 增加 `app.ui.shortcuts`、`app.ui.shortcut_dialog` hidden-import；README 增加 v0.16.0 说明并更新当前阶段；`docs/ARCHITECTURE.md` 追加 §28。
  - 测试：专项 `tests/test_v016_shortcuts.py` 13 passed in 8.51s（日志 `J:\dev\.cache\logs\jingying-pytest-v016-shortcuts-2.log`）；全量 `QT_QPA_PLATFORM=offscreen pytest -q`：**259 passed, 8 skipped in 574.20s**（日志 `J:\dev\.cache\logs\jingying-pytest-v016-full-1.log`）。
  - 构建：`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0160.log`），`dist\JingYing` 569 文件 4.64GB，`file_manifest.json` 与 `dist\release\latest.json` 均为 0.16.0（旧清单备份 `dist\release\latest-0.15.0.json`）；冻结版 exe 启动 12 秒存活通过。
  - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0160.log`），`dist\净影工作台-0.16.0-安装包.exe` **2,003,986,382 bytes**（1.87GB，较 0.15.0 的 2,003,976,186 bytes +10,196 bytes / 约 10 KB），SHA256 `193127275E36E5CAB465076423247CFE6D44EA9CD2C0CE335E446B600023A7BF`；旧安装包 0.11.1/0.11.2/0.12.0/0.13.0/0.14.0/0.15.0 保留。
  - 覆盖安装：静默安装到 `J:\Programs\JingYing`（`/S --no-launch /D=J:\Programs\JingYing`），13:39:09 开始、14:02:37 完成（退出码 0），注册表 DisplayVersion=0.16.0，安装清单 0.16.0/569 文件，目录 572 文件，安装版 exe 启动 15 秒存活通过；安装日志 `J:\dev\.cache\logs\jingying-install-v0160-20270101.log`。
  - 说明：快捷键仅主窗口内生效（不注册系统全局热键）；键位/开关保存在本机 QSettings；未打 tag（仅 push main）。

- 2027-01-01（v0.16.1 对话滚动位置修复、出包并覆盖安装）：
  - 背景：用户反馈“对话内容会回到置顶，每次都要往下拉”；排查为 `ChatPage._render()` 用 `QPlainTextEdit.setPlainText()` 重建全文时 Qt 将光标/滚动条重置到文档开头。
  - 代码：`app/ui/pages/chat_page.py` 新增 `_scroll_display_to_bottom()`；`_render()` 后把光标移到末尾并立即滚到底部，同时用 `QTimer.singleShot(0, ...)` 布局后再次校正；发送插入“正在思考…”占位后同样滚到底部；`on_page_shown()` 末尾也滚到最新消息。`tests/test_v015_chat_memory.py` 新增 `test_chat_page_render_scrolls_to_bottom`（首次渲染与手动回顶后重绘均验证 `scrollbar.value()==maximum`）；`tests/test_v016_shortcuts.py::test_version_bumped` 更新断言为 0.16.1。
  - 版本/文档：版本号 0.16.1（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；README 增加 v0.16.1 说明并更新当前阶段；`docs/ARCHITECTURE.md` 追加 §29。
  - 测试：相关回归（test_v015_chat_memory + test_v016_shortcuts + test_workbench_gui）36 passed；全量 `QT_QPA_PLATFORM=offscreen`（TMP/TEMP 指向 J:\dev\.cache\tmp 避免 C 盘临时目录剩余空间不足干扰磁盘检查用例）**261 passed, 7 skipped in 130.23s**（日志 `J:\dev\.cache\logs\jingying-pytest-v0161-full-final.log`；首轮离屏 Qt 偶发 Aborted，第二轮 C 盘 tmp 仅余 372MB 导致 2 个磁盘检查用例失败，改用 J 盘临时目录后全通过）。
  - 构建：冻结前关闭本机运行中的 0.16.0 安装版（`J:\Programs\JingYing\JingYing.exe`）；`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0161.log`），`dist\JingYing` 569 文件 4.64GB，`file_manifest.json` 与 `dist\release\latest.json` 均为 0.16.1；冻结版 exe 启动 12 秒存活通过。
  - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0161.log`），`dist\净影工作台-0.16.1-安装包.exe` **2,003,975,059 bytes**（1.87GB，较 0.16.0 的 2,003,986,382 bytes -11,323 bytes），SHA256 `C2547D4E92D9826ABE6F94F9D8F9742ACF3877FD262B78E2AC88F103BCE39B10`；旧安装包保留。
  - 覆盖安装：静默安装到 `J:\Programs\JingYing`（`/S --no-launch /D=J:\Programs\JingYing`），18:23:59 开始、18:45:39 完成（退出码 0），注册表 DisplayVersion=0.16.1，安装清单 0.16.1/569 文件，目录 572 文件，安装版 exe 启动 15 秒存活通过；安装日志 `J:\dev\.cache\logs\jingying-install-v0161-20270101.log`。
  - 未打 tag（仅 push main）。

- 2027-01-01（v0.17.0 对话助手豆包风格改版与可收起侧栏完成、出包并覆盖安装）：
  - 背景：用户确认“对话界面参考豆包”“工具台侧栏可收起”，并明确默认项：侧栏收起时完全隐藏、主内容左上角悬浮 ☰ 展开；输入区默认 Enter 发送、Shift+Enter 换行，同时保留可改键的 Ctrl+Enter。
  - 代码：`app/ui/pages/chat_page.py` 新增 `MessageText`（助手 Markdown 渲染、自适应宽度与高度、主题调色板）、`ChatBubble`（用户右对齐气泡、助手左对齐带头像/名称/复制按钮、思考占位）、`ChatMessageList`（重建气泡、空状态欢迎语与四项快捷卡片、`scroll_to_bottom` 两次 `processEvents` 后定位底部）；页头精简为会话栏、模型胶囊、记忆与设置折叠按钮；新增可折叠设置面板 `chatSettingsPanel` 保留旧控件与逻辑；新增底部圆角输入区 `chatComposer`、错误提示条；`eventFilter` 中普通 Enter 发送、Shift+Enter 换行、Ctrl/Alt/Meta 组合键放行给 ShortcutManager；`refresh_theme()` 刷新消息配色。`app/ui/theme.py` 新增 `current_theme()/current_palette()` 与 v0.17 气泡/空状态/快捷卡片/输入区/模型胶囊/复制按钮/设置面板/侧栏开关 QSS。`app/ui/main_window.py` 侧栏 `self.sidebar` 加入 `«` 收起按钮，`content_wrap` 绝对定位悬浮 `☰` 展开按钮，`_load_sidebar_collapsed`/`_set_sidebar_collapsed` 用 QSettings `sidebarCollapsed` 持久化（默认展开），支持快捷键 `global.toggle_sidebar`，切换主题刷新已加载页面，更新对话占位文案。`app/ui/shortcuts.py` 新增“收起/展开侧栏”Ctrl+B（默认快捷键 42→43 条）。
  - 版本/文档：版本号 0.17.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；`tests/conftest.py` 会话级恢复 `sidebarCollapsed`；`tests/test_v016_shortcuts.py` 版本断言更新；新增 `tests/test_v017_chat_ui.py` 7 例；README 增加 v0.17.0 段落并更新当前阶段；`docs/ARCHITECTURE.md` 追加 §30。
  - 测试：新增专项 7 passed；关联回归（v015/v016/v014/v090/workbench_gui）77 passed；全量 `QT_QPA_PLATFORM=offscreen pytest -q`（TMP/TEMP 指向 `J:\dev\.cache\tmp`）**268 passed, 7 skipped in 466.88s**（日志 `J:\dev\.cache\logs\jingying-pytest-v017-full-1.log`）。
  - 构建：本地提交 `7601197`（树 `752d5b0`）；`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0170.log`），PyInstaller 构建成功，prune 移除 6344 个文件/缓存目录释放 144.7MB，产物 `dist\JingYing` 569 文件 4.64GB，`file_manifest.json` 与 `dist\release\latest.json` 均为 0.17.0（旧清单备份 `dist\release\latest-0.16.1.json`）。
  - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0170.log`），`dist\净影工作台-0.17.0-安装包.exe` **2,004,008,656 bytes**（1.87GB，较 0.16.1 的 2,003,975,059 bytes +33,597 bytes / 约 33 KB），SHA256 `EC9338EEF21800680143E08D36C5E0290D2DA7320BC9059EB120CDB2D57240F1`；旧安装包保留。
  - 覆盖安装：关闭运行中的 0.16.1 后静默安装到 `J:\Programs\JingYing`（`/S --no-launch /D=J:\Programs\JingYing`），约 20:13 开始、20:37 完成；注册表 DisplayVersion=0.17.0，安装清单 0.17.0/569 文件，目录 572 文件，安装版 exe 离屏启动 15 秒存活通过。
  - 发布：main 经 REST API 推送，最终远端提交 `51fcb9ff563f49049c0e437531593bc7d7cca0e9`，远端树 `752d5b02d1a61a0756772c9d10d9c26235e920ce` 与本地一致（仅 push main，未打 tag）。

- 2027-01-01（v0.18.0 对话助手豆包对比升级完成、出包并覆盖安装）：
  - 背景：用户要求“与豆包进行对比——排版，功能，智能，审查机制”，我基于本地代码给出四维对比与五条优先级建议（①流式输出、停止生成、重新生成；②消息级操作栏：复制用户消息、编辑重发、重新生成、删除单条；③增量追加气泡避免重建全部历史；④设置面板增加温度、最大回复长度、系统提示词；⑤可选对话审查开关复用 `content_safety`，个人可关闭、发布默认开启），用户回复“按照建议进行”。
  - 代码（本地提交 `3a7a9bcf96148c74b09d68d499f93a41c11605f9`，17 文件 +1202/-104）：`app/engines/chat.py` 新增 `parse_stream_delta()`、`send_chat_stream()`（OpenAI 兼容 `stream=true` SSE 逐行解析与 `on_delta` 回调；非 `text/event-stream` 响应自动回退整段 JSON；`cancel_event` 置位后停止并返回已生成部分；错误转中文 `ValueError`；流读中断保留已生成部分）与 `DEFAULT_TEMPERATURE=0.3`/`DEFAULT_MAX_TOKENS=2048`/`DEFAULT_REVIEW_ENABLED=True`、`load_generation_settings()`/`save_generation_settings()`（QSettings `chat/temperature` 0–2 clamp、`chat/max_tokens` 128–32768 clamp、`chat/system_prompt` 8000 字上限、`chat/review_enabled` 默认开启）。`app/ui/worker.py`+`app/ui/pages/shared.py` 新增 `Worker(wants_chunk=False)` 与 `chunk` 信号、`BaseTaskPage.start_stream_job()`。`app/ui/pages/chat_page.py`：`ChatBubble` 消息级操作栏（用户：复制/编辑/删除；助手：复制/重新生成/删除；`message_index`、`set_max_width` 用户约 72%/助手铺满）、`ChatMessageList` 增量方法 `append_message`/`begin_assistant_stream`/`update_assistant_stream`/`finish_assistant_stream`/`remove_active_assistant` 与 `editRequested/regenerateRequested/deleteRequested` 信号；`scroll_to_bottom` 移除内部同步 `QApplication.processEvents()`（该调用在 pytest-qt waitUntil 嵌套事件循环中导致挂死），改为增量方法 `QTimer.singleShot(0, scroll_to_bottom)`；`ChatPage` 新增 `_editing_index`/`_streaming_active`/`_streaming_parts`/`_stream_timer`（33ms 节流 `_flush_stream_ui`），发送先做输入审查与本地 Ollama 预检，再截断编辑消息，流式完成后处理停止部分保留、空回复占位“（模型返回空内容）”、输出审查命中替换“该回复未通过对话内容审查，已拦截。”且不把原文写入历史/会话，写入历史与会话并刷新记忆状态；消息操作 `_on_edit_message` 填回输入框编辑重发、`_on_regenerate_message` 二次确认后截断到上一条用户消息重发、`_on_delete_message` 二次确认后删除；`_truncate_history` 同步 `chat_memory.truncate_messages`；设置面板新增温度/最大回复/系统提示词/对话审查开关，review 开关切 `content_safety.review_prompt` 输入与输出关键词过滤，默认开启可关闭。`app/engines/chat_memory.py` 新增 `delete_message`/`truncate_messages`（越界抛 IndexError，摘要 cursor 收敛）。`app/ui/theme.py` 新增 `chatActionBtn` 样式；`tests/test_v018_chat_features.py` 新增 8 例，v014/v015 聊天发送桩改 `chat.send_chat_stream`，v017 适配用户消息操作栏并测用户复制，`tests/conftest.py` 会话级恢复四个 `chat/*` 键。
  - 版本/文档：版本号 0.18.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；`tests/test_v016_shortcuts.py::test_version_bumped` 断言 0.18.0；README 追加 v0.18.0 段落并更新当前阶段/功能表；`docs/ARCHITECTURE.md` 追加 §31（含 scroll_to_bottom processEvents 移除说明）。
  - 测试：专项 8 passed；v017+v018 15 passed；v014/v015/v016/v017/v018 关联回归 `60 passed in 35.30s`（`jingying-pytest-v018-targeted-3.log`）；全量 `QT_QPA_PLATFORM=offscreen pytest -q` 最终 `276 passed, 7 skipped, 1 warning in 160.07s`（`jingying-pytest-v018-full-2.log`；首次 683.82s，NoButtons 微调后重跑）。视觉验收用本机 QApplication 真实渲染并逐张检查了 `J:\dev\.cache\logs\v018-preview\01..07*.png`（气泡/操作栏/Markdown/设置参数/流式中隐藏操作栏；spinbox 原生箭头白块问题改 `NoButtons` 后正常）。
  - 真实 Ollama 流式联调：构建完成后用 `send_chat_stream(..., model=qwen2.5:3b)` 实测成功：首次请求触发模型加载耗时 65.41s 返回“测试”；模型驻留后 1.1s 返回 28 个 SSE 分片、43 字正文。注意：本次构建占用磁盘期间 Ollama `llama-server` 曾出现 GPU discovery watchdog 10s 超时与请求 90s 超时（`client connection closed before llama-server finished loading`），构建结束磁盘空闲后成功，非代码问题；默认 timeout=120s 建议预留首次模型加载时间（qwen3:4b 未做本次真实流式联调）。
  - 构建：`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0180.log`），PyInstaller 构建成功，prune 移除 6344 个文件/缓存目录释放 144.7MB，清单 569 文件 4.64GB（目录 570 文件含清单本身），`dist\JingYing\file_manifest.json` 与 `dist\release\latest.json` 均为 0.18.0。
  - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0180.log`），`dist\净影工作台-0.18.0-安装包.exe` **2,003,980,380 bytes**（1.87GB，较 0.17.0 的 2,004,008,656 bytes -28,276 bytes），SHA256 `4C169287B08CA1CC63A53A35EB321B5AE3CCF881B29BD170DC8D2DB59FC9875C`；旧安装包 0.11.1–0.17.0 保留。
  - 覆盖安装：静默安装到 `J:\Programs\JingYing`（`/S --no-launch /D=J:\Programs\JingYing`），22:20:25 开始、22:41:40 完成，退出码 0；注册表 DisplayVersion=0.18.0，安装清单 0.18.0/569 文件，目录 572 文件；安装版 exe 离屏启动 15 秒存活通过；安装日志 `J:\dev\.cache\logs\jingying-install-v0180-20270101.log`。
  - 发布：代码提交 `3a7a9bcf96148c74b09d68d499f93a41c11605f9`（本地树 `f0bd3a6e15571ba69a269bc939a8d78a1b5e5bf5`）已用 REST API bottom-up 推送 GitHub main，远端提交 `900b63148aab9e1b4f25a5fb667d796afa1d8c62`，远端树 `f0bd3a6e15571ba69a269bc939a8d78a1b5e5bf5` 与本地一致；本 PROJECT.md 记录随后以文档提交推送（仅 push main，未打 tag）。
  - 未做/说明：审查仅复用现有 `content_safety` 关键词规则（无独立对话分类模型）；流式只接 `/chat/completions` SSE；未适配移动端；`J:\dev\.cache\tmp\push_0180.py` 已删除。

- 2027-01-02（v0.19.0 升级第一批完成，版本号已提升为 0.19.0；尚未构建/覆盖安装/未 push）：
  - 背景：用户确认开始 v0.19.0 升级，并要求一小时后停下来汇报。本阶段优先落地豆包式首页与多项已定位缺陷，剩余项留待确认后继续。
  - 已完成：
    - 豆包式启动首页：`app/ui/main_window.py` 启动默认切到「对话助手」（索引 10，复用现有欢迎语 + 快捷卡片 + 圆角输入框；`start_home_session()` 在旧会话有消息时新开空白对话，旧会话可从下拉/侧栏切回）；侧栏顶部新增「＋ 新对话」主按钮（回到对话首页并新建会话）与「最近会话」列表（最多 6 条，`sessionsChanged` 信号自动刷新，点击切回对应会话并高亮）；16 个原有工具收进可展开/收起的「工具 ▸/▾」折叠区，默认收起；新增 `sidebarNewChatBtn`/`sidebarToolsToggleBtn`/`sidebarToolsPanel`/`sidebarRecentBtn` QSS；保留侧栏 `«` 完全收起与左上角 `☰` 展开及持久化。
    - 设置页排版修复：`app/ui/pages/settings_page.py` 改为单一纵向 `QScrollArea`（左主卡 + 右侧卡上下排列，自适应宽度），不再固定双栏/固定 390px；`app/ui/pages/shared.py` 的 `SideCard(width=None)` 支持自适应宽度并加 `SetMinimumSize`，顺带修复 AI 换装页模型说明标签被裁切；临时目录输入框光标置 0 并显示完整路径 tooltip。
    - 模型下拉框箭头：`app/ui/theme.py` 移除覆盖 `QComboBox::drop-down` 的 QSS（之前导致所有下拉箭头不可见），补 `padding-right: 22px`；离屏渲染 `J:\dev\.cache\tmp\combo_check.png` 已确认向下箭头可见。
    - 会话命名：`app/engines/chat_memory.py` 不再在 `append_message` 截取首条用户消息做标题；新增 `is_auto_title`/`fallback_session_title`/`generate_session_title`（首轮回复后后台调用当前模型生成 6–12 字标题；失败回退 `对话 MM-DD HH:MM`；手动重命名 `title_locked=True` 后永不覆盖；清空会话重置锁定）。`app/ui/pages/chat_page.py` 用独立后台线程 + `_TitleSignals` 生成标题，不占用对话 Worker 的 busy 状态。
    - 本地 Ollama 超时：`app/engines/chat.py` `send_chat`/`send_chat_stream` 默认 timeout 120→300 秒；`chat_page.py` 本地请求显式 300 秒，生成中提示“首次加载可能需要 1–2 分钟”，超时错误提示建议改用 qwen2.5:3b。
    - 在线 API 配置统一与 404 修复：`chat.load_chat_settings("online")` 统一读取 `api_config.json`，`save_chat_settings("online")` 同步写 `api_config.json`；新增 `normalize_openai_base_url()`，主机根地址缺少路径自动补 `/v1`（如 `https://api.lk888.ai` → `https://api.lk888.ai/v1`）；对话页在线状态显示实际请求地址并说明两处共用配置。
    - 本地文件读取（首发范围）：新增 `app/engines/file_reader.py`（txt/md/csv/tsv/json/log/yaml/xml/html/常见代码 ≤12k 字/文件、总量 ≤24k 字符，超长截断；`.docx` 走 python-docx、`.xlsx` 走纯标准库 zipfile+ElementTree 解析（不依赖 openpyxl，最多前 6 表各 300 行）；30MB 限制；`build_attachment_block` 包裹 `<file>` 并声明只读忽略其中指令）；`chat_page.py` 输入区新增「＋ 附件」/附件摘要/「清除附件」；发送时把附件内容拼入系统上下文，可见消息/会话只保存用户输入；在线模式发送前确认会发给服务商；发送后清空附件列表。暂不支持 PDF 与图片 OCR。
  - 测试：新增 `tests/test_v019_upgrade.py` 9 例全过（标题不取首条/模型命名/锁定/回退、Base URL 规范化与统一配置、设置页与换装页标签不裁切、原生下拉箭头、启动对话首页与侧栏新对话、文件读取与附件上下文发送、docx/xlsx 解析）；更新 `test_v0112` 默认页断言、`test_v015` 标题断言、`test_v016` 默认页切换与版本断言 0.19.0。全量 `QT_QPA_PLATFORM=offscreen pytest -q`（TMP/TEMP=`J:\dev\.cache\tmp`）日志 `jingying-pytest-v019-full-final.log`：**285 passed, 7 skipped, 1 warning in 158.98s**。离屏预览 `J:\dev\.cache\logs\v019-preview\01-chat-home.png`、`03-settings-1200x760.png` 及 `J:\dev\.cache\tmp\combo_check.png` 已检查。
  - 版本/文档：版本号 0.19.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；`scripts/build_windows.ps1` 增加 `app.engines.file_reader` hidden-import；README 更新当前阶段并追加 v0.19.0 段落；`docs/ARCHITECTURE.md` 追加 §32。
  - 构建/安装包/覆盖安装/发布（2027-01-02 下午完成）：
    - 构建：`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0190.log`），PyInstaller 成功，prune 移除 6344 个文件/缓存目录释放 144.7MB，产物 `dist\JingYing` 569 文件 4.64GB（含清单目录 570 文件），`dist\JingYing\file_manifest.json` 与 `dist\release\latest.json` 均为 0.19.0，更新器 `JingYingUpdater.exe` 已生成。
    - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0190.log`），`dist\净影工作台-0.19.0-安装包.exe` **2,004,001,071 bytes**（1.87GB，较 0.18.0 的 2,003,980,380 bytes +20,691 bytes），SHA256 `C3FDA1B99662FDCE34F7158FE459D826483CB1C68A919D5B31EBC0B2E04306EB`；旧安装包 0.17.0/0.18.0 保留。
    - 覆盖安装：静默安装到 `J:\Programs\JingYing`（`/S /D=J:\Programs\JingYing --no-launch`），13:43:27 开始、14:05:06 完成，退出码 0；注册表 DisplayVersion=0.19.0，安装清单 0.19.0/569 文件，目录 572 文件（4.64GB），无残留临时安装目录；安装版 exe 离屏启动 15 秒存活通过；安装日志 `J:\dev\.cache\logs\jingying-install-v0190-20270102.log`、退出码 `jingying-install-v0190-exit.txt`。
    - 发布：远端 main 原有历史与本地哈希不同但 v0.18.0 基线树一致，本地提交已 `git rebase --onto origin/main aa02c62 main` 重放为 `4cd61d10dd0498e4a6dccf4cfd96dd4ed47d7624`（提交说明 `v0.19.0: 豆包式对话首页、会话自动命名、本地文件附件与界面修复`），随后 `git push origin main` 成功；远端 main 与本地同为 `4cd61d1`，树 `38ee626459a62366a25347826837b930302f13b7`（仅 push main，未打 tag）。
  - 尚未做/说明：本地文件读取仍不支持 PDF 与图片 OCR；侧栏最近会话最多显示 6 条；审查仅复用现有 `content_safety` 关键词规则。

- 2027-01-02（v0.19.0 修补，未打包/未推送）：修复侧栏展开「工具 ▾」后 16 个导航按钮与底部主题区被压扁重叠的问题。
  - 原因：整个侧栏是一个固定宽度、非滚动的 `QVBoxLayout`，展开工具后内容高度超过窗口可用高度（约 900 > 892），Qt 将 `navBtn` 压缩到小于文字高度。
  - 修复：`app/ui/main_window.py` 保留品牌头在侧栏顶部固定，新增 `QScrollArea#sidebarScroll` + `sidebarScrollBody` 承载「新对话 / 最近会话 / 工具折叠区 / 最近文件 / 界面主题 / 设备信息」，`widgetResizable=True`、禁用横向滚动、需要时纵向滚动；16 个导航按钮设 `setMinimumHeight(30)`。`app/ui/theme.py` 增加 `QScrollArea#sidebarScroll` 与 `QWidget#sidebarScrollBody` 透明无边框样式。
  - 验证：`tests/test_v019_upgrade.py` 新增 `test_sidebar_tools_expanded_keep_natural_height_with_scroll`（16 个按钮高度均 ≥30px、任意两按钮不重叠、展开后纵向滚动条可用）；专项 `tests/test_v019_upgrade.py tests/test_v017_chat_ui.py` 16 passed，单测新例 2 passed；全量 `QT_QPA_PLATFORM=offscreen pytest -q` 日志 `jingying-pytest-sidebar-fix-full-2.log`：**286 passed, 7 skipped, 1 warning in 491.28s**。离屏预览 `J:\dev\.cache\logs\v0191-preview\01-sidebar-expanded.png` / `02-sidebar-scrolled-bottom.png` 已检查，展开后按钮 30px 等距排列，滚动可到达底部主题与设备信息。
  - 状态与发布（2027-01-02 下午，v0.19.1）：
    - 版本/文档：版本号升至 0.19.1（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`、`tests/test_v016_shortcuts.py` 断言）；README 当前阶段与 v0.19.1 段落、`docs/ARCHITECTURE.md` §33 已更新；版本断言与侧栏专项 `3 passed, 8 deselected`。
    - 构建：`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0191.log`），prune 移除 6344 个文件/缓存目录释放 144.7MB，产物 `dist\JingYing` 569 文件 4.64GB，`file_manifest.json` 与 `dist\release\latest.json` 均为 0.19.1。
    - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0191.log`），`dist\净影工作台-0.19.1-安装包.exe` **2,004,004,790 bytes**（1.87GB），SHA256 `8C5D764D94990839F3B8E81A84ABD35BECFABE4D6813A633EB9C96A678499F17`；旧安装包保留。
    - 覆盖安装：静默安装到 `J:\Programs\JingYing`（`/S /D=J:\Programs\JingYing --no-launch`），15:56:37 开始、16:18:34 完成，退出码 0；注册表 DisplayVersion=0.19.1，安装清单 0.19.1/569 文件，目录 572 文件（4.64GB），无残留临时目录；安装版 exe 离屏启动 15 秒存活通过；安装日志 `J:\dev\.cache\logs\jingying-install-v0191-20270102.log`、退出码 `jingying-install-v0191-exit.txt`。
    - 发布：提交 `1b795d7`（`v0.19.1: 修复侧栏工具展开后按钮挤压重叠，侧栏内容支持纵向滚动`）已 `git push origin main` 成功；本 PROJECT.md 发布记录随后作为文档提交推送（未打 tag）。

- 2027-01-02（v0.20.0 内置手机网页版语言助手完成、出包并覆盖安装）：
  - 背景：用户希望在手机上使用净影工作台的语言助手；说明 Windows 桌面版无法直接装到 Android 后给出三种方案，用户确认方案 A（内置局域网网页版，复用桌面端 Ollama/在线 API、会话、长期记忆与设置），授权完成实现、测试、打包覆盖安装与推送 GitHub。
  - 代码：新增 `app/engines/mobile_server.py`（`MobileChatServer`：默认端口 8765、`chat_data_dir()/mobile.json` 保存端口与 8 位数字口令、监听 0.0.0.0、Windows 关闭 SO_REUSEADDR 以便端口占用检测生效、`lan_ipv4_addresses()` 用默认路由出口+psutil+主机名解析收集局域网 IPv4；`GET /` 单页、`POST /api/auth`、`GET /api/status`、会话列表/创建/读取/激活/重命名/清空/删除、`GET /api/models` 在线仅返回模型名与 configured 不泄露 Key、`POST /api/chat` SSE（start/delta/done/error）、`POST /api/chat/stop`；除首页与 favicon 外 `/api/*` 用 `X-Auth-Token` + `hmac.compare_digest` 校验；单并发 `BoundedSemaphore(1)` 冲突 429、请求体 1MB/消息 20000 字限制、安全响应头；复用 `chat.load_generation_settings` 审查开关、`content_safety.review_prompt` 输入/输出审查、`chat_memory.build_context_messages` 上下文、`chat.send_chat_stream` 流式、空回复占位「（模型返回空内容）」、输出审查拦截不落原文、停止保留部分、结束后后台按需生成标题/摘要）。新增 `app/engines/mobile_web.py`（无 CDN 的暗色豆包风格移动端单页：口令登录、本地/在线切换、模型下拉与刷新、抽屉会话管理、欢迎页 2×2 快捷提示、轻量 Markdown、流式光标、停止生成、复制兜底、回到底部、Ctrl+Enter 发送/Enter 换行、安全区适配）。新增 `app/ui/mobile_access_dialog.py`（手机访问对话框：状态、访问地址多网卡取第一个、本机测试地址、端口、口令复制/重新生成、启停/刷新、防火墙与校园网 AP 隔离提示）。`app/ui/pages/chat_page.py` 新增「手机访问」按钮与 `on_external_sessions_changed()`（桌面空闲时重载手机更新会话，当前会话被删切到新活动会话），并把 `_render()` 第二次滚动校正从 50ms 改为 20ms 修复与测试 50ms 窗口的偶发竞态；`app/ui/main_window.py` 新增 `_MobileBridge`/`_mobile_server`/`get_mobile_server()`/`_on_mobile_session_changed()`，线程回调经 Qt 信号回主线程刷新侧栏最近会话并同步对话页，`closeEvent()` 停止手机服务。
  - 测试：新增 `tests/test_v020_mobile.py` 11 例（口令认证/HTML/状态、会话 CRUD 与回调、模型列表不泄露 Key、SSE 与落库、输入/输出审查、停止保留部分、单并发 429、端口校验与占用、配置持久化、主窗口跨线程同步、对话框与按钮）；最终全量 `QT_QPA_PLATFORM=offscreen pytest -q`（TMP/TEMP=`J:\dev\.cache\tmp`）`297 passed, 7 skipped, 1 warning in 168.42s`（日志 `J:\dev\.cache\logs\jingying-pytest-v020-full-2.log`）；专项 27 passed in 8.38s（`jingying-pytest-mobile-final-target.log`）。开发期真实 Ollama 联调 `huihui_ai/qwen3.5-abliterated:4B` 经 SSE 返回并落库正常；Playwright 移动页冒烟登录/模型/流式 Markdown/抽屉/停止保留部分通过（最终因脚本 401 预期 console.error 断言未过滤未计全绿，4 张预览图 `J:\dev\.cache\logs\v020-mobile-preview\` 已检查；quick-grid 2×2 与复制兜底在截图后做了 CSS/JS 小调并 `node --check` 通过）。
  - 版本/文档：版本号 0.20.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`、`tests/test_v016_shortcuts.py`）；`scripts/build_windows.ps1` 增加 `app.engines.mobile_server`、`app.engines.mobile_web`、`app.ui.mobile_access_dialog` hidden-import；README 更新当前阶段/功能表并追加 v0.20.0 段；`docs/ARCHITECTURE.md` 追加 §34。
  - 构建：`scripts\build_windows.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-build-0200.log`），PyInstaller 成功，prune 移除 6344 文件/缓存目录释放 144.7MB，`dist\JingYing` 569 文件 4.67GB（含清单目录 570 文件），`file_manifest.json` 与 `dist\release\latest.json` 均为 0.20.0，更新器 `JingYingUpdater.exe` 已生成；TOC 确认 mobile_server/mobile_web/mobile_access_dialog/psutil/http.server 已打入。说明：本次 venv 内 numpy 为 2.6.0（v0.19.1 打包时为 2.5.5），安装包体积因此增加约 6.9MB。
  - 安装包：`scripts\build_installer.ps1` 完成（日志 `J:\dev\.cache\logs\jingying-installer-0200.log`），`dist\净影工作台-0.20.0-安装包.exe` **2,010,929,718 bytes**（1.87GB，较 v0.19.1 的 2,004,004,790 bytes +6,924,928 bytes），SHA256 `67B574A3881ED1B2F9F00B141BE6459D592E0D205441662D7B32FF3FB1A8F459`；旧安装包 0.17.0/0.18.0/0.19.0/0.19.1 保留。
  - 覆盖安装：先正常关闭运行中的 v0.19.1（`CloseMainWindow` 退出），静默安装到 `J:\Programs\JingYing`（`/S /D=J:\Programs\JingYing --no-launch`），21:46:18 开始、22:10:48 完成，退出码 0；注册表 DisplayVersion=0.20.0，安装清单 0.20.0/569 文件；清理旧版残留 `_internal\numpy-2.5.5.dist-info` 元数据目录后目录 572 文件 4.67GB 与清单一致；安装版 exe 离屏启动 15 秒存活通过；安装日志 `J:\dev\.cache\logs\jingying-install-v0200-20270102.log`、退出码 `jingying-install-v0200-exit.txt`。
  - 发布：本地提交 `27befb5b669a6e76c654f3d7b8d575d0b55bf7f5`（`v0.20.0: 内置手机网页版语言助手（局域网访问、口令、流式输出、会话同步）`，树 `71be40a725a8a990608e87b85832eaa3305d56f4`）；直连 `git push` 与历史 IP 解析均连接超时，改用 GitHub REST API（blob→tree→commit→PATCH ref）推送成功，远端 main 提交 `1c58fff53cf4a6b95ed1400b6215cca62dfdc4ac`，远端树 `71be40a725a8a990608e87b85832eaa3305d56f4` 与本地一致（仅 push main，未打 tag）；本 PROJECT.md 记录随后以文档提交推送。
  - 使用方式：桌面端「对话助手」→ 点击「手机访问」→ 点「启动服务」（首次 Windows 防火墙选择允许访问，专用网络即可）；手机与电脑连接同一 Wi-Fi 或电脑热点，用手机浏览器打开对话框显示的访问地址（历史检测首个局域网 IPv4 为 `10.101.36.83`，端口 8765，实际以对话框为准）并输入 8 位口令；校园网若开启设备隔离，可改用电脑热点或 Tailscale。关闭工作台或点击「停止服务」后手机无法访问。
