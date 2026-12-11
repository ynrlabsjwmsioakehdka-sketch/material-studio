@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================
echo   Douyin Local Downloader - build
echo ========================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python was not found. Install Python first.
    pause
    exit /b 1
)

echo [1/3] Installing dependencies...
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Dependency installation failed.
    pause
    exit /b 1
)

echo.
echo [2/3] Building executable...
python -m PyInstaller --clean --noconfirm DouyinDownloader.spec
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    pause
    exit /b 1
)

echo.
if exist "dist\DouyinDownloader.exe" (
    echo [3/3] Build complete.
    echo Output: dist\DouyinDownloader.exe
    explorer dist
) else (
    echo [ERROR] Build output was not found.
)

echo.
pause
