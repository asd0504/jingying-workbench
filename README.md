# 净影 · 桌面工作台

本地优先的 Windows 桌面软件（Python 3.12 + PySide6 + PyTorch CUDA + FFmpeg），用于处理自己拥有版权或已获授权的图片 / 视频 / 文稿素材。

> 当前阶段：**v0.8.2 · 十二模块在线+离线工作台**（去水印 / 快速高清 / 格式转换 / 分离音视频 / AI 换装 / 文稿净化 / 批量处理 / 小组联动 / 设置与模型 / API 与 MCP / **视频生成** / **文生图**），含六套主题、最近文件、全局拖放分派、单实例唤起、显存档位自适应（低/中/高，覆盖 RTX 5060 桌面端 / 5060 Laptop / 3050 Laptop）、统一模型选择与按需下载（不随安装包分发、不自动下载、下载前安全审查与许可证确认）、模型安全审查（来源白名单 / SHA256 / safetensors 头与 pickle 静态扫描）、模型本体内容审查（SD1.5 safety_checker + 提示词规则）、双模式视频生成与文生图、通用应用内更新（HTTPS/本地清单 + 文件级增量 + 回滚）。架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，工作记忆见 [PROJECT.md](PROJECT.md)，在线+离线方案见 [docs/ONLINE_OFFLINE_PLAN.md](docs/ONLINE_OFFLINE_PLAN.md)，MCP 接入见 [docs/MCP_PLUGIN.md](docs/MCP_PLUGIN.md)，打包与更新见 [docs/PACKAGING.md](docs/PACKAGING.md)。

## 已实现功能（左侧导航）

