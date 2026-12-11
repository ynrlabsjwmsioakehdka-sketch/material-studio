# 把仓库里的 Python 解析核心同步进 Android 工程（Chaquopy 的 src/main/python）。
#
# 为什么要复制而不是直接指向仓库根：Chaquopy 会把 srcDirs 里的**所有** .py 打进 APK，
# 指向仓库根会把 artifacts/、tests/、.toolchain/ 一起拖进去（几百 MB）。
#
# 约定：
#   * **递归**复制 app/ platform_adapters/ core/（含 app/material_studio/engines 等子包）
#   * 复制根目录 douyin_parser.py
#   * **不**复制根目录 watermark.py —— 手机端用 app/src/mobile_python/watermark.py 兼容层
#   * mobile_python/ 下的文件最后覆盖，保证 mobile_server.py / mobile_ui.py 一定存在
#   * 跳过 __pycache__
[CmdletBinding()]
param(
    [string]$RepoRoot = "",
    [string]$Dest = ""
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Definition

if (-not $RepoRoot) { $RepoRoot = (Resolve-Path (Join-Path $here "..")).Path }
if (-not $Dest) { $Dest = Join-Path $here "app\src\main\python" }

Write-Host "[sync] repo = $RepoRoot"
Write-Host "[sync] dest = $Dest"

if (Test-Path $Dest) { Remove-Item -Recurse -Force $Dest }
New-Item -ItemType Directory -Force -Path $Dest | Out-Null

function Copy-PyTree {
    param([string]$Source, [string]$Target)
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    $root = (Resolve-Path $Source).Path.TrimEnd("\")
    Get-ChildItem $Source -Recurse -File -Filter *.py | Where-Object {
        $_.FullName -notmatch "\\__pycache__\\"
    } | ForEach-Object {
        $rel = $_.FullName.Substring($root.Length).TrimStart("\")
        $outFile = Join-Path $Target $rel
        $outDir = Split-Path -Parent $outFile
        if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
        Copy-Item $_.FullName -Destination $outFile -Force
    }
}

foreach ($dir in @("app", "platform_adapters", "core")) {
    $src = Join-Path $RepoRoot $dir
    if (-not (Test-Path $src)) { throw "missing directory: $src" }
    Copy-PyTree -Source $src -Target (Join-Path $Dest $dir)
}

foreach ($file in @("douyin_parser.py")) {
    $src = Join-Path $RepoRoot $file
    if (-not (Test-Path $src)) { throw "missing file: $src" }
    Copy-Item $src -Destination (Join-Path $Dest $file) -Force
}

# 手机端专用模块（后写，覆盖同名文件）
$mobile = Join-Path $here "app\src\mobile_python"
Get-ChildItem $mobile -File -Filter *.py | Copy-Item -Destination $Dest -Force

$count = (Get-ChildItem $Dest -Recurse -File -Filter *.py | Measure-Object).Count
Write-Host "[sync] done: $count python files"
Get-ChildItem $Dest -Directory | ForEach-Object {
    $n = (Get-ChildItem $_.FullName -Recurse -File -Filter *.py | Measure-Object).Count
    Write-Host ("       {0,-18} {1,4}" -f $_.Name, $n)
}

# 冒烟：确认关键模块都在（少一个手机上就是白屏）
$required = @(
    "mobile_server.py",
    "mobile_ui.py",
    "watermark.py",
    "app\__init__.py",
    "app\material_studio\__init__.py",
    "app\material_studio\integrations\__init__.py",
    "app\material_studio\engines\native.py",
    "app\material_studio\contract.py",
    "platform_adapters\__init__.py",
    "platform_adapters\douyin.py",
    "platform_adapters\wechat.py",
    "platform_adapters\channels.py",
    "platform_adapters\doubao.py",
    "core\__init__.py"
)
$missing = @()
foreach ($rel in $required) {
    if (-not (Test-Path (Join-Path $Dest $rel))) { $missing += $rel }
}
if ($missing.Count -gt 0) {
    throw ("missing in dest: " + ($missing -join ", "))
}
Write-Host "[sync] required modules OK"
