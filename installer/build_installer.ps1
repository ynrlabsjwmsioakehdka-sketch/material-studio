# 构建 Windows 安装器（单文件自解压，内嵌主程序）
#
# 为什么不用 Inno Setup / NSIS：本机没有 iscc / makensis，IExpress 在 170 MB 负载上会卡住；
# PyInstaller 现成可用，行为完全可控。
#
# 产物：dist\MaterialStudio-Setup-1.0.0.exe
# 自检：设置 MATERIAL_STUDIO_SETUP_SELFTEST=<json 路径> 运行安装器，可无界面验证安装流程。
[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$NoBuild
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Definition
$repo = (Resolve-Path (Join-Path $here "..")).Path

if (-not $Python) {
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "C:\Python313\python.exe",
        "C:\Python312\python.exe"
    )
    foreach ($c in $candidates) { if (Test-Path $c) { $Python = $c; break } }
}
if (-not $Python -or -not (Test-Path $Python)) { throw "python.exe not found; pass -Python <path>" }

$appExe = Join-Path $repo "dist\DouyinDownloader.exe"
$readme = Join-Path $repo "dist\installer\README.txt"

if (-not $NoBuild -and -not (Test-Path $appExe)) {
    Write-Host "[installer] main exe missing, building with PyInstaller..."
    Push-Location $repo
    try {
        & $Python -m PyInstaller --clean --noconfirm DouyinDownloader.spec
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
    } finally { Pop-Location }
}
if (-not (Test-Path $appExe)) { throw "missing $appExe" }
if (-not (Test-Path $readme)) { throw "missing $readme" }

Write-Host "[installer] python = $Python"
Write-Host "[installer] payload = $appExe"

$env:PYTHONUTF8 = "1"
Push-Location $repo
try {
    & $Python -m PyInstaller --noconfirm --clean --onefile --windowed `
        --name MaterialStudio-Setup `
        --add-data "$appExe;payload" `
        --add-data "$readme;payload" `
        (Join-Path $here "setup_app.py")
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed (installer)" }
} finally { Pop-Location }

$built = Join-Path $repo "dist\MaterialStudio-Setup.exe"
$target = Join-Path $repo "dist\MaterialStudio-Setup-1.0.0.exe"
Copy-Item $built $target -Force
Write-Host ("[installer] done: {0} ({1:N1} MB)" -f $target, ((Get-Item $target).Length / 1MB))
