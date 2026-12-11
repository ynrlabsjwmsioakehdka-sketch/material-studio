# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_data_files, collect_submodules


yt_dlp_datas = collect_data_files("yt_dlp")
ffmpeg_datas = collect_data_files("imageio_ffmpeg")
playwright_datas = collect_data_files("playwright")

# 万象素材台与平台适配器：包内模块较多且部分为延迟导入，直接全量收集
material_hidden = collect_submodules("app.material_studio") + collect_submodules("platform_adapters")

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[("web", "web"), ("THIRD_PARTY_NOTICES.md", "."), ("docs/licenses", "docs/licenses"), *yt_dlp_datas, *ffmpeg_datas, *playwright_datas],
    hiddenimports=[
        "flask",
        "werkzeug",
        "jinja2",
        "click",
        "cv2",
        "PIL",
        "requests",
        "bs4",
        "soupsieve",
        "markdownify",
        "six",
        "imageio_ffmpeg",
        "tkinter",
        "_tkinter",
        "yt_dlp",
        "playwright",
        "playwright.sync_api",
        "greenlet",
        "pyee",
        # 万象素材台：路由/契约/引擎/后处理（main.py 里 try-import，显式列出避免漏包）
        *material_hidden,
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PyQt6",
        "PySide6",
        "matplotlib",
        "IPython",
        "pytest",
        "jedi",
        "notebook",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="DouyinDownloader",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
