# 净影工作台 · 打包、安装与应用内更新（v0.7.0）

> v0.7.0 采用 **PyInstaller onedir 轻量本体 + 自解压安装器 + 独立 C# 更新器**：
> - 安装包只含程序本体（含 FFmpeg/ffprobe 与更新器），**不包含任何模型权重**；模型由用户在「设置与模型」页按需下载。
> - 模型默认保存到 `%LOCALAPPDATA%\JingYing\models`（可在设置页修改；建议改到空间充足的磁盘）。
> - 应用内更新支持 **HTTPS 发布清单** 与 **本地离线清单**，只下载有变化的文件，先暂存、退出后替换、失败回滚。

## 1. 目录与产物

```
dist/
├─ JingYing/                               # 免安装目录（PyInstaller onedir）
│  ├─ JingYing.exe
│  ├─ file_manifest.json                   # 安装根清单（更新用，记录每个文件的 SHA256/大小）
│  └─ _internal/
│     ├─ tools/ffmpeg/bin/{ffmpeg,ffprobe}.exe
│     ├─ tools/updater/JingYingUpdater.exe # 退出后替换文件的更新器
│     └─ ...（Python 运行时、PySide6、torch、diffusers、transformers 等）
├─ release/
│  ├─ latest.json                          # 发布清单（文件 url 为相对路径 files/<path>）
│  └─ files/                               # 发布时需与 latest.json 一起上传（即 dist/JingYing 内容）
└─ 净影工作台-0.7.0-安装包.exe              # 单文件安装器（内嵌 7za + 7z 载荷）
```

## 2. 前置条件

- Windows 10/11 x64，项目虚拟环境 `.venv` 已装好依赖（含 CUDA 版 torch、PyInstaller 6.22.3）。
- FFmpeg / ffprobe：默认从 `C:\Users\chuqi\.local\ffmpeg\bin` 附带进 `_internal\tools\ffmpeg\bin`。
- 7-Zip：`J:\dev\tools\7zip\extracted\7z.exe`（压缩）与 `J:\dev\tools\7zip\extra\x64\7za.exe`（内嵌安装器）。
- C# 编译器：`C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`。
- 磁盘：构建需要 ≥ 8 GB 临时空间；C 盘空间紧张时设置 `TMP`/`TEMP` 到数据盘（如 `J:\dev\cache_tmp`）。

```powershell
$env:TMP='J:\dev\cache_tmp'; $env:TEMP='J:\dev\cache_tmp'
Set-Location J:\dev\watermark-mosaic-studio
```

## 3. 构建步骤

### 3.1 免安装目录（含更新器与本地/发布清单）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1
# 可选参数：-Clean（清理 PyInstaller 缓存重新分析）、-ReleaseNotes "说明"、-MinCompatible 0.7.0
# 默认移除 _internal\models（轻量本体）；仅离线完整包才使用 -CopyModels
```

脚本依次执行：
1. PyInstaller `--onedir --windowed` 打包（附带 `assets/` 与 `ffmpeg/ffprobe`，hidden-import 新增 `app.runtime.{paths,gpu_profile,updater}` 等）；
2. 删除产物中的 `_internal\models`（除非 `-CopyModels`）；
3. 调用 `scripts\build_updater.ps1` 将 `JingYingUpdater.exe` 编译到 `_internal\tools\updater\`；
4. 调用 `scripts\build_update_manifest.py` 生成 `dist\JingYing\file_manifest.json` 与 `dist\release\latest.json`。

### 3.2 生成安装包

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_installer.ps1
# 输出：dist\净影工作台-0.7.0-安装包.exe
```

脚本依次执行：7z 压缩 `dist\JingYing`（排除 `_internal\models\*`）→ 生成 `InstallerInfo.cs`（版本与所需字节数）→ 用 csc 编译 `scripts\installer\Installer.cs` 为 WinForms 壳并内嵌 `7za.exe` → 拼接 `stub + payload.7z + 8字节长度 + 8字节魔数 JYPAYLD1` footer。

安装器行为：
- 默认安装到 `%LOCALAPPDATA%\Programs\JingYing`（无需管理员权限）；若系统盘剩余空间不足 `本体 + 300 MB`，自动选剩余空间最大的固定磁盘 `X:\Programs\JingYing`。
- 正常双击进入 WinForms 界面，可改目录、显示解压进度；完成后创建桌面与开始菜单快捷方式「净影工作台」、写入 HKCU 卸载项、生成 `uninstall.ps1`/`uninstall.cmd`，并启动程序。
- 静默参数：`/S`（或 `--silent`）、`/D=目录`、`--dir=目录`、`--no-launch`、`--no-shortcut`、`--no-reg`。
- 安装日志：`%TEMP%\JingYingInstall.log`。安装器未签名，SmartScreen 提示属预期。

