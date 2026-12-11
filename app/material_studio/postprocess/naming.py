"""Unified material directory + naming rules.

Naming is a product feature, not an implementation detail: the collector, the
history list and the "open folder" button all rely on a stable, readable and
Windows-legal layout.

    <根目录>/<平台>/<标题>_<作品ID前8位>/
        01_封面.jpg
        02_图_01.jpg
        video_01.mp4
        audio_01.m4a
        article.md
        manifest.json

Rules
-----
* Every component is sanitised for Windows/macOS/Linux and for the ZIP writer.
* Titles are truncated by *display width*, keeping the extension intact.
* ``ensure_writable`` actually writes a probe file, so cloud-synced or
  read-only folders are caught before a 300 MB download starts.
"""

from __future__ import annotations

import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from ..contract import AssetKind, ParsedMediaBundle, Platform

INVALID_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t\x00-\x1f]')
MULTI_SPACE = re.compile(r"\s+")
SEPARATORS = re.compile(r"[_\-\s]{2,}")

RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

#: Windows MAX_PATH is 260; keep headroom for the longest asset suffix.
MAX_PATH = 240
MAX_COMPONENT = 96

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".avif", ".gif"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".ts"}
AUDIO_EXTS = {".m4a", ".mp3", ".aac", ".wav", ".ogg", ".flac"}

DEFAULT_NAME_TEMPLATE = "{index:02d}_{kind}_{title}"


def display_width(value: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in value)


def truncate_width(value: str, limit: int = MAX_COMPONENT) -> str:
    if display_width(value) <= limit:
        return value
    budget = 0
    out: list[str] = []
    for char in value:
        width = 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        if budget + width > max(limit - 1, 1):
            break
        out.append(char)
        budget += width
    return "".join(out).rstrip(" ._-")


def safe_filename(value: Any, fallback: str = "download", limit: int = MAX_COMPONENT) -> str:
    """Sanitise one path component (compatible with ``core.files.safe_filename``)."""

    text = unicodedata.normalize("NFC", str(value or "")).strip()
    text = INVALID_CHARS.sub("_", text)
    text = MULTI_SPACE.sub(" ", text).strip(" .")
    if not text:
        text = fallback
    stem, dot, ext = text.rpartition(".")
    if dot and stem and len(ext) <= 6 and not INVALID_CHARS.search(ext):
        text = f"{truncate_width(stem, max(limit - len(ext) - 1, 8))}.{ext}"
    else:
        text = truncate_width(text, limit)
    if text.split(".", 1)[0].upper() in RESERVED_NAMES:
        text = f"_{text}"
    return text or fallback


def safe_component(value: Any, fallback: str = "未命名") -> str:
    text = safe_filename(value, fallback=fallback, limit=48)
    return text.replace(".", "_") if text.count(".") > 1 else text


def format_name(template: str, context: Mapping[str, Any], *, fallback: str = "未命名") -> str:
    """Render a name template, silently dropping unknown ``{tokens}``."""

    def _value(key: str) -> str:
        raw = context.get(key, "")
        if key == "index":
            try:
                return f"{int(raw):02d}"
            except (TypeError, ValueError):
                return "01"
        return str(raw or "")

    rendered = template
    for key in set(re.findall(r"\{(\w+)(?::[^}]*)?\}", template)):
        rendered = re.sub(r"\{" + key + r"(?::[^}]*)?\}", _value(key), rendered)
    rendered = re.sub(r"\{[^}]*\}", "", rendered)
    rendered = SEPARATORS.sub("_", rendered)
    rendered = rendered.strip(" ._-")
    return safe_filename(rendered or fallback, fallback=fallback)


def extension_for(asset: Any, default: str = ".jpg") -> str:
    """Pick the extension from filename -> url -> mime -> asset kind."""

    name = str(getattr(asset, "filename", "") or "")
    ext = os.path.splitext(name)[1].lower()
    if ext in IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS:
        return ext
    mime = str(getattr(asset, "mime", "") or "").lower()
    if mime in {"image/jpeg", "image/jpg"}:
        return ".jpg"
    if mime == "image/png":
        return ".png"
    if mime == "image/webp":
        return ".webp"
    if mime == "video/mp4":
        return ".mp4"
    if mime in {"audio/mp4", "audio/m4a"}:
        return ".m4a"
    if mime == "audio/mpeg":
        return ".mp3"
    url = str(getattr(asset, "url", "") or "").split("?", 1)[0]
    ext = os.path.splitext(url)[1].lower()
    if ext in IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS:
        return ext
    kind = getattr(asset, "kind", None)
    if kind is AssetKind.VIDEO:
        return ".mp4"
    if kind is AssetKind.AUDIO:
        return ".m4a"
    if kind is AssetKind.SUBTITLE:
        return ".srt"
    if kind is AssetKind.DANMAKU:
        return ".xml"
    return default


