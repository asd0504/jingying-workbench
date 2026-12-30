# 构建净影工作台轻量安装包（仅程序本体，不含模型权重）
# 用法：
#   powershell -ExecutionPolicy Bypass -File .\scripts\build_installer.ps1
# 输出：dist\净影工作台-<版本>-安装包.exe
param(
    [string]$Root = "",
    [string]$Version = "",
    [string]$DistDir = "",
    [string]$Output = "",
    [string]$SevenZipDir = "J:\dev\tools\7zip\extracted",
    [string]$SevenZa = "J:\dev\tools\7zip\extra\x64\7za.exe",
    [string]$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
    [switch]$ReusePayload
)
$ErrorActionPreference = "Stop"
if ([string]::IsNullOrWhiteSpace($Root)) { $Root = Split-Path -Parent $PSScriptRoot }
if ([string]::IsNullOrWhiteSpace($DistDir)) { $DistDir = Join-Path $Root "dist\JingYing" }
$python = Join-Path $Root ".venv\Scripts\python.exe"
if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = (& $python -c "import app; print(app.__version__)").Trim()
}
if ([string]::IsNullOrWhiteSpace($Output)) {
    $Output = Join-Path $Root "dist\净影工作台-$Version-安装包.exe"
}
$sevenZip = Join-Path $SevenZipDir "7z.exe"
foreach ($p in @($DistDir, $python, $sevenZip, $SevenZa, $Csc)) {
    if (-not (Test-Path -LiteralPath $p)) { throw "找不到：$p" }
}
$exe = Join-Path $DistDir "JingYing.exe"
if (-not (Test-Path -LiteralPath $exe)) { throw "安装目录缺少 JingYing.exe：$DistDir" }

# 更新器与清单缺失时自动补生成
$updater = Join-Path $DistDir "_internal\tools\updater\JingYingUpdater.exe"
if (-not (Test-Path -LiteralPath $updater)) {
    $winPs = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    & $winPs -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root "scripts\build_updater.ps1") -Output $updater
    if ($LASTEXITCODE -ne 0) { throw "生成更新器失败" }
}
$manifest = Join-Path $DistDir "file_manifest.json"
if (-not (Test-Path -LiteralPath $manifest)) {
    & $python (Join-Path $Root "scripts\build_update_manifest.py") --dist $DistDir --version $Version --quiet
    if ($LASTEXITCODE -ne 0) { throw "生成更新清单失败" }
}

$buildDir = Join-Path $Root "build\installer"
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
$hasModels = Test-Path -LiteralPath (Join-Path $DistDir "_internal\models")
if ($hasModels) {
    Write-Warning "检测到 _internal\models，将从安装包中排除（安装包只含程序本体，模型由应用内按需下载）。"
}

# 计算需要占用的未压缩空间（排除模型目录）
$files = Get-ChildItem -LiteralPath $DistDir -Recurse -File | Where-Object {
    $rel = $_.FullName.Substring($DistDir.Length + 1)
    -not ($rel -match '^_internal\\models(\\|$)')
}
$requiredBytes = [int64](($files | Measure-Object -Property Length -Sum).Sum)
$fileCount = $files.Count
Write-Host "程序本体：$fileCount 个文件，未压缩约 $([math]::Round($requiredBytes / 1GB, 2)) GB"

$payload = Join-Path $buildDir "payload.7z"
if ($ReusePayload -and (Test-Path -LiteralPath $payload)) {
    Write-Host "复用已有载荷：$payload（$([math]::Round((Get-Item -LiteralPath $payload).Length / 1GB, 2)) GB）"
} else {
    if (Test-Path -LiteralPath $payload) { Remove-Item -LiteralPath $payload -Force }
    # 7z 压缩（排除模型目录）
    Push-Location $DistDir
    try {
        $7zArgs = @("a", "-t7z", $payload, "*", "-mx=5", "-mmt=on", "-bsp1", "-bso1", "-xr!_internal\models\*")
        & $sevenZip @7zArgs
        if ($LASTEXITCODE -ne 0) { throw "7z 压缩失败（exit=$LASTEXITCODE）" }
    } finally {
        Pop-Location
    }
    if (-not (Test-Path -LiteralPath $payload)) { throw "未生成 payload.7z" }
    Write-Host "压缩完成：$payload（$([math]::Round((Get-Item -LiteralPath $payload).Length / 1GB, 2)) GB）"
}

# 生成安装器版本/体积信息
$infoCs = Join-Path $buildDir "InstallerInfo.cs"
$infoText = @"
namespace JingYingInstaller
{
    internal static class InstallerInfo
    {
        public const string Version = "$Version";
        public const long RequiredBytes = ${requiredBytes}L;
    }
}
"@
[IO.File]::WriteAllText($infoCs, $infoText, (New-Object Text.UTF8Encoding($false)))

$installerCs = Join-Path $Root "scripts\installer\Installer.cs"
$stub = Join-Path $buildDir "installer_stub.exe"
if (Test-Path -LiteralPath $stub) { Remove-Item -LiteralPath $stub -Force }
$fw = Split-Path -Parent $Csc
$refs = @(
    (Join-Path $fw "System.Windows.Forms.dll"),
    (Join-Path $fw "System.Drawing.dll"),
    (Join-Path $fw "Microsoft.CSharp.dll"),
    (Join-Path $fw "System.Core.dll")
)
$cscArgs = @(
    "/nologo", "/target:winexe", "/optimize+", "/platform:anycpu",
    "/out:$stub",
    "/resource:$SevenZa,SevenZip.7za.exe"
) + ($refs | ForEach-Object { "/r:$_" }) + @($installerCs, $infoCs)
& $Csc @cscArgs
if ($LASTEXITCODE -ne 0) { throw "编译安装器失败（exit=$LASTEXITCODE）" }

# 拼接：stub + payload + 8字节长度 + 8字节魔数 JYPAYLD1
$outDir = Split-Path -Parent $Output
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
if (Test-Path -LiteralPath $Output) { Remove-Item -LiteralPath $Output -Force }
$buffer = New-Object byte[] (4 * 1024 * 1024)
$outFs = [IO.File]::Open($Output, [IO.FileMode]::Create, [IO.FileAccess]::Write)
try {
    foreach ($part in @($stub, $payload)) {
        $inFs = [IO.File]::OpenRead($part)
        try {
            while (($read = $inFs.Read($buffer, 0, $buffer.Length)) -gt 0) {
                $outFs.Write($buffer, 0, $read)
            }
        } finally { $inFs.Dispose() }
    }
    $payloadLen = (Get-Item -LiteralPath $payload).Length
    $lenBytes = [BitConverter]::GetBytes([int64]$payloadLen)
    $outFs.Write($lenBytes, 0, 8)
    $magic = [Text.Encoding]::ASCII.GetBytes("JYPAYLD1")
    if ($magic.Length -ne 8) { throw "安装器魔数长度必须为 8 字节" }
    $outFs.Write($magic, 0, 8)
} finally { $outFs.Dispose() }

$outItem = Get-Item -LiteralPath $Output
Write-Host "安装包已生成：$Output（$([math]::Round($outItem.Length / 1GB, 2)) GB）"
Write-Host "静默安装示例：& '$Output' /S /D=J:\Programs\JingYing --no-launch"