| 模块 | 能做什么 | 核心引擎 |
| --- | --- | --- |
| **去水印** | 图片矩形/画笔/橡皮擦 + 视频固定选区；LaMa 局部补全，光流时序平滑；保留原音轨；进度/取消 | `app/engines/lama.py`、`video_pipeline.py` |
| **快速高清** | 图片/视频按短边（1080/1440/2160）或 1.1–4.0× 倍率 **Lanczos 重采样**放大，可选轻度锐化；不包含 AI 超分 | `app/engines/quick_hd.py` |
| **格式转换** | 图片 PNG/JPG/WebP/AVIF/TIFF/BMP；音频 MP3/M4A/WAV/FLAC/OGG/Opus/WMA；视频 **MP4/MOV/MKV/M4V/WebM/AVI/FLV/WMV/MPG/TS/GIF** 与提取音频；**文稿 DOCX/TXT/MD/HTML/RTF 互转**（旧版 `.doc` 除外）；音视频可快速无损换容器，不兼容自动重编码 | `app/engines/convert.py`、`doc_convert.py` |
| **分离音视频** | 导出无声 MP4（优先 `-c:v copy`），导出音频（保持原编码或转 MP3/M4A/WAV/FLAC/Opus），多音轨选择；不覆盖已有文件 | `app/engines/av_split.py` |
| **AI 换装** | **仅限 AI 生成图**（须勾选确认；自动检测 SD/ComfyUI/Midjourney/即梦等元数据线索）；画笔/矩形蒙版 + 服装描述，本地换装重绘衣物，蒙版外保持原图；默认 SD1.5 Inpainting，可在设置页切换 RealisticVision 写实包或 SDXL 高质包（实验性，≥8GB），可选 LCM-LoRA 加速；按显卡档位自动选择 512/640/768px 与步数，OOM 自动降分辨率 | `app/engines/outfit.py`、`app/runtime/gpu_profile.py` |
| **文稿净化** | 一个模块合并输出：①格式修正（中文标点/空格/不可见字符/标准 DOCX 排版）②去 AI 格式与水印（Markdown 标记、Emoji、AI 声明/标签、页眉页脚水印/图片）；支持 `.docx/.txt/.md` 输入，输出 `.docx/.txt` | `app/engines/doc_clean.py` |
| **批量处理** | 多文件 / 递归文件夹队列；工作流：快速高清、格式转换、文稿净化、分离音视频，以及固定串联预设「图片高清 1080p → WebP」「文稿净化 → HTML」；支持暂停（当前文件完成后）/取消/失败项重试、逐条状态与错误原因、统一输出目录与一键打开；`.jingying.json` 工程保存文件清单/工作流/参数/输出目录 | `app/engines/batch.py`、`batch_page.py` |
| **小组联动** | 发起局域网小组：显示局域网地址 + 6 位房间码；同一 Wi‑Fi 的手机/电脑用浏览器加入、选分工、拖拽上传素材（支持批量处理全部格式，默认单文件上限 2 GB）；发起端查看成员并调整其分工，把上传文件分配给成员并指定功能（去水印/快速高清/格式转换/文稿净化/文稿→HTML/分离音视频/高清→WebP/AI 换装/质检整理）；自动任务一键处理并把结果回传给成员下载，人工任务可在对应功能页打开或手动标记完成；会话持久化到 `outputs/group_session/` | `app/engines/group.py`、`group_page.py` |
| **设置与模型** | 查看运行环境（版本/GPU 档位/FFmpeg/模型目录）；显卡档位自动/手动覆盖（低 ≤4.5GB / 中 5–7.5GB / 高 ≥8GB）；AI 换装模型切换；5 个模型包按需下载/SHA256 校验（LaMa、SD1.5、LCM-LoRA、RealisticVision、SDXL，**全部不自动下载**）；模型目录可迁移到用户目录/其他磁盘；临时目录设置；诊断信息导出；**应用内更新**（配置 HTTPS 或本地 `latest.json`，增量下载、退出后替换、失败回滚，可选每 24h 自动检查） | `app/engines/model_manager.py`、`app/runtime/gpu_profile.py`、`app/runtime/updater.py`、`settings_page.py` |
| **API 与 MCP** | 配置 OpenAI 兼容 Base URL / 模型 / API Key（Key 存 Windows 凭据管理器），测试连接与对话；配置**视频生成服务**（默认火山方舟 Seedance，可灵/即梦/自定义预留）与**文生图服务**（默认火山方舟 Seedream，OpenAI 兼容；可灵/即梦预留）各自的 Provider / Base URL / 模型 ID / Key；把工作台离线能力作为 **MCP 插件**（`python -m app.mcp_server`，8 个工具）提供给外部 AI 客户端 | `app/engines/api_settings.py`、`app/mcp_server.py` |
| **视频生成（v0.8.0）** | 豆包 Seedance 风格排版：左侧提示词/负向提示词/参数，右侧预览与任务历史；**离线本地** Wan 2.1 T2V-1.3B（480p · 5 秒 · 16fps · 无声，6GB 显存逐层 offload）；**在线云端**火山方舟 Seedance 任务式 API（创建→轮询→下载到本地）；首次在线生成费用确认；进度阶段/取消/重试/播放/打开位置；模型按需下载；生成后释放显存 | `app/engines/video_gen.py`、`video_page.py` |
| **文生图（v0.8.0）** | 双模式：**离线本地** SD1.5 基础模型（标准 4 通道 UNet，FP16 约 2.1 GB）+ 可选 LCM-LoRA 4–8 步加速；**在线云端**火山方舟 Seedream / OpenAI 兼容 `/images/generations`；比例/张数 1–4/步数/CFG/种子；结果画廊预览与历史；首次在线生成费用确认；输出 `outputs/text2img/` | `app/engines/text2img.py`、`text2img_page.py` |
| **统一模型选择与下载（v0.8.0）** | 点击去水印 / 视频生成 / 文生图 / LCM 加速包且模型未就绪时弹出统一窗口：名称、用途、体积、许可、显存档位、磁盘剩余与预计下载量，空间不足禁止下载；用户点「下载并使用」才下载并校验（`.part` 续传、可取消）；已有可用模型直接选用；每模块记住选择，设置页统一管理 7 个模型包 | `app/ui/model_dialog.py`、`app/engines/model_manager.py` |

