# 净影工作台 Windows 免安装目录构建脚本（需要 PyInstaller）
# 用法：
#   powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1 -Clean
#   powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1 -CopyModels
# 默认仅构建程序本体（不含模型），并编译更新器、生成 file_manifest.json / dist\release\latest.json。
param(
    [string]$Python = "",
    [string]$Name = "JingYing",
    [string]$FfmpegDir = "C:\Users\chuqi\.local\ffmpeg\bin",
    [switch]$CopyModels,
    [switch]$Clean,
    [string]$ReleaseNotes = "",
    [string]$MinCompatible = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Python)) {
    $Python = Join-Path $Root ".venv\Scripts\python.exe"
}
if (-not (Test-Path -LiteralPath $Python)) {
    throw "找不到 Python：$Python"
}

& $Python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "当前环境未安装 PyInstaller。请先执行：`n  & '$Python' -m pip install pyinstaller`n再重新运行本脚本。"
}

$icon = Join-Path $Root "assets\jingying.ico"
$assetsDir = Join-Path $Root "assets"
$codeformerLicense = Join-Path $Root "app\engines\vendor\CODEFORMER_LICENSE.txt"
$mainPy = Join-Path $Root "app\main.py"
if (-not (Test-Path -LiteralPath $codeformerLicense)) {
    throw "缺少 CodeFormer 许可证原文：$codeformerLicense"
}
$argsList = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--onedir",
    "--windowed",
    "--name", $Name,
    "--icon", $icon,
    "--distpath", (Join-Path $Root "dist"),
    "--workpath", (Join-Path $Root "build\pyinstaller"),
    "--specpath", (Join-Path $Root "build\spec"),
    "--add-data", "$assetsDir;assets",
    "--add-data", "$codeformerLicense;licenses\codeformer",
    "--hidden-import", "scripts",
    "--hidden-import", "scripts.download_models",
    "--hidden-import", "app.mcp_server",
    "--hidden-import", "app.runtime.paths",
    "--hidden-import", "app.runtime.gpu_profile",
    "--hidden-import", "app.runtime.updater",
    "--hidden-import", "app.engines.chat",
    "--hidden-import", "app.engines.chat_memory",
    "--hidden-import", "app.engines.file_reader",
    "--hidden-import", "app.engines.mobile_server",
    "--hidden-import", "app.engines.mobile_web",
    "--hidden-import", "app.ui.mobile_access_dialog",
    "--hidden-import", "app.ui.chat_memory_dialog",
    "--hidden-import", "app.ui.shortcuts",
    "--hidden-import", "app.ui.shortcut_dialog",
    "--hidden-import", "app.engines.deploy",
    "--hidden-import", "app.engines.github_integration",
    "--hidden-import", "app.engines.model_catalog",
    "--hidden-import", "app.engines.ocr",
    "--hidden-import", "app.engines.privacy",
    "--hidden-import", "app.engines.tracker",
    "--hidden-import", "app.engines.face_restore",
    "--hidden-import", "app.engines.text2img",
    "--hidden-import", "app.engines.video_gen",
    "--hidden-import", "app.engines.vendor.codeformer_arch",
    "--hidden-import", "app.ui.pages.privacy_page",
    "--hidden-import", "app.ui.pages.canvas_page",
    "--hidden-import", "app.ui.graph",
    "--hidden-import", "app.ui.graph.scene",
    "--hidden-import", "app.ui.graph.view",
    "--hidden-import", "app.ui.graph.node_item",
    "--hidden-import", "app.ui.graph.edge_item",
    "--hidden-import", "app.ui.graph.commands",
    "--hidden-import", "app.ui.graph.minimap",
    "--hidden-import", "app.ui.graph.mask_dialog",
    "--hidden-import", "app.ui.graph.compare_dialog",
    "--hidden-import", "app.canvas.model",
    "--hidden-import", "app.canvas.io",
    "--hidden-import", "app.canvas.runner",
    "--hidden-import", "app.canvas.cache",
    "--hidden-import", "app.ui.ocr_dialog",
    "--hidden-import", "rapidocr_onnxruntime",
    "--hidden-import", "onnxruntime",
    "--collect-all", "rapidocr_onnxruntime",
    "--hidden-import", "app.runtime.housekeeping",
    "--collect-all", "diffusers",
    "--collect-all", "transformers",
    "--exclude-module", "tkinter",
    "--exclude-module", "matplotlib",
    "--exclude-module", "IPython",
    "--exclude-module", "notebook",
    "--exclude-module", "pytest",
    "--exclude-module", "_pytest",
    "--exclude-module", "torchaudio",
    "--exclude-module", "scipy",
    "--exclude-module", "PySide6.QtWebEngineCore",
    "--exclude-module", "PySide6.QtWebEngineWidgets",
    "--exclude-module", "PySide6.QtQml",
    "--exclude-module", "PySide6.QtQuick",
    "--exclude-module", "PySide6.QtMultimedia",
    "--exclude-module", "PySide6.QtSql",
    "--exclude-module", "PySide6.QtTest",
    "--exclude-module", "PySide6.QtPdf",
    "--exclude-module", "PySide6.QtCharts",
    "--exclude-module", "PySide6.QtDataVisualization",
    $mainPy
)
if ($Clean) {
    $argsList = @($argsList[0], $argsList[1], "--clean") + $argsList[2..($argsList.Length - 1)]
}

