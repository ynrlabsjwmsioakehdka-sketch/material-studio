# 一键构建 Android APK（无需 Android Studio）。
#
# 依赖（本仓库已在 .toolchain/ 里备好 JDK 17 与 Gradle 8.9，缺失时才报错提示）：
#   * JDK 17
#   * Android SDK（platforms;android-35、build-tools;35.0.0、platform-tools）
#   * Gradle 8.9
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File android\build_apk.ps1
#   powershell -ExecutionPolicy Bypass -File android\build_apk.ps1 -DebugBuild
[CmdletBinding()]
param(
    [switch]$DebugBuild,
    [string]$SdkRoot = "",
    [string]$JdkHome = "",
    [string]$GradleHome = ""
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Definition
$repo = (Resolve-Path (Join-Path $here "..")).Path
$toolchain = Join-Path $repo ".toolchain"

function Find-Jdk {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    $local = Get-ChildItem $toolchain -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like "jdk*" } | Select-Object -First 1
    if ($local) { return $local.FullName }
    if ($env:JAVA_HOME -and (Test-Path $env:JAVA_HOME)) { return $env:JAVA_HOME }
    throw "no JDK 17: unzip a JDK to .toolchain/jdk-17.x, or pass -JdkHome"
}

function Find-Gradle {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    $local = Get-ChildItem $toolchain -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like "gradle-*" } | Select-Object -First 1
    if ($local) {
        $bat = Join-Path $local.FullName "bin\gradle.bat"
        if (Test-Path $bat) { return $bat }
    }
    throw "no Gradle: unzip Gradle 8.9 to .toolchain/gradle-8.9, or pass -GradleHome"
}

function Find-Sdk {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    if ($env:ANDROID_HOME -and (Test-Path $env:ANDROID_HOME)) { return $env:ANDROID_HOME }
    $guess = Join-Path $env:LOCALAPPDATA "Android\Sdk"
    if (Test-Path $guess) { return $guess }
    throw "no Android SDK: set ANDROID_HOME or pass -SdkRoot"
}

$jdkPath = Find-Jdk -Explicit $JdkHome
$gradleExplicit = ""
if ($GradleHome) { $gradleExplicit = Join-Path $GradleHome "bin\gradle.bat" }
$gradleBat = Find-Gradle -Explicit $gradleExplicit
$sdkPath = Find-Sdk -Explicit $SdkRoot

$env:JAVA_HOME = $jdkPath
$env:ANDROID_HOME = $sdkPath
$env:ANDROID_SDK_ROOT = $sdkPath

Write-Host "[android] JDK    = $jdkPath"
Write-Host "[android] SDK    = $sdkPath"
Write-Host "[android] gradle = $gradleBat"

# local.properties：Gradle 需要知道 SDK 位置（不进版本库）
$localProps = Join-Path $here "local.properties"
("sdk.dir=" + ($sdkPath -replace "\\", "\\")) | Set-Content -Path $localProps -Encoding ASCII
Write-Host "[android] wrote local.properties"

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here "sync_python.ps1") -RepoRoot $repo
if ($LASTEXITCODE -ne 0) { throw "python sync failed" }

$task = "assembleRelease"
if ($DebugBuild) { $task = "assembleDebug" }

Push-Location $here
try {
    & $gradleBat --no-daemon --console=plain $task
    if ($LASTEXITCODE -ne 0) { throw "gradle failed (exit=$LASTEXITCODE)" }
} finally {
    Pop-Location
}

$apkDir = "app\build\outputs\apk\release"
if ($DebugBuild) { $apkDir = "app\build\outputs\apk\debug" }
$apk = Get-ChildItem (Join-Path $here $apkDir) -Filter *.apk -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $apk) { throw "APK not found in $apkDir" }

$outDir = Join-Path $repo "dist"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$target = Join-Path $outDir "MaterialStudio-android-1.0.0.apk"
Copy-Item $apk.FullName $target -Force
Write-Host ("[android] built: {0} ({1:N1} MB)" -f $target, ((Get-Item $target).Length / 1MB))