**界面与效率（v0.5.0）**：六套主题（极简白/奶油杏/雾霭蓝/森屿绿/暮霞紫/静夜黑）并补齐表格/菜单样式；左侧「最近文件」菜单（最多 8 条，QSettings 记忆）；单个图片/视频/音频/文稿/GIF 拖入自动分派到对应页面，多个文件或文件夹拖入直接进入批量队列；各任务页完成后可「打开输出位置」；重复双击快捷方式只保留一个实例并唤起已有窗口。GIF 动图统一按视频处理（格式转换/快速高清/批量不再当静态图）。

**小组联动（v0.6.0）**：联动服务使用 Python 标准库 HTTP 服务，不依赖外网或云服务；默认目录 `outputs/group_session/`（`session.json`、`uploads/`、`outputs/`），可在页面更换保存目录；成员页面无需安装软件，手机浏览器也可上传并查看分工任务/下载结果。首次启动如弹出 Windows 防火墙提示，请允许 Python 访问专用网络，其他设备才能访问。

**界面主题（左下角切换，自动记忆）**：极简白（清爽蓝白，默认）、奶油杏（暖纸感 + 焦糖棕）、雾霭蓝（低饱和雾灰蓝）、森屿绿（鼠尾草 + 松石绿）、暮霞紫（丁香紫柔雾感）、静夜黑（深空蓝黑暗色模式）。

非破坏式编辑：原文件只读，导出默认另存；同名文件自动追加 `_1`、`_2`，不会覆盖。

## 启动

```powershell
# 方式一：双击项目根目录的 启动净影.bat
# 方式二：命令行
cd J:\dev\watermark-mosaic-studio
.venv\Scripts\python.exe -m app.main
```

模型文件（**不随安装包分发、启动不自动下载**；由你在弹窗或设置页按需下载并校验）：

- `models/lama.pt`：去水印 LaMa（≈196.6 MiB）
- `models/sd15-inpaint/`：离线 AI 换装 SD1.5 Inpainting（13 个文件，≈2.0 GiB）
- `models/sd15-base/`：离线文生图 SD1.5 基础模型（13 个文件，≈2.0 GiB）
- `models/lcm-lora-sdv1-5/`：LCM-LoRA 加速包（可选，≈128 MiB）
- `models/wan21-t2v-1.3b/`：离线 Wan 2.1 T2V-1.3B Diffusers fp32 分片（19 个文件，≈26.9 GiB，含 T5 编码器）

```powershell
.venv\Scripts\python.exe scripts\download_models.py --list
.venv\Scripts\python.exe scripts\download_models.py --name lama
.venv\Scripts\python.exe scripts\download_models.py --name sd15-inpaint
.venv\Scripts\python.exe scripts\download_models.py --name lcm-lora-sdv1-5            # 可选：4–8 步加速
.venv\Scripts\python.exe scripts\download_models.py --name realisticvision-inpaint    # 可选：写实向换装
.venv\Scripts\python.exe scripts\download_models.py --name sdxl-inpaint              # 可选：≥8GB 显存实验性
.venv\Scripts\python.exe scripts\download_models.py --name sd15-base                 # 离线文生图
.venv\Scripts\python.exe scripts\download_models.py --name wan21-t2v-1.3b            # 离线文生视频（约 26.9 GiB）
# 仅校验
.venv\Scripts\python.exe scripts\download_models.py --name sd15-inpaint --check
```

显卡档位覆盖（默认按实际显存自动分档，也可在设置页选择）：`JINGYING_GPU_PROFILE=auto|low|mid|high`。冻结版模型默认存于 `%LOCALAPPDATA%\JingYing\models`（可在设置页修改，建议放到空间充足的磁盘）。

## 命令行示例

