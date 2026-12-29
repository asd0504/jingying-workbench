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
