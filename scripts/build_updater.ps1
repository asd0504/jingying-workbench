# 使用 .NET Framework 自带 csc 编译 Windows 更新器（C# 5 语法，避免依赖额外 SDK）
# 产物：dist\JingYing\_internal\tools\updater\JingYingUpdater.exe
param(
    [string]$Output = "",
    [string]$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Output)) {
    $Output = Join-Path $Root "dist\JingYing\_internal\tools\updater\JingYingUpdater.exe"
}
if (-not (Test-Path -LiteralPath $Csc)) {
    throw "找不到 csc.exe：$Csc"
}
$src = Join-Path $Root "scripts\updater\JingYingUpdater.cs"
if (-not (Test-Path -LiteralPath $src)) {
    throw "找不到更新器源码：$src"
}
$outDir = Split-Path -Parent $Output
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$fw = Split-Path -Parent $Csc
$refs = @(
    (Join-Path $fw "Microsoft.CSharp.dll"),
    (Join-Path $fw "System.Core.dll"),
    (Join-Path $fw "System.Web.Extensions.dll"),
    (Join-Path $fw "System.Windows.Forms.dll")
)
$argsList = @(
    "/nologo", "/target:winexe", "/optimize+", "/platform:anycpu",
    "/out:$Output"
) + ($refs | ForEach-Object { "/r:$_" }) + @($src)
& $Csc @argsList
if ($LASTEXITCODE -ne 0) {
    throw "编译更新器失败（exit=$LASTEXITCODE）"
}
Write-Host "更新器已生成：$Output"