```powershell
# 去水印
.venv\Scripts\python.exe -m app.cli image input.jpg output.png --rect 700,430,240,80
.venv\Scripts\python.exe -m app.cli video input.mp4 output.mp4 --rect 326,196,140,56 --crf 18
.venv\Scripts\python.exe -m app.cli info input.mp4

# 格式转换（目标格式由输出扩展名决定；视频新增 flv/wmv/mpg/ts/m4v，文稿支持 docx/txt/md/html/rtf）
.venv\Scripts\python.exe -m app.cli convert input.jpg output.webp
.venv\Scripts\python.exe -m app.cli convert input.mp4 output.mkv --no-fast   # 强制重编码
.venv\Scripts\python.exe -m app.cli convert input.mp4 output.flv
.venv\Scripts\python.exe -m app.cli convert draft.md report.html
.venv\Scripts\python.exe -m app.cli convert draft.docx report.rtf

# 在线 API 与 MCP
.venv\Scripts\python.exe -m app.cli api save --base-url https://example.com/v1 --model demo --key sk-xxx
.venv\Scripts\python.exe -m app.cli api test
.venv\Scripts\python.exe -m app.cli api chat "用一句话介绍净影"
.venv\Scripts\python.exe -m app.cli api mcp-config

# 快速高清：短边 1080（720×1280 → 1080×1920）或自定义倍率
.venv\Scripts\python.exe -m app.cli hd input.mp4 output.mp4 --short-side 1080
.venv\Scripts\python.exe -m app.cli hd input.png output.png --scale 2.0

# 分离音视频
.venv\Scripts\python.exe -m app.cli split input.mp4 --audio-format copy --out-dir outputs

# 文稿净化：格式修正 + 去 AI 格式和水印（合并）
.venv\Scripts\python.exe -m app.cli doc draft.docx clean.docx
.venv\Scripts\python.exe -m app.cli doc draft.md clean.txt
```

## 测试

```powershell
$env:TMP='J:\dev\.cache\tmp'; $env:TEMP='J:\dev\.cache\tmp'
$env:QT_QPA_PLATFORM='offscreen'
.venv\Scripts\python.exe -m pytest -q
```

当前测试覆盖（全量 72 例：**64 passed, 8 skipped**；跳过项为未下载 LaMa 真实权重时依赖真实权重的 8 个用例）：
- 旧基线 8 例：图片/视频去水印引擎与 GUI 全流程；
- 工作台引擎 10 例：格式转换、快速高清、分离音视频、文稿净化（TXT/DOCX/水印剥离/排版）、AI 换装门禁与真实 SD1.5 生成（模型缺失自动跳过）；
- 工作台 GUI 6 例：十页导航、格式转换（图片与文稿）、快速高清自定义倍率、分离音视频、文稿净化预览/导出、AI 换装门禁、六主题切换与 API 页面；
- v0.4.0 8 例：视频新格式转换、文稿全格式互转、六套主题样式、主题应用、API 配置/模拟 HTTP、MCP 协议与工具、MCP stdio 子进程自检；
- v0.5.0 13 例：GIF 动图转 MP4、批量高清与预设串联（含短边已达标跳过放大）、混合工作流与单文件失败隔离、暂停/取消/重试、目录递归收集、模型状态/下载进度/取消（模拟下载）、最近文件、设置页诊断与临时目录、批量页端到端/工程保存恢复/失败重试、全局拖放分派/最近菜单/主题表格样式；
- v0.6.0 新增 5 例：小组会话存储/加入/分工/权限/持久化、局域网 HTTP 加入/上传/路径穿越防护/格式与空文件校验/原文件与结果下载/人工与自动任务流、上传大小上限 413、自动任务失败隔离与重试、小组联动页 GUI 端到端（启动服务→浏览器加入上传→调整分工→分配→自动处理→送入批量）。
- v0.7.0 新增 10 例：三档显卡识别（含 5060 桌面/5060 Laptop/3050 Laptop 4/6GB）与 `JINGYING_GPU_PROFILE` 覆盖、模型注册表与可选包按需下载（模拟）、换装模型选择与模型目录解析、LCM 与档位默认参数、更新检查/增量计划/下载/应用、应用失败回滚、清单路径安全与最低兼容版本校验、清单生成脚本输出、设置页 v0.7 区块（模型状态、档位提示、更新按钮）。
- v0.8.0 新增 12 例：新模型注册表与体积（sd15-base / wan21-t2v-1.3b）、磁盘空间不足拦截与模型选择记忆、统一模型选择弹窗三种状态（可下载/空间不足/已就绪）、在线服务配置往返与预留 Provider 规则、在线视频生成任务提交/轮询/下载/失败/取消、在线文生图 b64 与 URL 响应及适配器 payload、离线文生图与离线文生视频（注入假管线验证进度/取消/编码/输出）、视频页与文生图页模式切换与任务结果、API 页服务配置卡片与预留 Provider 保存。