卸载：开始菜单/设置「应用」中的「净影工作台」，或运行安装目录下 `uninstall.cmd`（删除快捷方式、HKCU 卸载项与安装目录；不删除 `%LOCALAPPDATA%\JingYing` 下的模型/更新数据）。

## 4. 模型与数据位置

| 项 | 位置 |
| --- | --- |
| 安装目录 | `%LOCALAPPDATA%\Programs\JingYing`（或自选/自动回退的 `X:\Programs\JingYing`） |
| 模型目录（安装版默认） | `%LOCALAPPDATA%\JingYing\models`（环境变量 `JINGYING_MODEL_DIR` 或设置页可改；源码版默认项目 `models\`） |
| 应用数据/更新暂存 | `%LOCALAPPDATA%\JingYing\`（`JINGYING_DATA_DIR` 可覆盖；更新暂存位于 `updates\v<版本>\`） |
| 模型可选包 | `lama`（必需，去水印）、`sd15-inpaint`（AI 换装默认，~2.0 GB）、`lcm-lora-sdv1-5`（可选加速 ~128 MB）、`realisticvision-inpaint`（可选写实 ~2.0 GB）、`sdxl-inpaint`（可选，仅 ≥ 8 GB 显存实验性 ~6.9 GB） |
| 更新日志 | `%TEMP%\JingYingUpdate.log` |

模型不会随安装包分发，也不会在启动/安装时自动下载；每个包在设置页/换装页按需点击下载，支持 `.part` 断点续传、进度与 SHA256 校验。

## 5. 应用内更新

### 5.1 清单格式（schema=1）

```json
{
  "schema": 1,
  "version": "0.8.0",
  "notes": "更新说明",
  "min_compatible_version": "0.7.0",
  "files": [
    {"path": "JingYing.exe", "size": 123456, "sha256": "…", "url": "files/JingYing.exe"},
    {"path": "_internal/foo.dll", "size": 234567, "sha256": "…", "url": "files/_internal/foo.dll"}
  ],
  "delete": ["_internal/old_file.txt"]
}
```

- 安装根的 `file_manifest.json` 是本地基线清单（无 `url`，`url` 由 `build_remote_manifest` 补为相对 `files/` 的地址）。
- 客户端配置：设置页「软件更新」填写 `https://<发布根>/latest.json` 或本地路径（如 `J:\dev\release\latest.json`；也可填目录）。
- 更新计划只包含新增、大小或 SHA256 变化的文件与 `delete` 列表；模型目录（`models/`、`_internal/models/`）与 `file_manifest.json` 不参与更新。

### 5.2 发布一次新版本

```powershell
# 1) 改完代码、提升版本号（app/__init__.py、pyproject.toml、mcp_server.py）并测试
# 2) 重建本体、更新器与清单（生成 dist\release\latest.json）
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1 -ReleaseNotes "本次更新说明"
# 3) 把 dist\JingYing 中的文件按相对路径复制到发布目录的 files/（或直接以 dist\JingYing 上传）
# 4) 上传 latest.json 与 files/ 到任意支持 HTTPS 静态托管的服务（GitHub Releases 静态文件/对象存储/自建 Nginx 均可）
```

> 客户端会在已有 `file_manifest.json` 的基础上做文件级比对，因此发布目录只需提供 `latest.json` 与 `files/` 即可让已安装 0.7.0 的用户增量升级；若需要同时支持全新安装，另行分发安装包。

### 5.3 客户端更新流程

1. 设置页点击「检查更新」或勾选「启动后每 24 小时自动检查更新（仅安装版）」；
2. 「下载并安装」：仅下载变更文件到暂存目录并校验；源码模式下只下载/暂存，不覆盖源码；
3. 安装版点击确认后调用 `_internal\tools\updater\JingYingUpdater.exe`（传入源、目标、清单、备份目录、主进程 PID、重启程序），主界面关闭；
4. 更新器等待主进程退出 → 预检全部变更文件存在且大小/哈希匹配 → 备份将被替换/删除的文件 → 复制新文件 → 删除废弃文件 → 写回新的 `file_manifest.json` → 重启 `JingYing.exe`；
5. 任一步失败则按备份回滚，保留旧版本可启动，详细日志写入 `%TEMP%\JingYingUpdate.log`；
6. 本地离线清单（`latest.json` + `files/`）亦可在无网络环境完成同样流程。

## 6. 验证清单（每次发布前）

