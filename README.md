# 净影 · 桌面工作台

本地优先的 Windows 桌面软件（Python 3.12 + PySide6 + PyTorch CUDA + FFmpeg），用于处理自己拥有版权或已获授权的图片 / 视频 / 文稿素材。

> 当前阶段：**v0.4.0 · 七模块工作台 + 六套主题 + API/MCP**（去水印 / 快速高清 / 格式转换 / 分离音视频 / AI 换装 / 文稿净化 / API 与 MCP）。架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，工作记忆见 [PROJECT.md](PROJECT.md)，在线+离线方案见 [docs/ONLINE_OFFLINE_PLAN.md](docs/ONLINE_OFFLINE_PLAN.md)，MCP 接入见 [docs/MCP_PLUGIN.md](docs/MCP_PLUGIN.md)。

## 已实现功能（左侧导航）

| 模块 | 能做什么 | 核心引擎 |
| --- | --- | --- |
| **去水印** | 图片矩形/画笔/橡皮擦 + 视频固定选区；LaMa 局部补全，光流时序平滑；保留原音轨；进度/取消 | `app/engines/lama.py`、`video_pipeline.py` |
| **快速高清** | 图片/视频按短边（1080/1440/2160）或 1.1–4.0× 倍率 **Lanczos 重采样**放大，可选轻度锐化；不包含 AI 超分 | `app/engines/quick_hd.py` |
| **格式转换** | 图片 PNG/JPG/WebP/AVIF/TIFF/BMP；音频 MP3/M4A/WAV/FLAC/OGG/Opus/WMA；视频 **MP4/MOV/MKV/M4V/WebM/AVI/FLV/WMV/MPG/TS/GIF** 与提取音频；**文稿 DOCX/TXT/MD/HTML/RTF 互转**（旧版 `.doc` 除外）；音视频可快速无损换容器，不兼容自动重编码 | `app/engines/convert.py`、`doc_convert.py` |
| **分离音视频** | 导出无声 MP4（优先 `-c:v copy`），导出音频（保持原编码或转 MP3/M4A/WAV/FLAC/Opus），多音轨选择；不覆盖已有文件 | `app/engines/av_split.py` |
| **AI 换装** | **仅限 AI 生成图**（须勾选确认；自动检测 SD/ComfyUI/Midjourney/即梦等元数据线索）；画笔/矩形蒙版 + 服装描述，本地 SD1.5 Inpainting 重绘衣物，蒙版外保持原图 | `app/engines/outfit.py` |
| **文稿净化** | 一个模块合并输出：①格式修正（中文标点/空格/不可见字符/标准 DOCX 排版）②去 AI 格式与水印（Markdown 标记、Emoji、AI 声明/标签、页眉页脚水印/图片）；支持 `.docx/.txt/.md` 输入，输出 `.docx/.txt` | `app/engines/doc_clean.py` |
| **API 与 MCP** | 配置 OpenAI 兼容 Base URL / 模型 / API Key（Key 存 Windows 凭据管理器），测试连接与对话；把工作台能力作为 **MCP 插件**（`python -m app.mcp_server`，8 个工具）提供给外部 AI 客户端 | `app/engines/api_settings.py`、`app/mcp_server.py` |

**界面主题（左下角切换，自动记忆）**：极简白（清爽蓝白，默认）、奶油杏（暖纸感 + 焦糖棕）、雾霭蓝（低饱和雾灰蓝）、森屿绿（鼠尾草 + 松石绿）、暮霞紫（丁香紫柔雾感）、静夜黑（深空蓝黑暗色模式）。

非破坏式编辑：原文件只读，导出默认另存；同名文件自动追加 `_1`、`_2`，不会覆盖。

## 启动

```powershell
# 方式一：双击项目根目录的 启动净影.bat
# 方式二：命令行
cd J:\dev\watermark-mosaic-studio
.venv\Scripts\python.exe -m app.main
```

模型文件（已下载并校验）：

- `models/lama.pt`：去水印 LaMa（≈196.6 MiB）
- `models/sd15-inpaint/`：离线 AI 换装 SD1.5 Inpainting（13 个文件，≈2035 MiB）

