"""Unified data contract shared by every engine, hook and shell.

The contract is the single place that defines what a parsed work looks like.
Both the desktop shell (PySide6) and the Android shell (Compose + Chaquopy)
consume ``ParsedMediaBundle.to_dict()`` and never touch engine internals.

Design rules
------------
* Every media asset MUST declare ``http_headers`` (at least ``Referer``) and
  ``allow_multiconn``; ``validate()`` rejects bundles that do not.
* Enums (never raw strings) are used for platform / content / asset kind so a
  typo cannot silently reach the downloader.
* ``to_dict()`` is JSON ready (enums become their values); ``from_dict()`` is
  tolerant of older payloads so the Android client can lag one release.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "1.0"
"""Bumped only on breaking changes; consumers must refuse unknown majors."""


class ContractError(ValueError):
    """Raised when a bundle would break the downloader's assumptions."""


class Platform(str, Enum):
    DOUYIN = "douyin"
    BILIBILI = "bilibili"
    DOUBAO = "doubao"
    WECHAT = "wechat"
    XIAOHONGSHU = "xiaohongshu"
    CHANNELS = "channels"
    UNKNOWN = "unknown"

    @property
    def label(self) -> str:
        return _PLATFORM_LABELS.get(self, "未知平台")

    @property
    def accent(self) -> str:
        return _PLATFORM_ACCENTS.get(self, "#111111")

    @property
    def folder(self) -> str:
        return _PLATFORM_FOLDERS.get(self, "未分类")


_PLATFORM_LABELS = {
    Platform.DOUYIN: "抖音",
    Platform.BILIBILI: "B站",
    Platform.DOUBAO: "豆包",
    Platform.WECHAT: "公众号",
    Platform.XIAOHONGSHU: "小红书",
    Platform.CHANNELS: "视频号",
    Platform.UNKNOWN: "未知平台",
}

_PLATFORM_ACCENTS = {
    Platform.DOUYIN: "#FF2C55",
    Platform.BILIBILI: "#FB7299",
    Platform.DOUBAO: "#2F6BFF",
    Platform.WECHAT: "#07C160",
    Platform.XIAOHONGSHU: "#FF2442",
    Platform.CHANNELS: "#ED9C20",
}

_PLATFORM_FOLDERS = {
    Platform.DOUYIN: "抖音",
    Platform.BILIBILI: "哔哩哔哩",
    Platform.DOUBAO: "豆包",
    Platform.WECHAT: "微信公众号",
    Platform.XIAOHONGSHU: "小红书",
    Platform.CHANNELS: "视频号",
    Platform.UNKNOWN: "未分类",
}


class ContentKind(str, Enum):
    VIDEO = "video"
    NOTE = "note"
    ARTICLE = "article"
    MIXED = "mixed"
    COLLECTION = "collection"
    UNKNOWN = "unknown"


class AssetKind(str, Enum):
    VIDEO = "video"
    IMAGE = "image"
    AUDIO = "audio"
    COVER = "cover"
    SUBTITLE = "subtitle"
    DANMAKU = "danmaku"
    LIVE_PHOTO = "live_photo"
    DOCUMENT = "document"
    UNKNOWN = "unknown"


class WatermarkStatus(str, Enum):
    ORIGINAL = "original"
    FALLBACK_APPLIED = "fallback_applied"
    FALLBACK_FAILED = "fallback_failed"
    SKIPPED = "skipped"
    ERROR = "error"


class Reason(str, Enum):
    """Stable reason codes shared by logs, telemetry and UI copy."""

    NO_URL = "E_NO_URL"
    UNSUPPORTED = "E_UNSUPPORTED"
    LINK_INVALID = "E_LINK_INVALID"
    AUTH_REQUIRED = "E_AUTH_REQUIRED"
    CAPTCHA = "E_CAPTCHA"
    CDN_403 = "E_CDN_403"
    URL_EXPIRED = "E_URL_EXPIRED"
    RANGE_UNSUPPORTED = "E_RANGE_UNSUPPORTED"
    PARTIAL = "E_PARTIAL"
    DRM = "E_DRM"
    DECODE = "E_DECODE"
    EMPTY = "E_EMPTY"
    TIMEOUT = "E_TIMEOUT"
    RATE_LIMIT = "E_RATE_LIMIT"
    PROXY_PORT = "E_PROXY_PORT"
    WM_FAILED = "E_WM_FAILED"
    DIR_NOT_WRITABLE = "E_DIR_NOT_WRITABLE"
    BROWSER_BUSY = "E_BROWSER_BUSY"
    CONTRACT = "E_CONTRACT"


