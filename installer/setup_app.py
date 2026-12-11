"""万象素材台 Material Studio —— Windows 安装器（单文件自解压安装程序）。

为什么不用 Inno Setup / NSIS：本机都没有安装（iscc、makensis 均不在 PATH），
而 IExpress 在这个尺寸的负载上会卡在隐藏对话框；所以用已经可用的 PyInstaller
自己产一个安装器，行为完全可控。

打包方式（见 build_installer.ps1）：
    pyinstaller --onefile --windowed --name MaterialStudio-Setup \
        --add-data "dist\\DouyinDownloader.exe;payload" \
        --add-data "dist\\installer\\README.txt;payload" installer\\setup_app.py

运行时把 `payload/DouyinDownloader.exe` 复制到
    %LOCALAPPDATA%\\MaterialStudio\\app\\DouyinDownloader.exe
并创建桌面 / 开始菜单快捷方式，最后可选直接启动。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

APP_NAME = "Material Studio"
APP_NAME_CN = "万象素材台"
EXE_NAME = "DouyinDownloader.exe"
VERSION = "1.0.0"

BG = "#f7f4ef"
FG = "#1f1c19"
ACCENT = "#b4593a"


def payload_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "payload"
    return Path(__file__).resolve().parent.parent / "dist"


def install_root() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "MaterialStudio"


def download_root() -> Path:
    return Path(os.environ.get("USERPROFILE") or str(Path.home())) / "DouyinDownloader"


def ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def create_shortcuts(exe: Path) -> list[str]:
    """桌面 + 开始菜单快捷方式；失败不致命。"""
    desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    programs = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    targets = [desktop / f"{APP_NAME_CN}.lnk", programs / APP_NAME / f"{APP_NAME_CN}.lnk"]
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$exe = {ps_quote(str(exe))}; "
        f"New-Item -ItemType Directory -Force -Path {ps_quote(str(programs / APP_NAME))} | Out-Null; "
        "foreach ($lnk in @(" + ",".join(ps_quote(str(t)) for t in targets) + ")) {"
        "  $s = $ws.CreateShortcut($lnk);"
        "  $s.TargetPath = $exe;"
        f"  $s.WorkingDirectory = {ps_quote(str(exe.parent))};"
        f"  $s.Description = {ps_quote(APP_NAME_CN + ' - 素材采集台')};"
        "  $s.Save();"
        "}; exit 0"
    )
    created: list[str] = []
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True,
            timeout=40,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        created = [str(t) for t in targets if t.exists()]
    except Exception:
        pass
    return created


def write_uninstaller(root: Path) -> Path:
    path = root / "app" / "Uninstall.cmd"
    content = "\r\n".join(
        [
            "@echo off",
            f"taskkill /IM {EXE_NAME} /F >nul 2>&1",
            f'del /F /Q "%USERPROFILE%\\Desktop\\{APP_NAME_CN}.lnk" >nul 2>&1',
            f'rmdir /S /Q "%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\{APP_NAME}" >nul 2>&1',
            f'rmdir /S /Q "%LOCALAPPDATA%\\MaterialStudio" >nul 2>&1',
            "echo Material Studio has been removed.",
            "pause",
            "",
        ]
    )
    try:
        path.write_text(content, encoding="mbcs")
    except (LookupError, UnicodeEncodeError):
        path.write_text(content, encoding="utf-8")
    return path


class Installer(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_NAME_CN} {VERSION} 安装")
        self.configure(bg=BG)
        self.geometry("560x330")
        self.resizable(False, False)

        pad = {"padx": 28}
        tk.Label(self, text=f"{APP_NAME_CN}", font=("Microsoft YaHei UI", 17, "bold"), bg=BG, fg=FG).pack(
            anchor="w", pady=(26, 2), **pad
        )
        tk.Label(
            self,
            text=f"{APP_NAME} {VERSION} · 六大平台素材采集台",
            font=("Microsoft YaHei UI", 9),
            bg=BG,
            fg="#7a736c",
        ).pack(anchor="w", **pad)

        self.dest_var = tk.StringVar(value=str(install_root() / "app"))
        box = tk.Frame(self, bg=BG)
        box.pack(fill="x", pady=(20, 6), **pad)
        tk.Label(box, text="安装位置", font=("Microsoft YaHei UI", 9), bg=BG, fg=FG).pack(anchor="w")
        row = tk.Frame(box, bg=BG)
        row.pack(fill="x", pady=(4, 0))
        entry = tk.Entry(row, textvariable=self.dest_var, font=("Consolas", 9), relief="flat", bd=6)
        entry.pack(side="left", fill="x", expand=True)
        tk.Button(
            row, text="更改…", relief="flat", bg="#e7e1d8", fg=FG, font=("Microsoft YaHei UI", 8),
            command=self.choose_dir, cursor="hand2",
        ).pack(side="left", padx=(8, 0))

        self.run_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            self, text="安装完成后立即启动", variable=self.run_var, bg=BG, fg=FG,
            activebackground=BG, font=("Microsoft YaHei UI", 9), cursor="hand2",
        ).pack(anchor="w", pady=(8, 0), **pad)

        self.progress = ttk.Progressbar(self, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(18, 6), **pad)
        self.status = tk.Label(self, text="准备就绪", font=("Microsoft YaHei UI", 8), bg=BG, fg="#7a736c")
        self.status.pack(anchor="w", **pad)

        self.install_btn = tk.Button(
            self, text="开始安装", relief="flat", bg=ACCENT, fg="white",
            font=("Microsoft YaHei UI", 10, "bold"), cursor="hand2", command=self.start_install,
        )
        self.install_btn.pack(fill="x", pady=(16, 22), **pad)

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._busy = False
        self._installed_exe: Path | None = None

    def choose_dir(self) -> None:
        from tkinter import filedialog

        chosen = filedialog.askdirectory(initialdir=str(Path(self.dest_var.get()).parent))
        if chosen:
            self.dest_var.set(str(Path(chosen) / "app"))

    def on_close(self) -> None:
        if self._busy:
            if not messagebox.askyesno(APP_NAME_CN, "安装正在进行，确定要退出吗？"):
                return
        self.destroy()

    def start_install(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.install_btn.configure(state="disabled", text="安装中…")
        threading.Thread(target=self._install, daemon=True).start()

    def _set(self, text: str, value: int | None = None) -> None:
        def apply() -> None:
            self.status.configure(text=text)
            if value is not None:
                self.progress["value"] = value

        self.after(0, apply)

    def _install(self) -> None:
        try:
            info = perform_install(Path(self.dest_var.get()), self._set)
            self._installed_exe = Path(info["exe"])
            self.after(0, lambda: self._finish(Path(info["exe"]), info["shortcuts"]))
        except Exception as exc:  # noqa: BLE001 - 安装器必须给出可读错误
            self.after(0, lambda: self._failed(exc))

    def _finish(self, exe: Path, links: list[str]) -> None:
        self._busy = False
        self.install_btn.configure(state="normal", text="关闭")
        self.install_btn.configure(command=self.destroy)
        extra = f"\n快捷方式：{len(links)} 个" if links else "\n（快捷方式创建失败，可直接运行安装目录下的 exe）"
        messagebox.showinfo(
            APP_NAME_CN,
            f"安装完成。\n\n程序位置：{exe}\n素材默认目录：{download_root()}{extra}",
        )
        if self.run_var.get():
            try:
                subprocess.Popen([str(exe)], cwd=str(exe.parent), close_fds=True)
            except Exception:
                pass
            time.sleep(0.5)
            self.destroy()

    def _failed(self, exc: Exception) -> None:
        self._busy = False
        self.install_btn.configure(state="normal", text="重试")
        self.progress["value"] = 0
        self.status.configure(text="安装失败")
        messagebox.showerror(APP_NAME_CN, f"安装失败：\n{exc}")


def perform_install(dest_dir: Path, report=None) -> dict:
    """实际的安装动作；GUI 与自检模式共用。"""
    def note(text: str, value: int | None = None) -> None:
        if report:
            report(text, value)

    src_dir = payload_dir()
    src_exe = src_dir / EXE_NAME
    if not src_exe.exists():
        raise FileNotFoundError(f"安装包内缺少 {EXE_NAME}：{src_exe}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_exe = dest_dir / EXE_NAME

    total = src_exe.stat().st_size
    copied = 0
    note("正在复制主程序…", 0)
    with open(src_exe, "rb") as fin, open(dest_exe, "wb") as fout:
        while True:
            chunk = fin.read(1 << 20)
            if not chunk:
                break
            fout.write(chunk)
            copied += len(chunk)
            note(f"正在复制主程序… {copied // (1 << 20)} / {total // (1 << 20)} MB", int(copied * 92 / max(total, 1)))

    readme = src_dir / "README.txt"
    if readme.exists():
        shutil.copy2(readme, dest_dir / "README.txt")

    note("正在创建卸载程序…", 94)
    uninstaller = write_uninstaller(dest_dir.parent)

    note("正在创建快捷方式…", 96)
    links = create_shortcuts(dest_exe)

    download_root().mkdir(parents=True, exist_ok=True)
    note("安装完成", 100)
    return {"exe": str(dest_exe), "uninstaller": str(uninstaller), "shortcuts": links}


def main() -> int:
    if os.environ.get("MATERIAL_STUDIO_SETUP_SELFTEST"):
        target = Path(os.environ.get("MATERIAL_STUDIO_SETUP_TARGET") or (install_root() / "app"))
        log: list[str] = []

        def report(text: str, value: int | None = None) -> None:
            log.append(f"{value}% {text}" if value is not None else text)

        info = perform_install(target, report)
        payload = {"ok": True, "target": str(target), "info": info, "log": log}
        out = Path(os.environ.get("MATERIAL_STUDIO_SETUP_SELFTEST"))
        if out.suffix == "":
            out = out.with_suffix(".json")
        out.write_text(__import__("json").dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0
    app = Installer()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
