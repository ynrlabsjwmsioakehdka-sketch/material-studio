"""公众号 / 图文贴的多资产归档规范（离线文章包）。

一次采集的产物目录（公众号为例）::

    <root>/微信公众号/<标题>_<id8>/
        article.md          # YAML front-matter + 正文，图片引用相对路径
        index.html          # 离线可读版（无 CDN、无 JS）
        manifest.json       # 机器可读清单（含每个文件的类型/水印状态）
        assets/04_图_01.jpg # 正文图片（编号与出现顺序一致）
        audio/01_音频_01.m4a
        video/01_视频_01.mp4
        00_封面.jpg

约定
----
* ``markdown`` 里的图片占位符（适配器给的 ``placeholder``）由 ``image_map``
  替换成相对路径，保证 md 在本地能直接渲染。
* 所有相对路径用 ``/``，manifest 里不出现绝对路径 —— 文章包可以整个搬走。
* 写入采用「先写临时文件再改名」，避免下载中断留下半截 md。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..contract import AssetKind, MediaAsset, ParsedMediaBundle, SCHEMA_VERSION
from .naming import (
    DEFAULT_NAME_TEMPLATE,
    asset_target_path,
    kind_label,
    safe_component,
    safe_filename,
)

ARTICLE_NAME = "article.md"
HTML_NAME = "index.html"
MANIFEST_NAME = "manifest.json"
COVER_NAME = "00_封面"

_SUBDIRS = {
    AssetKind.IMAGE: "assets",
    AssetKind.LIVE_PHOTO: "assets",
    AssetKind.AUDIO: "audio",
    AssetKind.VIDEO: "video",
    AssetKind.COVER: "",
}


@dataclass(slots=True)
class PackageResult:
    root: Path
    markdown: Path | None = None
    html: Path | None = None
    manifest: Path | None = None
    files: list[str] = field(default_factory=list)
    image_map: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "markdown": str(self.markdown) if self.markdown else None,
            "html": str(self.html) if self.html else None,
            "manifest": str(self.manifest) if self.manifest else None,
            "files": list(self.files),
            "image_map": dict(self.image_map),
        }


def ensure_tree(root: Path | str) -> dict[str, Path]:
    base = Path(root)
    tree = {name or "root": base / name if name else base for name in set(_SUBDIRS.values())}
    for path in tree.values():
        path.mkdir(parents=True, exist_ok=True)
    return tree


def subdir_for(asset: MediaAsset) -> str:
    return _SUBDIRS.get(asset.kind, "assets")


def plan_files(
    bundle: ParsedMediaBundle,
    root: Path | str,
    *,
    template: str | None = None,
) -> dict[int, Path]:
    """为每个资产分配确定性的落盘路径（下载器与归档共用同一套编号）。"""

    base = Path(root)
    plan: dict[int, Path] = {}
    counters: dict[str, int] = {}
    for asset in bundle.assets:
        subdir = subdir_for(asset)
        folder = base / subdir if subdir else base
        label = kind_label(asset.kind)
        counters[label] = counters.get(label, 0) + 1
        if asset.kind is AssetKind.COVER:
            path = asset_target_path(folder, asset, sequence=0, template="{index:02d}_封面", kind_label=label)
            path = path.with_name(f"{COVER_NAME}{path.suffix}")
        else:
            path = asset_target_path(
                folder,
                asset,
                sequence=counters[label],
                template=template or DEFAULT_NAME_TEMPLATE,
                kind_label=label,
            )
        plan[asset.index] = path
    return plan


def relative(root: Path | str, path: Path | str) -> str:
    try:
        return str(Path(path).relative_to(Path(root))).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------
def _yaml_value(value: Any) -> str:
    text = str(value or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{text}"'


def front_matter(bundle: ParsedMediaBundle, *, now: datetime | None = None) -> str:
    stamp = (now or datetime.now(timezone.utc)).astimezone().isoformat(timespec="seconds")
    lines = [
        "---",
        f"title: {_yaml_value(bundle.title)}",
        f"platform: {_yaml_value(bundle.platform.value)}",
        f"platform_label: {_yaml_value(bundle.platform.label)}",
        f"author: {_yaml_value(bundle.author)}",
        f"work_id: {_yaml_value(bundle.work_id)}",
        f"source_url: {_yaml_value(bundle.source_url)}",
        f"canonical_url: {_yaml_value(bundle.canonical_url)}",
        f"engine: {_yaml_value(bundle.engine)}",
        f"assets: {len(bundle.assets)}",
        f"saved_at: {_yaml_value(stamp)}",
        "---",
        "",
    ]
    if bundle.archive and bundle.archive.published_at:
        lines.insert(8, f"published_at: {_yaml_value(bundle.archive.published_at)}")
    return "\n".join(lines)


def apply_image_map(markdown: str, image_map: Mapping[str, str]) -> str:
    text = markdown or ""
    for placeholder, path in sorted(image_map.items(), key=lambda item: -len(item[0])):
        if not placeholder:
            continue
        text = text.replace(placeholder, path)
    return text


def render_markdown(bundle: ParsedMediaBundle, *, image_map: Mapping[str, str] | None = None,
                    now: datetime | None = None) -> str:
    body = ""
    if bundle.archive is not None:
        body = apply_image_map(bundle.archive.markdown or "", image_map or {})
    if not body.strip():
        body = _fallback_body(bundle)
    return f"{front_matter(bundle, now=now)}\n{body.strip()}\n"


def _fallback_body(bundle: ParsedMediaBundle) -> str:
    rows = [f"# {bundle.title}", ""]
    if bundle.author:
        rows.append(f"- 作者：{bundle.author}")
    if bundle.source_url:
        rows.append(f"- 原链接：{bundle.source_url}")
    rows.append("")
    for asset in bundle.assets:
        label = kind_label(asset.kind)
        target = asset.extras.get("relative_path") or asset.extras.get("filename") or asset.url
        rows.append(f"![{label} {asset.index}]({target})" if asset.kind in (AssetKind.IMAGE, AssetKind.COVER) else f"- {label} {asset.index}: {target}")
    return "\n".join(rows)


_HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ margin: 0 auto; max-width: 720px; padding: 32px 20px 80px;
  font: 16px/1.75 -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; }}
h1 {{ font-size: 26px; line-height: 1.35; margin: 0 0 8px; }}
.meta {{ color: #888; font-size: 13px; margin-bottom: 28px; }}
.meta a {{ color: inherit; }}
img, video {{ max-width: 100%; border-radius: 10px; display: block; margin: 18px auto; }}
audio {{ width: 100%; margin: 12px 0; }}
figure {{ margin: 18px 0; }}
figcaption {{ color: #888; font-size: 12px; text-align: center; }}
blockquote {{ margin: 16px 0; padding: 8px 16px; border-left: 3px solid #ddd; color: #666; }}
</style>
</head>
<body>
<h1>{title}</h1>
<div class="meta">{meta}</div>
{body}
</body>
</html>
"""