缺失时重新下载：

```powershell
.venv\Scripts\python.exe scripts\download_models.py --name lama
.venv\Scripts\python.exe scripts\download_models.py --name sd15-inpaint
# 仅校验
.venv\Scripts\python.exe scripts\download_models.py --name sd15-inpaint --check
```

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

当前测试覆盖（全量 32 例）：
- 旧基线 8 例：图片/视频去水印引擎与 GUI 全流程；
- 工作台引擎 10 例：格式转换、快速高清、分离音视频、文稿净化（TXT/DOCX/水印剥离/排版）、AI 换装门禁与真实 SD1.5 生成（模型缺失自动跳过）；
- 工作台 GUI 6 例：七页导航、格式转换（图片与文稿）、快速高清自定义倍率、分离音视频、文稿净化预览/导出、AI 换装门禁、六主题切换与 API 页面；
- v0.4.0 新增 8 例：视频新格式转换、文稿全格式互转、六套主题样式、主题应用、API 配置/模拟 HTTP、MCP 协议与工具、MCP stdio 子进程自检。

## 当前限制与后续路线

- **去水印是 AI 补全，不是还原**：大面积遮挡、复杂纹理/人脸/文字可能留下痕迹。
- 视频去水印目前支持**固定位置 ROI**；移动水印关键帧跟踪、ProPainter 精细引擎尚未实现。
- **快速高清**是 Lanczos 插值放大（不会生成新细节），不等价于 AI 超分；Real-ESRGAN 等超分模式暂未实现。
- **AI 换装**仅限 AI 生成图；若图片没有 AI 元数据，需用户自行勾选确认。SD1.5 对复杂姿势/多人物效果有限；在线换装 Provider 仅完成方案，尚未接入。
- **文稿净化**仅支持 `.docx/.txt/.md`，不处理旧版 `.doc`；DOCX 输出为重建文档（A4/宋体小四/1.5 倍行距/首行缩进 2 字符），不带原图片、页眉页脚与水印。
- **文稿**：`.docx/.txt/.md/.html/.htm/.rtf` 互转（输出 DOCX/TXT/MD/HTML/RTF）；形状/图片/批注/旧版 `.doc` 不保留；RTF→其他格式只提取纯文本（标题会降级为正文）；不处理旧版 `.doc`。
- 在线 API：已实现 **OpenAI 兼容对话接口的配置、连通性测试与文本对话**；图片/视频类在线生成（在线换装、云端超分等）尚未接入，见 `docs/ONLINE_OFFLINE_PLAN.md`。
- MCP 插件：本地 stdio 服务器，默认需要本机 Python 环境（`.venv`），不随 GUI 打包成单文件 exe。
- 去马赛克（Real-ESRGAN / CodeFormer）、隐私打码、OCR 自动选区、工程文件、Windows 安装包尚未实现。
- 本机 GPU 为 RTX 4050 Laptop 6GB；依赖、缓存、模型和临时文件放在 `J:` 盘（C 盘空间紧张）。

## 目录

```
docs/ARCHITECTURE.md         底层框架、运行原理、工作模式、依赖清单
docs/WORKBENCH_PLAN.md       六模块工作台扩展方案
docs/ONLINE_OFFLINE_PLAN.md  在线+离线双模式方案（API 配置/对话已实现，在线图像编辑待接）
docs/MCP_PLUGIN.md           MCP 插件使用说明与工具参数
mcp.json.example             外部客户端 MCP 配置模板
models/README.md             模型清单、校验值与下载说明
scripts/download_models.py   模型下载/校验脚本
requirements-core.txt        核心 Python 依赖
requirements-ai.txt          CUDA 版 torch 与 diffusers 依赖
app/main.py                  GUI 入口
app/ui/                      PySide6 界面（主窗口、画布、主题、功能页）
app/cli.py                   命令行入口
app/mcp_server.py            MCP Server（stdio JSON-RPC 2.0）
app/engines/                 去水印、快速高清、转换、文稿转换/净化、API 设置等引擎
tests/                       自动化测试
```