REASON_MESSAGES: dict[str, str] = {
    Reason.NO_URL.value: "没识别到可用链接，请粘贴完整分享文案",
    Reason.UNSUPPORTED.value: "暂不支持该平台",
    Reason.LINK_INVALID.value: "作品不存在或已删除",
    Reason.AUTH_REQUIRED.value: "需要登录后访问",
    Reason.CAPTCHA.value: "触发验证，请在窗口内完成",
    Reason.CDN_403.value: "素材地址被拒绝",
    Reason.URL_EXPIRED.value: "链接已过期",
    Reason.RANGE_UNSUPPORTED.value: "该 CDN 不支持分段",
    Reason.PARTIAL.value: "下载不完整",
    Reason.DRM.value: "受版权保护，无法获取",
    Reason.DECODE.value: "缺少解密信息",
    Reason.EMPTY.value: "没找到可下载内容",
    Reason.TIMEOUT.value: "网络超时",
    Reason.RATE_LIMIT.value: "请求过于频繁",
    Reason.PROXY_PORT.value: "采集端口被占用",
    Reason.WM_FAILED.value: "去水印失败，已保留原图",
    Reason.DIR_NOT_WRITABLE.value: "保存目录不可写",
    Reason.BROWSER_BUSY.value: "浏览器正被其它任务占用",
    Reason.CONTRACT.value: "解析结果不完整",
}


def reason_text(code: str | None) -> str:
    if not code:
        return ""
    return REASON_MESSAGES.get(code, code)


@dataclass(slots=True)
class MediaAsset:
    index: int
    kind: AssetKind
    url: str
    filename: str
    backup_urls: list[str] = field(default_factory=list)
    preview_url: str | None = None
    mime: str | None = None
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    bytes_hint: int | None = None
    is_original: bool = False
    watermark: WatermarkStatus = WatermarkStatus.SKIPPED
    http_headers: dict[str, str] = field(default_factory=dict)
    allow_multiconn: bool = False
    decode_key: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    # -- helpers ---------------------------------------------------------
    def header(self, name: str, default: str = "") -> str:
        for key, value in self.http_headers.items():
            if key.lower() == name.lower():
                return str(value)
        return default

    def all_urls(self) -> list[str]:
        return [url for url in dict.fromkeys([self.url, *self.backup_urls]) if url]

    def validate(self) -> None:
        if not str(self.url or "").lower().startswith(("http://", "https://")):
            raise ContractError(f"asset[{self.index}].url 非法: {self.url!r}")
        if not str(self.filename or "").strip():
            raise ContractError(f"asset[{self.index}].filename 缺失")
        if self.kind in (AssetKind.VIDEO, AssetKind.IMAGE, AssetKind.LIVE_PHOTO):
            if not self.header("Referer"):
                raise ContractError(
                    f"asset[{self.index}] 缺少 Referer，CDN 防盗链会直接 403"
                )
            if not self.header("User-Agent"):
                raise ContractError(f"asset[{self.index}] 缺少 User-Agent")

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "kind": self.kind.value,
            "url": self.url,
            "filename": self.filename,
            "backup_urls": list(self.backup_urls),
            "preview_url": self.preview_url,
            "mime": self.mime,
            "width": self.width,
            "height": self.height,
            "duration_ms": self.duration_ms,
            "bytes_hint": self.bytes_hint,
            "is_original": self.is_original,
            "watermark": self.watermark.value,
            "http_headers": dict(self.http_headers),
            "allow_multiconn": self.allow_multiconn,
            "decode_key": self.decode_key,
            "extras": dict(self.extras),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any], fallback_index: int = 1) -> "MediaAsset":
        payload = dict(payload or {})
        return cls(
            index=int(payload.get("index") or fallback_index),
            kind=_enum(AssetKind, payload.get("kind"), AssetKind.UNKNOWN),
            url=str(payload.get("url") or ""),
            filename=str(payload.get("filename") or ""),
            backup_urls=[str(u) for u in payload.get("backup_urls") or []],
            preview_url=_none(payload.get("preview_url")),
            mime=_none(payload.get("mime")),
            width=_int_or_none(payload.get("width")),
            height=_int_or_none(payload.get("height")),
            duration_ms=_int_or_none(payload.get("duration_ms")),
            bytes_hint=_int_or_none(payload.get("bytes_hint")),
            is_original=bool(payload.get("is_original")),
            watermark=_enum(
                WatermarkStatus, payload.get("watermark"), WatermarkStatus.SKIPPED
            ),
            http_headers={
                str(k): str(v)
                for k, v in (payload.get("http_headers") or {}).items()
                if v is not None
            },
            allow_multiconn=bool(payload.get("allow_multiconn")),
            decode_key=_none(payload.get("decode_key")),
            extras=dict(payload.get("extras") or {}),
        )