# 附带 FFmpeg / ffprobe，使目标电脑无需另装 FFmpeg（运行时由 app/runtime/ffmpeg.py 自动在 tools/ffmpeg/bin 查找）
foreach ($exe in @("ffmpeg.exe", "ffprobe.exe")) {
    $src = Join-Path $FfmpegDir $exe
    if (Test-Path -LiteralPath $src) {
        $argsList = @($argsList[0], $argsList[1], "--add-data", "$src;tools\ffmpeg\bin") + $argsList[2..($argsList.Length - 1)]
    } else {
        Write-Warning "未找到 $src，安装包将不包含 $exe（目标电脑需要自行安装 FFmpeg 或设置环境变量）"
    }
}

Push-Location $Root
try {
    & $Python @argsList
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller 构建失败（exit=$LASTEXITCODE）。请查看上方日志。"
    }
} finally {
    Pop-Location
}

$distDir = Join-Path $Root "dist\$Name"
if (-not (Test-Path -LiteralPath $distDir)) {
    throw "未找到构建产物目录：$distDir"
}

# 模型默认不随安装包分发；若之前手动复制过，先清理，除非显式 -CopyModels
$internalModels = Join-Path $distDir "_internal\models"
if ((Test-Path -LiteralPath $internalModels) -and (-not $CopyModels)) {
    Remove-Item -LiteralPath $internalModels -Recurse -Force
    Write-Host "已移除构建目录中的模型文件（轻量本体模式；模型由应用内按需下载）"
}

# 裁剪运行期不需要的缓存、调试符号、torch 头文件/CMake/静态库，降低安装包与磁盘占用
$pruneScript = Join-Path $Root "scripts\prune_dist.py"
if (Test-Path -LiteralPath $pruneScript) {
    & $Python $pruneScript $distDir
    if ($LASTEXITCODE -ne 0) { throw "产物裁剪失败" }
}

# 编译应用内更新器
$updaterOut = Join-Path $distDir "_internal\tools\updater\JingYingUpdater.exe"
$winPs = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
& $winPs -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root "scripts\build_updater.ps1") -Output $updaterOut
if ($LASTEXITCODE -ne 0) { throw "更新器编译失败" }

if ($CopyModels) {
    $srcModels = Join-Path $Root "models"
    New-Item -ItemType Directory -Force -Path $internalModels | Out-Null
    foreach ($item in @("lama.pt", "sd15-inpaint")) {
        $src = Join-Path $srcModels $item
        if (Test-Path -LiteralPath $src) {
            Copy-Item -LiteralPath $src -Destination (Join-Path $internalModels $item) -Recurse -Force
        }
    }
    Write-Host "模型已复制到：$internalModels（仅离线完整包使用，不在默认安装包中）"
}

# 生成更新清单：安装目录 file_manifest.json 与发布用 latest.json
$version = (& $Python -c "import app; print(app.__version__)").Trim()
$remoteOut = Join-Path $Root "dist\release\latest.json"
$manifestArgs = @(
    (Join-Path $Root "scripts\build_update_manifest.py"),
    "--dist", $distDir,
    "--version", $version,
    "--local-out", (Join-Path $distDir "file_manifest.json"),
    "--remote-out", $remoteOut
)
if (-not [string]::IsNullOrWhiteSpace($ReleaseNotes)) { $manifestArgs += @("--notes", $ReleaseNotes) }
if (-not [string]::IsNullOrWhiteSpace($MinCompatible)) { $manifestArgs += @("--min-compatible", $MinCompatible) }
& $Python @manifestArgs
if ($LASTEXITCODE -ne 0) { throw "生成更新清单失败" }

Write-Host "构建完成：$distDir"
Write-Host "发布清单示例：$remoteOut（files/ 目录随清单上传，布局见 docs/PACKAGING.md）"