def render_html(bundle: ParsedMediaBundle, markdown: str, *, image_map: Mapping[str, str] | None = None) -> str:
    body = apply_image_map(bundle.archive.markdown if bundle.archive else "", image_map or {})
    if not body.strip():
        body = _simple_html(bundle)
    else:
        try:
            import markdown as markdown_lib  # noqa: PLC0415

            body = markdown_lib.markdown(body, extensions=["extra", "sane_lists"])
        except Exception:  # noqa: BLE001 - 没有 markdown 库也要能出包
            body = _simple_html(bundle)
    meta_bits = []
    if bundle.author:
        meta_bits.append(_escape(bundle.author))
    if bundle.source_url:
        meta_bits.append(f'<a href="{_escape(bundle.source_url)}">原文链接</a>')
    meta_bits.append(_escape(bundle.platform.label))
    return _HTML_TEMPLATE.format(
        title=_escape(bundle.title),
        meta=" · ".join(meta_bits),
        body=body,
    )


def _simple_html(bundle: ParsedMediaBundle) -> str:
    parts: list[str] = []
    for asset in bundle.assets:
        rel = asset.extras.get("relative_path") or ""
        if asset.kind in (AssetKind.IMAGE, AssetKind.COVER) and rel:
            parts.append(f'<figure><img src="{_escape(rel)}" alt="{_escape(kind_label(asset.kind))}"><figcaption>{_escape(kind_label(asset.kind))} {asset.index}</figcaption></figure>')
        elif asset.kind is AssetKind.VIDEO and rel:
            parts.append(f'<video controls preload="metadata" src="{_escape(rel)}"></video>')
        elif asset.kind is AssetKind.AUDIO and rel:
            parts.append(f'<audio controls preload="none" src="{_escape(rel)}"></audio>')
    return "\n".join(parts) or "<p>（无正文）</p>"