@dataclass(slots=True)
class ArticleArchive:
    markdown: str = ""
    html: str | None = None
    cover_url: str | None = None
    published_at: str | None = None
    assets_dir: str = "assets"
    audio_dir: str = "audio"
    video_dir: str = "video"
    keep_raw_html: bool = False
    title: str = ""
    author: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "markdown": self.markdown,
            "html": self.html,
            "cover_url": self.cover_url,
            "published_at": self.published_at,
            "assets_dir": self.assets_dir,
            "audio_dir": self.audio_dir,
            "video_dir": self.video_dir,
            "keep_raw_html": self.keep_raw_html,
            "title": self.title,
            "author": self.author,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> "ArticleArchive | None":
        if not payload:
            return None
        payload = dict(payload)
        return cls(
            markdown=str(payload.get("markdown") or ""),
            html=_none(payload.get("html")),
            cover_url=_none(payload.get("cover_url")),
            published_at=_none(payload.get("published_at")),
            assets_dir=str(payload.get("assets_dir") or "assets"),
            audio_dir=str(payload.get("audio_dir") or "audio"),
            video_dir=str(payload.get("video_dir") or "video"),
            keep_raw_html=bool(payload.get("keep_raw_html")),
            title=str(payload.get("title") or ""),
            author=str(payload.get("author") or ""),
        )


@dataclass(slots=True)
class EngineRecord:
    engine: str
    outcome: str
    code: str | None = None
    ms: int = 0
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "outcome": self.outcome,
            "code": self.code,
            "ms": self.ms,
            "detail": self.detail,
        }


@dataclass(slots=True)
class ParsedMediaBundle:
    platform: Platform
    content_kind: ContentKind
    work_id: str
    title: str
    author: str = ""
    cover: str | None = None
    source_url: str = ""
    canonical_url: str = ""
    assets: list[MediaAsset] = field(default_factory=list)
    archive: ArticleArchive | None = None
    warnings: list[str] = field(default_factory=list)
    engine: str = ""
    degraded: bool = False
    engine_history: list[dict[str, Any]] = field(default_factory=list)
    download_label: str = "下载全部素材"
    source_urls: list[str] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)
    schema_version: str = SCHEMA_VERSION

    # -- derived views ---------------------------------------------------
    def assets_of(self, *kinds: AssetKind) -> list[MediaAsset]:
        wanted = set(kinds)
        return [asset for asset in self.assets if asset.kind in wanted]

    def image_assets(self) -> list[MediaAsset]:
        return self.assets_of(AssetKind.IMAGE, AssetKind.LIVE_PHOTO)

    def video_assets(self) -> list[MediaAsset]:
        return self.assets_of(AssetKind.VIDEO)

    def audio_assets(self) -> list[MediaAsset]:
        return self.assets_of(AssetKind.AUDIO)

    def total_bytes_hint(self) -> int:
        return sum(int(asset.bytes_hint or 0) for asset in self.assets)

    def floor_key(self) -> str:
        """Dedupe key used by the collector and history list."""

        return f"{self.platform.value}:{self.work_id or self.canonical_url or self.source_url}"

    # -- contract --------------------------------------------------------
    def validate(self, *, require_assets: bool = True) -> None:
        if not isinstance(self.platform, Platform):
            raise ContractError("platform 必须是 Platform 枚举")
        if not isinstance(self.content_kind, ContentKind):
            raise ContractError("content_kind 必须是 ContentKind 枚举")
        if self.platform is Platform.UNKNOWN and not self.extras.get("direct_media"):
            raise ContractError("platform 不能是 unknown（媒体直链除外）")
        if not str(self.work_id or "").strip():
            raise ContractError("work_id 缺失（去重键不可为空）")
        if not str(self.source_url or "").strip():
            raise ContractError("source_url 缺失")
        if require_assets and not self.assets:
            if not (self.archive and self.archive.markdown.strip()):
                raise ContractError(f"{self.platform.value} 解析结果没有任何资产")
        seen: set[int] = set()
        for asset in self.assets:
            if asset.index in seen:
                raise ContractError(f"asset index 重复: {asset.index}")
            seen.add(asset.index)
            asset.validate()
        if self.schema_version.split(".", 1)[0] != SCHEMA_VERSION.split(".", 1)[0]:
            raise ContractError(f"schema 主版本不兼容: {self.schema_version}")

    # -- serialisation ---------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "platform": self.platform.value,
            "platform_label": self.platform.label,
            "accent": self.platform.accent,
            "content_kind": self.content_kind.value,
            "work_id": self.work_id,
            "title": self.title,
            "author": self.author,
            "cover": self.cover,
            "source_url": self.source_url,
            "canonical_url": self.canonical_url,
            "download_label": self.download_label,
            "engine": self.engine,
            "degraded": self.degraded,
            "engine_history": [dict(record) for record in self.engine_history],
            "assets": [asset.to_dict() for asset in self.assets],
            "archive": self.archive.to_dict() if self.archive else None,
            "warnings": list(self.warnings),
            "source_urls": list(self.source_urls),
            "extras": dict(self.extras),
            "total_bytes_hint": self.total_bytes_hint(),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ParsedMediaBundle":
        payload = dict(payload or {})
        assets = [
            MediaAsset.from_dict(item, fallback_index=position)
            for position, item in enumerate(payload.get("assets") or [], start=1)
        ]
        return cls(
            platform=_enum(Platform, payload.get("platform"), Platform.UNKNOWN),
            content_kind=_enum(
                ContentKind, payload.get("content_kind"), ContentKind.UNKNOWN
            ),
            work_id=str(payload.get("work_id") or ""),
            title=str(payload.get("title") or ""),
            author=str(payload.get("author") or ""),
            cover=_none(payload.get("cover")),
            source_url=str(payload.get("source_url") or ""),
            canonical_url=str(payload.get("canonical_url") or ""),
            assets=assets,
            archive=ArticleArchive.from_dict(payload.get("archive")),
            warnings=[str(item) for item in payload.get("warnings") or []],
            engine=str(payload.get("engine") or ""),
            degraded=bool(payload.get("degraded")),
            engine_history=[dict(item) for item in payload.get("engine_history") or []],
            download_label=str(payload.get("download_label") or "下载全部素材"),
            source_urls=[str(url) for url in payload.get("source_urls") or []],
            extras=dict(payload.get("extras") or {}),
            schema_version=str(payload.get("schema_version") or SCHEMA_VERSION),
        )