```powershell
# 全量测试（v0.7.0：60 passed）
$env:TMP='J:\dev\cache_tmp'; $env:TEMP='J:\dev\cache_tmp'; $env:QT_QPA_PLATFORM='offscreen'
.\.venv\Scripts\python.exe -m pytest -q

# 静默安装到测试目录并检查：文件完整、无 models 目录
$p = Start-Process -FilePath ".\dist\净影工作台-0.7.0-安装包.exe" `
  -ArgumentList "/S","/D=J:\dev\test_install\JingYing","--no-shortcut","--no-reg","--no-launch" -Wait -PassThru
"exit=$($p.ExitCode)"
Test-Path J:\dev\test_install\JingYing\JingYing.exe
Test-Path J:\dev\test_install\JingYing\_internal\models          # 应为 False
Test-Path J:\dev\test_install\JingYing\_internal\tools\updater\JingYingUpdater.exe
Test-Path J:\dev\test_install\JingYing\file_manifest.json
```

- 启动安装后的 `JingYing.exe`，在设置页确认版本 `0.7.0`、显卡档位（本机 RTX 4050 Laptop 应为中档）、模型列表为「未下载」状态；
- 更新器冒烟可参考 `tests/test_v070.py` 或 `build\updater_test\JingYingUpdater.exe` 的手工用例（成功替换/回滚）；
- 真实 HTTPS 更新与真实大模型下载建议在发布前用测试清单/小文件各跑通一次。

### 6.1 v0.7.0 本轮实测（2026-12-29）

| 项 | 结果 |
| --- | --- |
| 全量 pytest | `60 passed, 5 warnings in 299.87s`（旧 50 + 新增 v0.7.0 10） |
| PyInstaller 产物 `dist\JingYing` | 7,163 个文件 / 4.79 GB（5,148,088,102 B）；**无** `_internal\models`；含 `JingYingUpdater.exe`(10,240 B)、`ffmpeg.exe`、`ffprobe.exe`、`file_manifest.json` |
| 清单 | `file_manifest.json` schema=1 version=0.7.0，7,163 文件，不含 `file_manifest.json` 自身与模型；`dist\release\latest.json` 文件 `url` 以 `files/` 开头 |
| 安装包 `dist\净影工作台-0.7.0-安装包.exe` | 1.89 GB（2,025,539,281 B），由 stub(1,355,264 B) + `payload.7z`(1.89 GB) + 16 B footer 组成 |
| 静默安装测试 | `/S /D=J:\dev\test_install\JingYing --no-shortcut --no-reg --no-launch` → exit=0，耗时约 311 s（本机慢盘解压 4.8 GB）；产物 7,166 文件 / 4.8 GB，**无** `_internal\models`；`JingYingUpdater.exe`、ffmpeg/ffprobe、`uninstall.ps1`/`uninstall.cmd`、`file_manifest.json` 均存在 |
| 安装后启动 | `JingYing.exe` 正常驻留，窗口标题「净影 · 桌面工作台」，Responding=True |
| 更新器 C# 冒烟 | 成功路径：变更文件更新、未变文件不动、删除项移除、`file_manifest.json` 写回，exit=0；staging 缺文件时预检失败 exit=1 且目标未改动 |
| 未实测项 | 真实 HTTPS 托管更新的端到端下载、真实大模型包下载（下载逻辑由单测模拟覆盖，未拉取数 GB 真实权重）；GUI 手动安装/卸载界面点击流（静默路径已验证） |

> 构建/安装坑记录：
> - 安装器 footer 魔数必须是 **8 字节**（本版 `JYPAYLD1`）；曾误用 9 字符 `JYPAYLOAD` 而只写入前 8 字节，导致安装报「未包含有效载荷」，已修复并重建安装器。
> - 重新打安装包但 `build\installer\payload.7z` 未变时，可加 `-ReusePayload` 跳过漫长的 7z 压缩，仅重编译 stub 并重新拼接（分钟级）。

## 7. 已知限制

- 安装器与程序均未进行代码签名：SmartScreen 会提示未知发布者。
- 安装器为自解压实现（非 MSI/NSIS），企业批量部署需自行适配静默参数。
- FFmpeg/ffprobe 通过 `--add-data` 打入 `_internal\tools\ffmpeg\bin`；若构建机缺失该目录，脚本只警告、目标机需自行安装 FFmpeg 或配置 PATH。
- MCP Server 仍以 `python -m app.mcp_server` 源码方式为主，未在安装版中自动注册外部客户端。
- 更新只覆盖程序文件；若未来新增/重命名模型包，由模型注册表另行管理，不影响更新回滚。
- 首次 AI 使用前需联网下载对应模型包（或手动复制到模型目录）；纯离线机器可预先拷贝模型目录。