def _escape(value: Any) -> str:
    text = str(value or "")
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------
def file_entry(asset: MediaAsset, rel_path: str) -> dict[str, Any]:
    return {
        "path": rel_path,
        "kind": asset.kind.value,
        "label": kind_label(asset.kind),
        "index": asset.index,
        "original": bool(asset.is_original),
        "watermark": asset.watermark.value,
        "allow_multiconn": bool(asset.allow_multiconn),
        "bytes_hint": asset.bytes_hint,
        "duration_ms": asset.duration_ms,
        "width": asset.width,
        "height": asset.height,
        "source_url": asset.url,
    }


def manifest_payload(
    bundle: ParsedMediaBundle,
    root: Path | str,
    *,
    files: Iterable[tuple[MediaAsset, str]] = (),
    now: datetime | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    stamp = (now or datetime.now(timezone.utc)).astimezone().isoformat(timespec="seconds")
    entries = [file_entry(asset, rel) for asset, rel in files]
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": stamp,
        "platform": bundle.platform.value,
        "platform_label": bundle.platform.label,
        "content_kind": bundle.content_kind.value,
        "work_id": bundle.work_id,
        "title": bundle.title,
        "author": bundle.author,
        "source_url": bundle.source_url,
        "canonical_url": bundle.canonical_url,
        "engine": bundle.engine,
        "degraded": bundle.degraded,
        "download_label": bundle.download_label,
        "root": ".",
        "files": entries,
        "warnings": list(bundle.warnings),
        "extras": dict(bundle.extras),
    }
    if bundle.archive is not None:
        payload["article"] = {
            "markdown": ARTICLE_NAME,
            "html": HTML_NAME,
            "title": bundle.archive.title or bundle.title,
            "author": bundle.archive.author or bundle.author,
            "published_at": bundle.archive.published_at,
            "assets_dir": bundle.archive.assets_dir,
        }
    payload.update(dict(extra or {}))
    return payload


def _atomic_write(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(handle, "w", encoding=encoding, newline="\n") as stream:
            stream.write(text)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            try:
                os.unlink(temp)
            except OSError:
                pass
    return path


def write_article_package(
    bundle: ParsedMediaBundle,
    root: Path | str,
    *,
    image_map: Mapping[str, str] | None = None,
    files: Iterable[tuple[MediaAsset, str]] = (),
    write_html: bool = True,
    now: datetime | None = None,
    extra: Mapping[str, Any] | None = None,
) -> PackageResult:
    base = Path(root)
    ensure_tree(base)
    mapping = dict(image_map or {})
    markdown_text = render_markdown(bundle, image_map=mapping, now=now)
    result = PackageResult(root=base, image_map=mapping)

    result.markdown = _atomic_write(base / ARTICLE_NAME, markdown_text)
    result.files.append(ARTICLE_NAME)
    if write_html:
        result.html = _atomic_write(base / HTML_NAME, render_html(bundle, markdown_text, image_map=mapping))
        result.files.append(HTML_NAME)

    payload = manifest_payload(bundle, base, files=files, now=now, extra=extra)
    result.manifest = _atomic_write(
        base / MANIFEST_NAME, json.dumps(payload, ensure_ascii=False, indent=2)
    )
    result.files.append(MANIFEST_NAME)

    if bundle.archive is not None and bundle.archive.keep_raw_html and bundle.archive.html:
        _atomic_write(base / "article.raw.html", bundle.archive.html)
        result.files.append("article.raw.html")
    return result


def package_only_text(bundle: ParsedMediaBundle) -> bool:
    """只有正文、没有媒体时，卡片只给「保存文章包」一个动作。"""

    return bool(bundle.archive and bundle.archive.markdown) and not bundle.assets


def sanitize_article_title(title: str) -> str:
    return safe_component(title or "未命名文章", fallback="未命名文章")


__all__ = [
    "ARTICLE_NAME",
    "HTML_NAME",
    "MANIFEST_NAME",
    "COVER_NAME",
    "PackageResult",
    "ensure_tree",
    "subdir_for",
    "plan_files",
    "relative",
    "front_matter",
    "apply_image_map",
    "render_markdown",
    "render_html",
    "file_entry",
    "manifest_payload",
    "write_article_package",
    "package_only_text",
    "sanitize_article_title",
    "safe_filename",
]