@dataclass(slots=True)
class RouteDecision:
    """Outcome of the router: a bundle, or a failure with a stable code."""

    platform: Platform
    chain: list[str]
    history: list[EngineRecord] = field(default_factory=list)
    bundle: ParsedMediaBundle | None = None
    code: str | None = None
    elapsed_ms: int = 0
    detection: Any = None

    @property
    def ok(self) -> bool:
        return self.bundle is not None

    @property
    def degraded(self) -> bool:
        return bool(self.bundle and self.bundle.degraded)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "platform": self.platform.value,
            "chain": list(self.chain),
            "code": self.code,
            "elapsed_ms": self.elapsed_ms,
            "degraded": self.degraded,
            "history": [record.to_dict() for record in self.history],
            "bundle": self.bundle.to_dict() if self.bundle else None,
        }


class RouteFailure(RuntimeError):
    """Raised by engines-agnostic callers that prefer exceptions."""

    def __init__(self, code: str, decision: RouteDecision) -> None:
        super().__init__(f"{code}: {reason_text(code)}")
        self.code = code
        self.decision = decision


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _none(value: Any) -> Any:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _enum(enum_cls: type[Enum], value: Any, fallback: Any) -> Any:
    if isinstance(value, enum_cls):
        return value
    text = str(value or "").strip()
    for member in enum_cls:
        if member.value == text or member.name.lower() == text.lower():
            return member
    return fallback


def merge_warnings(*groups: Iterable[str]) -> list[str]:
    merged: list[str] = []
    for group in groups:
        for item in group or []:
            text = str(item or "").strip()
            if text and text not in merged:
                merged.append(text)
    return merged


def as_relative(path: Path | str, root: Path | str) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve())).replace("\\", "/")
    except (ValueError, OSError):
        return str(path).replace("\\", "/")


__all__ = [
    "SCHEMA_VERSION",
    "ContractError",
    "Platform",
    "ContentKind",
    "AssetKind",
    "WatermarkStatus",
    "Reason",
    "REASON_MESSAGES",
    "reason_text",
    "MediaAsset",
    "ArticleArchive",
    "EngineRecord",
    "ParsedMediaBundle",
    "RouteDecision",
    "RouteFailure",
    "merge_warnings",
    "as_relative",
]