@dataclass(slots=True)
class DirCheck:
    path: Path
    ok: bool
    message: str = ""
    created: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "ok": self.ok,
            "message": self.message,
            "created": self.created,
        }


def ensure_writable(path: Path | str, *, create: bool = True) -> DirCheck:
    """Verify a directory is usable by writing a probe file into it."""

    target = Path(path).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    created = False
    try:
        if not target.exists():
            if not create:
                return DirCheck(target, False, "目录不存在")
            target.mkdir(parents=True, exist_ok=True)
            created = True
        if not target.is_dir():
            return DirCheck(target, False, "该路径不是文件夹")
    except OSError as exc:
        return DirCheck(target, False, f"无法创建目录：{exc}")
    probe = None
    try:
        handle, probe = tempfile.mkstemp(prefix=".ms-probe-", dir=str(target))
        os.close(handle)
        return DirCheck(target, True, "", created)
    except OSError as exc:
        return DirCheck(target, False, f"目录不可写：{exc}")
    finally:
        if probe:
            try:
                os.unlink(probe)
            except OSError:
                pass


def work_folder(bundle: ParsedMediaBundle) -> str:
    title = safe_component(bundle.title or "未命名作品", fallback="未命名作品")
    work_id = re.sub(r"[^0-9A-Za-z_-]", "", str(bundle.work_id or ""))[:8]
    stem = f"{title}_{work_id}" if work_id else title
    return truncate_width(safe_filename(stem, fallback="未命名作品"), 72)


def resolve_output_dir(
    root: str | Path,
    bundle: ParsedMediaBundle,
    *,
    by_platform: bool = True,
    by_date: bool = False,
    date: datetime | None = None,
) -> Path:
    """``<root>/<平台>/[<YYYY-MM-DD>/]<标题>_<id8>``."""

    base = Path(root or ".").expanduser()
    parts: list[Path] = [base]
    if by_platform:
        parts.append(Path(safe_component(bundle.platform.folder, fallback="未分类")))
    if by_date:
        stamp = (date or datetime.now()).strftime("%Y-%m-%d")
        parts.append(Path(stamp))
    parts.append(Path(work_folder(bundle)))
    target = parts[0]
    for part in parts[1:]:
        target = target / part
    return _shrink(target, base)


def _shrink(target: Path, base: Path) -> Path:
    if len(str(target)) <= MAX_PATH:
        return target
    folder = truncate_width(target.name, 40)
    return target.with_name(folder)


def asset_target_path(
    directory: Path | str,
    asset: Any,
    *,
    sequence: int,
    template: str | None = None,
    kind_label: str = "",
) -> Path:
    """Build ``<directory>/<NN_kind_title><ext>`` and keep total length sane."""

    folder = Path(directory)
    ext = extension_for(asset)
    stem_hint = os.path.splitext(os.path.basename(str(getattr(asset, "filename", "") or "")))[0]
    context = {
        "index": sequence,
        "kind": kind_label or getattr(getattr(asset, "kind", None), "value", "asset"),
        "title": stem_hint or "素材",
        "platform": "",
        "id": "",
    }
    name = format_name(template or DEFAULT_NAME_TEMPLATE, context, fallback=f"{sequence:02d}_素材")
    if not name.lower().endswith(ext):
        name = f"{name}{ext}"
    candidate = folder / safe_filename(name, fallback=f"{sequence:02d}_素材{ext}")
    if len(str(candidate)) > MAX_PATH:
        candidate = folder / safe_filename(f"{sequence:02d}_素材{ext}", fallback="素材")
    return candidate


def kind_label(kind: AssetKind) -> str:
    return {
        AssetKind.VIDEO: "视频",
        AssetKind.IMAGE: "图",
        AssetKind.AUDIO: "音频",
        AssetKind.COVER: "封面",
        AssetKind.SUBTITLE: "字幕",
        AssetKind.DANMAKU: "弹幕",
        AssetKind.LIVE_PHOTO: "实况",
        AssetKind.DOCUMENT: "文档",
    }.get(kind, "素材")


def platform_dir_name(platform: Platform) -> str:
    return safe_component(platform.folder, fallback="未分类")


__all__ = [
    "INVALID_CHARS",
    "RESERVED_NAMES",
    "MAX_PATH",
    "DEFAULT_NAME_TEMPLATE",
    "DirCheck",
    "display_width",
    "truncate_width",
    "safe_filename",
    "safe_component",
    "format_name",
    "extension_for",
    "ensure_writable",
    "work_folder",
    "resolve_output_dir",
    "asset_target_path",
    "kind_label",
    "platform_dir_name",
]
