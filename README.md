# 净影 · 去水印与去马赛克工具

本地离线的 Windows 桌面软件（Python 3.12 + PySide6 + PyTorch CUDA + FFmpeg），用于处理自己拥有版权或已获授权的图片/视频素材。

> 当前阶段：**v0.2.0 · M1 图片去水印 + M2 视频去水印（固定选区）已可用**。详细架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，工作记忆见 [PROJECT.md](PROJECT.md)。

## 已实现功能

- **图片去水印**：矩形框选 / 画笔涂抹 / 橡皮擦，撤销与清空；LaMa ROI 局部补全；预览与「查看原图对比」；导出 PNG/JPG（自动去重复文件名逻辑：导出对话框默认 `原名_clean.png`），不覆盖原图，保留 PNG 透明通道。
- **视频去水印**：载入视频并拖动时间轴查看任意画面；框选一个或多个固定水印区域；单帧预览；整段导出 MP4（H.264 / yuv420p / CRF 可调），保留原音频（AAC/MP3 直通，其余转 AAC）；逐帧 LaMa 补全 + 光流时序平滑减少闪烁；支持进度显示与取消，取消/失败自动清理临时文件。
- **命令行批处理**：`python -m app.cli image/video/info`，便于脚本化与测试。
- **6GB 显存适配**：只对选区外扩 ROI 推理，长边超过 960px 自动缩放，显存不足自动降至 480px 重试；模型进程内单例驻留。

## 启动

```powershell
# 方式一：双击项目根目录的 启动净影.bat
# 方式二：命令行
cd J:\dev\watermark-mosaic-studio
.venv\Scripts\python.exe -m app.main
```

首次使用前确认 `models/lama.pt` 存在（已下载）；缺失时运行：

```powershell
.venv\Scripts\python.exe scripts\download_models.py
```

## 命令行示例

```powershell
# 图片：矩形 x,y,w,h（可重复 --rect 或多个区域）
.venv\Scripts\python.exe -m app.cli image input.jpg output.png --rect 700,430,240,80 --dilate 4 --feather 3

# 视频：固定区域去水印
.venv\Scripts\python.exe -m app.cli video input.mp4 output.mp4 --rect 326,196,140,56 --crf 18

# 查看视频信息
.venv\Scripts\python.exe -m app.cli info input.mp4
```

## 测试

```powershell
.venv\Scripts\python.exe -m pytest -q
```

当前 8 个测试覆盖：蒙版/图片 ROI 修复、原图不被修改、单帧视频修复、整段视频导出（帧数/分辨率/音轨校验）、取消清理、GUI 图片与视频的选区→预览→导出流程。

## 当前限制与后续路线

- **去水印是 AI 补全，不是还原**：大面积遮挡、复杂纹理/人脸/文字可能留下痕迹。
- 视频当前支持**固定位置 ROI**；移动水印关键帧跟踪、ProPainter 精细引擎尚未实现。
- 去马赛克（Real-ESRGAN / CodeFormer）、隐私打码、OCR 自动选区、工程文件 `.wmproj.json`、Windows 安装包尚未实现；且去马赛克不可逆，只能生成“看起来合理”的内容，不能还原真实身份或文字。
- 本机 GPU 为 RTX 4050 Laptop 6GB；全部依赖、缓存、模型和临时文件放在 `J:` 盘（C 盘空间紧张）。

## 目录

```
docs/ARCHITECTURE.md     底层框架、运行原理、工作模式、依赖清单
models/README.md         模型清单、校验值与下载说明
scripts/download_models.py  模型下载/校验脚本
requirements-core.txt    核心 Python 依赖
requirements-ai.txt      CUDA 版 torch 安装说明
app/main.py              GUI 入口
app/ui/                  PySide6 界面（主窗口、画布、主题）
app/engines/             LaMa 引擎、图片读写、视频修复管线
app/runtime/             设备探测、FFmpeg 封装
app/cli.py               命令行入口
tests/                   自动化测试
```