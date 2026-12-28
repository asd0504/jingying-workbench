# 净影工作台 Windows 免安装目录构建脚本（需要先安装 PyInstaller）
# 用法：
#   powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1 -CopyModels
param(
    [string]$Python = "",
    [string]$Name = "JingYing",
    [switch]$CopyModels,
    [switch]$Clean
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
$argsList = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--onedir",
    "--windowed",
    "--name", $Name,
    "--icon", $icon,
    "--add-data", "assets;assets",
    "--hidden-import", "scripts",
    "--hidden-import", "scripts.download_models",
    "--hidden-import", "app.mcp_server",
    "--collect-data", "diffusers",
    "--collect-data", "transformers",
    "app\main.py"
)
if ($Clean) {
    $argsList = @($argsList[0], $argsList[1], "--clean") + $argsList[2..($argsList.Length - 1)]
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

if ($CopyModels) {
    $srcModels = Join-Path $Root "models"
    $internalModels = Join-Path $distDir "_internal\models"
    New-Item -ItemType Directory -Force -Path $internalModels | Out-Null
    foreach ($item in @("lama.pt", "sd15-inpaint")) {
        $src = Join-Path $srcModels $item
        if (Test-Path -LiteralPath $src) {
            Copy-Item -LiteralPath $src -Destination (Join-Path $internalModels $item) -Recurse -Force
        }
    }
    Write-Host "模型已复制到：$internalModels"
}

Write-Host "构建完成：$distDir"
Write-Host "首次运行前请核对 docs\PACKAGING.md 中的模型路径/FFmpeg/体积注意事项（本脚本尚未在本机实际验证）。"