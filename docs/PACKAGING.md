# 净影工作台 · 打包说明（v0.5.0）

> 当前状态：**打包脚本已准备，但尚未在本机执行验证**。本机 `.venv` 未安装 PyInstaller（NSIS 位于 `J:\dev\tools\nsis\3.10\nsis-3.10\makensis.exe`）。
> PyTorch CUDA 版体积较大（数 GB），构建耗时长且与显存/CUDA DLL 有关，建议单独安排一轮打包与安装包实测。

## 前置条件

- Windows 10/11 x64
- 项目虚拟环境 `.venv` 已装好全部依赖（含 CUDA 版 torch）
- PyInstaller（尚未安装）：

```powershell
Set-Location J:\dev\watermark-mosaic-studio
.\.venv\Scripts\python.exe -m pip install pyinstaller
```

- 模型权重不需要打进安装包（约 2.3 GB），建议首次使用时在「设置与模型」页按需下载，或手动复制：
  - `models\lama.pt`
  - `models\sd15-inpaint\`（13 个文件）
- FFmpeg / ffprobe 为外部依赖：确认 `C:\Users\chuqi\.local\ffmpeg\bin\ffmpeg.exe` 仍在（或把 ffmpeg 放到 PATH）。

## 构建免安装目录

```powershell
Set-Location J:\dev\watermark-mosaic-studio
# 默认使用 .venv\Scripts\python.exe
powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1
# 同时把本地已下载的模型复制到产物目录（耗时取决于磁盘，约 2.3 GB）
powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1 -CopyModels
```

产物位于 `dist\JingYing\`（PyInstaller onedir）。

### 注意事项（未验证项，首次打包后请逐项核对）

1. **模型路径**：打包后源码 `PROJECT_ROOT` 指向 `_internal`；脚本默认把模型复制到 `dist\JingYing\_internal\models\`。若启动后提示找不到模型，可在「设置与模型」页看路径，或设置环境变量 `JINGYING_MODEL_DIR` 指向 `dist\JingYing\models`。
2. **FFmpeg**：若目标电脑没有 `C:\Users\chuqi\.local\ffmpeg\bin\ffmpeg.exe`，需随包附带 ffmpeg 或加入 PATH。
3. **体积**：CUDA 版 torch 会让免安装目录达到数 GB；如需精简，可在打包环境改用 CPU 版 torch（AI 功能会明显变慢）。
4. **MCP Server**：默认仍以源码方式 `python -m app.mcp_server` 运行；打包后的 MCP 入口需另行验证。
5. **NSIS 安装包**：本版未生成 `.nsi` 脚本；确认免安装目录运行正常后，可再用 NSIS 制作安装器与桌面快捷方式（源码方式仍可使用 `scripts\launch_gui.vbs` + 桌面 `净影工作台.lnk`）。

## 当前可用的验证入口

- 源码 GUI：桌面快捷方式「净影工作台」或 `.venv\Scripts\python.exe -m app.main`
- 全量测试：`$env:TMP='J:\dev\.cache\tmp'; $env:TEMP='J:\dev\.cache\tmp'; $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q`（v0.5.0：45 passed）
- 诊断信息：GUI「设置与模型」→「导出诊断信息」，输出到 `outputs\diagnostics\`