## 当前限制与后续路线

- **去水印是 AI 补全，不是还原**：大面积遮挡、复杂纹理/人脸/文字可能留下痕迹。
- 视频去水印目前支持**固定位置 ROI**；移动水印关键帧跟踪、ProPainter 精细引擎尚未实现。
- **快速高清**是 Lanczos 插值放大（不会生成新细节），不等价于 AI 超分；Real-ESRGAN 等超分模式暂未实现。
- **AI 换装**仅限 AI 生成图；若图片没有 AI 元数据，需用户自行勾选确认。SD1.5 对复杂姿势/多人物效果有限；在线换装 Provider 仅完成方案，尚未接入。
- **文稿净化**仅支持 `.docx/.txt/.md`，不处理旧版 `.doc`；DOCX 输出为重建文档（A4/宋体小四/1.5 倍行距/首行缩进 2 字符），不带原图片、页眉页脚与水印。
- **文稿**：`.docx/.txt/.md/.html/.htm/.rtf` 互转（输出 DOCX/TXT/MD/HTML/RTF）；形状/图片/批注/旧版 `.doc` 不保留；RTF→其他格式只提取纯文本（标题会降级为正文）；不处理旧版 `.doc`。
- 在线 API：已实现 OpenAI 兼容对话接口与 **在线视频（火山方舟 Seedance）/在线文生图（Seedream、OpenAI 兼容）**；可灵 / 即梦 / 自定义视频 Provider 为配置预留位，尚未接通生成接口；在线换装、云端超分仍未接入。
- **视频生成 / 文生图（v0.8.0）**：离线首版仅 Wan 2.1 T2V-1.3B **文生视频**（图生视频、更高分辨率与更长时长放后续版本）；Wan 官方 Diffusers 分片约 26.9 GiB，6GB 显存靠逐层 offload，实际生成很慢且首次加载久；离线 SD1.5 文生图提示词建议英文，512px 画质有限，LCM-LoRA 需另下载约 128 MiB；在线生成需要自备 Provider API Key 并按服务商规则计费；真实云端生成与真实大模型下载尚未在本机实测（仅模拟测试通过）。

## v0.8.1 模型安全审查与内容审查

- **模型安全审查（`app/engines/model_security.py`）**：仅允许受信任注册表白名单模型；下载源仅限 `hf-mirror.com` / `huggingface.co` / `modelscope.cn` 的 HTTPS；权重文件必须有有效 SHA256；清单路径禁止绝对路径与 `..`；下载前必须确认许可证（弹窗复选框与设置页确认框，QSettings 记录）；下载与使用前检查模型目录中不得出现 `.exe/.dll/.bat/.ps1/.py` 等可执行/脚本文件；深度审查执行全文件 SHA256、safetensors 头/数据区间校验、pickle/TorchScript 危险操作码静态扫描（只读扫描，不加载不执行权重）。设置页新增「安全审查全部模型（深度）」及每个模型的「安全审查」按钮。
- **模型本体内容审查（`app/engines/content_safety.py`）**：所有本地/在线文生图、文生视频、AI 换装入口在发送请求前执行提示词规则审查（v0.8.2 起已清除「色情露骨」类规则拦截，保留未成年人性内容、血腥暴力、违法/自伤三类）；离线文生图管线加载 SD1.5 自带 `safety_checker`（约 580 MB，随 `sd15-base` 包下载，文件位于 `safety_checker/` 与 `feature_extractor/`），对每张生成图做模型本体 NSFW 复核，命中即拦截且不保存；在线文生图、离线视频帧、AI 换装结果在 SD1.5 safety_checker 就绪时也做模型复核，未就绪时仅做提示词规则并在返回结果 `content_review` 字段标明审查模式。
- `sd15-base` 包更新为 15 个文件（约 2.7 GB）；旧版已下载的 13 文件 sd15-base 会被视为文件不完整，需要点击下载补齐 `safety_checker` 两个文件。
- 新增 `tests/test_v081.py`（12 例）：元数据审查、来源白名单、路径/可执行文件拦截、pickle 危险操作码、safetensors 头校验、下载前拦截、提示词审查、模型图像复核与抽样、离线文生图拦截/放行、许可证记录。全量测试 **76 passed, 8 skipped**。真实 safety_checker 权重未在本机下载，实际推理尚未实测（仅 fake checker 与 mock 测试）。
- MCP 插件：本地 stdio 服务器，默认需要本机 Python 环境（`.venv`），不随 GUI 打包成单文件 exe。
- **小组联动**：仅面向同一可信局域网（HTTP，无 TLS/账号体系，靠 6 位房间码限制加入）；默认保存目录在项目 `outputs/group_session/`；自动任务复用批量引擎的 6 个工作流，去水印与 AI 换装不在浏览器内运行，需在发起端功能页人工处理；成员手动更新状态仅限分配给本人的非自动任务。
- 去马赛克（Real-ESRGAN / CodeFormer）、隐私打码、OCR 自动选区、移动水印关键帧跟踪、HD/转换前后对比、文稿差异高亮、长视频断点续跑尚未实现；**v0.7.0 已提供轻量安装包（不含模型，1.89 GB）与通用应用内更新（HTTPS/本地清单 + 增量 + 回滚）**，已通过静默安装与启动验证；打包与更新说明见 `docs/PACKAGING.md`。
- 本机 GPU 为 RTX 4050 Laptop 6GB（中档）；RTX 5060 桌面端（8GB，高档，可选 SDXL）、5060 Laptop、3050 Laptop（低/中档）按实际显存自动分档并支持手动覆盖。依赖、缓存、模型和临时文件放在 `J:` 盘（C 盘空间紧张）；安装版模型默认在 `%LOCALAPPDATA%\JingYing\models`，建议在设置页改到 `J:` 盘。
- 模型包**不默认下载**，也不随安装包分发；安装包只包含程序本体、FFmpeg/ffprobe 与更新器。
- v0.7.0 未实测项：真实 HTTPS 托管更新的端到端升级、真实数 GB 模型包下载；GUI 手动安装/卸载界面点击（静默安装与启动已验证）。

## 目录

```
docs/ARCHITECTURE.md         底层框架、运行原理、工作模式、依赖清单
docs/WORKBENCH_PLAN.md       六模块工作台扩展方案
docs/ONLINE_OFFLINE_PLAN.md  在线+离线双模式方案（API 配置/对话已实现，在线图像编辑待接）
docs/MCP_PLUGIN.md           MCP 插件使用说明与工具参数
docs/PACKAGING.md            Windows 打包、安装器与应用内更新（v0.7.0）
mcp.json.example             外部客户端 MCP 配置模板
models/README.md             模型清单、校验值与下载说明
scripts/download_models.py   模型下载/校验脚本
requirements-core.txt        核心 Python 依赖
requirements-ai.txt          CUDA 版 torch 与 diffusers 依赖
app/main.py                  GUI 入口
app/ui/                      PySide6 界面（主窗口、画布、主题、功能页）
app/cli.py                   命令行入口
app/mcp_server.py            MCP Server（stdio JSON-RPC 2.0）
app/engines/                 去水印、快速高清、转换、文稿转换/净化、小组联动、API 设置等引擎
tests/                       自动化测试（含 test_v060.py 小组联动）
```