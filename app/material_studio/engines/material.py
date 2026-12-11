"""Engine 1/5 — 自研适配器（万象素材台的既有解析路径）。

This is the only engine that is *required* for 豆包 / 公众号 / 视频号 and the
preferred one for 抖音 / 小红书 / B站.  It is a very thin shim: the legacy
adapters in ``platform_adapters/`` keep their own parsing code, and everything
they return is normalised here into a :class:`ParsedMediaBundle`.

The adapter contract we rely on (already true in the current code base)::

    adapter.parse(share_text, options: dict) -> dict
        title / author / cover / content_type / assets[] / referer /
        *source_url* / work ids / warnings / _article{markdown,images}

We never import the adapters at module import time so that unit tests (and the
Android Chaquopy build, which ships a reduced adapter set) can inject fakes.
"""

from __future__ import annotations

import os
import re
import unicodedata
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

from ..contract import (
    AssetKind,
    ArticleArchive,
    ContentKind,
    MediaAsset,
    ParsedMediaBundle,
    Platform,
    Reason,
    WatermarkStatus,
    reason_text,
)
from ..detect import Detection
from .base import REFERERS, EngineError, ParseOptions, headers_for

_VIDEO_KEYS = ("video", "mp4", "hls", "m3u8", "dash")
_AUDIO_KEYS = ("audio", "mp3", "m4a", "sound")
_IMAGE_KEYS = ("image", "img", "photo", "picture")

#: query parameters whose value carries the real work id
_ID_PARAMS = ("aweme_id", "modal_id", "note_id", "item_id", "mid", "aid", "vid", "id")

_KIND_MAP: dict[str, AssetKind] = {
    "video": AssetKind.VIDEO,
    "mp4": AssetKind.VIDEO,
    "image": AssetKind.IMAGE,
    "img": AssetKind.IMAGE,
    "photo": AssetKind.IMAGE,
    "picture": AssetKind.IMAGE,
    "live_photo": AssetKind.LIVE_PHOTO,
    "livephoto": AssetKind.LIVE_PHOTO,
    "cover": AssetKind.COVER,
    "audio": AssetKind.AUDIO,
    "music": AssetKind.AUDIO,
    "subtitle": AssetKind.SUBTITLE,
    "danmaku": AssetKind.DANMAKU,
    "document": AssetKind.DOCUMENT,
}

_CONTENT_MAP: dict[str, ContentKind] = {
    "video": ContentKind.VIDEO,
    "note": ContentKind.NOTE,
    "image": ContentKind.NOTE,
    "images": ContentKind.NOTE,
    "album": ContentKind.NOTE,
    "article": ContentKind.ARTICLE,
    "mp": ContentKind.ARTICLE,
    "mixed": ContentKind.MIXED,
    "collection": ContentKind.COLLECTION,
    "batch": ContentKind.COLLECTION,
}

_ERROR_HINTS: tuple[tuple[tuple[str, ...], Reason], ...] = (
    (("验证码", "验证", "captcha", "风控", "安全校验"), Reason.CAPTCHA),
    (("登录", "cookie", "未授权", "login", "鉴权"), Reason.AUTH_REQUIRED),
    (("403", "forbidden", "拒绝访问", "referer"), Reason.CDN_403),
    (("过期", "失效", "expired", "已删除", "不存在", "not found", "404"), Reason.LINK_INVALID),
    (("端口", "port", "占用", "address already"), Reason.PROXY_PORT),
    (("解密", "密钥", "key", "decrypt", "decode"), Reason.DECODE),
    (("drm", "版权", "付费"), Reason.DRM),
    (("超时", "timeout", "timed out"), Reason.TIMEOUT),
    (("频繁", "rate limit", "429"), Reason.RATE_LIMIT),
    (("区间", "range", "分段"), Reason.RANGE_UNSUPPORTED),
)


def classify_error(message: str | BaseException | None) -> str:
    """Map a human message from any adapter onto a stable reason code."""

    text = str(message or "").lower()
    if not text:
        return Reason.EMPTY.value
    for needles, reason in _ERROR_HINTS:
        if any(needle in text for needle in needles):
            return reason.value
    return Reason.EMPTY.value


# ---------------------------------------------------------------------------
# small extraction helpers
# ---------------------------------------------------------------------------
def _first(payload: Mapping[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in payload:
            value = payload[key]
            if value not in (None, "", [], {}):
                return value
    return default


def _as_list(value: Any) -> list[Any]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _asset_kind(value: Any, *, fallback: AssetKind = AssetKind.UNKNOWN) -> AssetKind:
    text = str(value or "").strip().lower()
    if text in _KIND_MAP:
        return _KIND_MAP[text]
    for needle, kind in (
        ("live", AssetKind.LIVE_PHOTO),
        ("vid", AssetKind.VIDEO),
        ("mov", AssetKind.VIDEO),
        ("audio", AssetKind.AUDIO),
        ("img", AssetKind.IMAGE),
        ("pic", AssetKind.IMAGE),
        ("cover", AssetKind.COVER),
        ("sub", AssetKind.SUBTITLE),
    ):
        if needle in text:
            return kind
    return fallback


def _guess_kind_from_url(url: str) -> AssetKind:
    lowered = str(url or "").lower().split("?", 1)[0]
    for suffix in (".mp4", ".mov", ".webm", ".m3u8", ".flv", ".ts"):
        if lowered.endswith(suffix) or f"{suffix}?" in str(url or "").lower():
            return AssetKind.VIDEO
    for suffix in (".m4a", ".mp3", ".aac", ".wav", ".ogg"):
        if lowered.endswith(suffix):
            return AssetKind.AUDIO
    return AssetKind.IMAGE


def _content_kind(parsed: Mapping[str, Any], assets: Iterable[MediaAsset]) -> ContentKind:
    raw = _first(parsed, "content_type", "contentType", "type", "kind")
    text = str(raw or "").strip().lower()
    if text in _CONTENT_MAP:
        return _CONTENT_MAP[text]
    kinds = {asset.kind for asset in assets}
    if AssetKind.DOCUMENT in kinds:
        return ContentKind.ARTICLE
    has_video = bool(kinds & {AssetKind.VIDEO, AssetKind.LIVE_PHOTO})
    has_image = AssetKind.IMAGE in kinds
    if has_video and has_image:
        return ContentKind.MIXED
    if has_video:
        return ContentKind.VIDEO
    if has_image or AssetKind.AUDIO in kinds:
        return ContentKind.NOTE
    if parsed.get("_article"):
        return ContentKind.ARTICLE
    return ContentKind.UNKNOWN


def _work_id(platform: Platform, parsed: Mapping[str, Any], detection: Detection) -> str:
    for key in (
        "work_id", "aweme_id", "note_id", "dynamic_id", "bvid", "aid", "mid",
        "item_id", "thread_id", "feed_id", "msg_id",
    ):
        value = parsed.get(key)
        if value:
            return re.sub(r"[^0-9A-Za-z_-]", "", str(value))[:48]
    hit = detection.primary
    if hit is not None and hit.platform is platform and hit.work_id:
        return re.sub(r"[^0-9A-Za-z_:.-]", "", str(hit.work_id))[:48]
    source = str(_first(parsed, "source_url", "url", "link", default=detection.canonical) or "")
    match = re.search(r"/(?:video|note|slides|thread|s|explore|item)/([0-9A-Za-z_-]+)", source)
    if match:
        return match.group(1)
    params = re.findall(r"[?&](aweme_id|note_id|modal_id|id)=([0-9A-Za-z_-]+)", source)
    if params:
        return params[0][1]
    match = re.search(r"(BV[0-9A-Za-z]{10})", source)
    if match:
        return match.group(1)
    return f"src-{abs(hash(source)) % 10**8:08d}" if source else "unknown"


_EXT_BY_KIND = {
    AssetKind.VIDEO: ".mp4",
    AssetKind.LIVE_PHOTO: ".mp4",
    AssetKind.AUDIO: ".m4a",
    AssetKind.SUBTITLE: ".srt",
    AssetKind.DANMAKU: ".xml",
    AssetKind.DOCUMENT: ".html",
    AssetKind.COVER: ".jpg",
    AssetKind.IMAGE: ".jpg",
}

_KNOWN_EXT = {
    ".jpg", ".jpeg", ".png", ".webp", ".heic", ".avif", ".gif",
    ".mp4", ".mov", ".webm", ".mkv", ".m4v", ".ts",
    ".m4a", ".mp3", ".aac", ".wav", ".ogg", ".flac",
    ".srt", ".ass", ".vtt", ".xml", ".json", ".html",
}


def _default_filename(index: int, url: str, kind: AssetKind) -> str:
    """适配器只给直链时，生成 ``01.jpg`` / ``03.mp4`` 这类可预测名字。"""

    path = urlparse(url).path
    ext = os.path.splitext(path)[1].lower()
    if ext not in _KNOWN_EXT:
        ext = _EXT_BY_KIND.get(kind, ".bin")
    stem = unicodedata.normalize("NFC", os.path.splitext(os.path.basename(path))[0])[:40].strip(" ._-")
    if stem and stem.isascii():
        return f"{stem}{ext}"
    return f"{index:02d}{ext}"


def _normalise_asset(
    platform: Platform,
    raw: Any,
    *,
    index: int,
    parsed: Mapping[str, Any],
    options: ParseOptions,
    default_kind: AssetKind = AssetKind.UNKNOWN,
    is_cover: bool = False,
) -> MediaAsset:
    if isinstance(raw, str):
        payload: dict[str, Any] = {"url": raw}
    elif isinstance(raw, Mapping):
        payload = dict(raw)
    else:
        raise EngineError(Reason.CONTRACT, f"asset[{index}] 结构无法识别: {type(raw)!r}", degradable=False)

    url = str(_first(payload, "url", "src", "play_url", "download_url", "image", "uri", default="") or "")
    if not url.startswith(("http://", "https://")):
        raise EngineError(Reason.CONTRACT, f"asset[{index}] 缺少直链: {url!r}", degradable=False)

    kind = AssetKind.COVER if is_cover else _asset_kind(
        _first(payload, "type", "kind", "asset_type", "media_type"),
        fallback=_guess_kind_from_url(url) if default_kind is AssetKind.UNKNOWN else default_kind,
    )

    backup = [str(item) for item in _as_list(_first(payload, "backup_urls", "fallbacks", default=[]))]
    single_fallback = _first(payload, "fallback_url", "backup_url", "h264_url")
    if single_fallback:
        backup.append(str(single_fallback))
    backup = [item for item in dict.fromkeys(backup) if item and item != url]

    referer = str(
        _first(
            payload,
            "referer",
            "Referer",
            default=_first(parsed, "referer", "Referer", default=REFERERS.get(platform, "")),
        )
        or ""
    )
    request_headers = {
        str(key): str(value)
        for key, value in dict(_first(payload, "http_headers", "headers", default={}) or {}).items()
        if value
    }
    request_headers.update(
        {
            str(key): str(value)
            for key, value in dict(_first(parsed, "_request_headers", "request_headers", default={}) or {}).items()
            if value
        }
    )
    headers = headers_for(
        platform,
        kind="video" if kind in (AssetKind.VIDEO, AssetKind.LIVE_PHOTO) else "image",
        referer=referer or REFERERS.get(platform, ""),
        cookie=options.cookie_for(platform),
        extra=request_headers,
    )

    is_original = bool(_first(payload, "is_original", "original", "origin", default=False))
    if not is_original and kind is AssetKind.IMAGE and platform in (Platform.WECHAT, Platform.DOUBAO):
        # 这两个平台取到的就是官方 CDN 原图，无需再去水印
        is_original = bool(_first(payload, "watermark", default=True) is False) or bool(
            payload.get("wx_fmt") or payload.get("original_url")
        )

    allow_multiconn = bool(_first(payload, "allow_multiconn", default=None) or False)
    if kind is AssetKind.VIDEO and not allow_multiconn:
        allow_multiconn = platform is not Platform.CHANNELS
    if kind is AssetKind.AUDIO:
        allow_multiconn = True

    filename = str(_first(payload, "filename", "name", "file_name", default="") or "")
    if not filename:
        # 适配器常常只回直链；契约要求 filename 必须存在，这里补一个可预测的名字
        filename = _default_filename(index, url, kind)
    mime = _first(payload, "mime", "content_type", default=None)
    width = _first(payload, "width", default=None)
    height = _first(payload, "height", default=None)
    duration = _first(payload, "duration_ms", "duration", default=None)
    if duration is not None:
        try:
            duration = int(float(duration))
            if duration < 100000:  # adapters usually give seconds
                duration = duration * 1000
        except (TypeError, ValueError):
            duration = None

    return MediaAsset(
        index=index,
        kind=kind,
        url=url,
        filename=filename,
        backup_urls=backup,
        preview_url=_first(payload, "preview_url", "thumb", "thumbnail", default=None),
        mime=str(mime) if mime else None,
        width=int(width) if str(width or "").isdigit() else None,
        height=int(height) if str(height or "").isdigit() else None,
        duration_ms=duration if isinstance(duration, int) else None,
        bytes_hint=_first(payload, "bytes_hint", "size", "filesize", default=None),
        is_original=is_original,
        watermark=WatermarkStatus.ORIGINAL if is_original else WatermarkStatus.SKIPPED,
        http_headers=headers,
        allow_multiconn=allow_multiconn,
        decode_key=str(payload.get("decode_key")) if payload.get("decode_key") else None,
        extras={
            key: value
            for key, value in payload.items()
            if key
            not in {
                "url", "src", "play_url", "download_url", "type", "kind", "asset_type",
                "media_type", "backup_urls", "fallback_url", "backup_url", "h264_url",
                "referer", "Referer", "http_headers", "headers", "is_original", "original",
                "origin", "allow_multiconn", "filename", "name", "file_name", "mime",
                "content_type", "width", "height", "duration_ms", "duration", "bytes_hint",
                "size", "filesize", "preview_url", "thumb", "thumbnail", "decode_key",
            }
        },
    )


def bundle_from_adapter(
    platform: Platform,
    parsed: Any,
    detection: Detection,
    options: ParseOptions,
    *,
    engine: str = "material",
) -> ParsedMediaBundle:
    """Normalise whatever a legacy adapter returned into the contract."""

    if not isinstance(parsed, Mapping):
        raise EngineError(Reason.CONTRACT, f"适配器返回了 {type(parsed)!r}", degradable=False)

    if parsed.get("ok") is False or parsed.get("error"):
        message = str(parsed.get("error") or parsed.get("message") or "解析失败")
        raise EngineError(classify_error(message), message)

    raw_assets: list[Any] = []
    for key in ("assets", "medias", "items", "files"):
        raw_assets.extend(_as_list(parsed.get(key)))
    for key in ("images", "image_urls", "photos"):
        for item in _as_list(parsed.get(key)):
            raw_assets.append(item if isinstance(item, Mapping) else {"url": item, "type": "image"})
    videos = _as_list(parsed.get("video_url") or parsed.get("video"))
    for item in videos:
        raw_assets.append(item if isinstance(item, Mapping) else {"url": item, "type": "video"})

    assets: list[MediaAsset] = []
    seen: set[str] = set()
    for position, raw in enumerate(raw_assets, start=1):
        asset = _normalise_asset(
            platform, raw, index=len(assets) + 1, parsed=parsed, options=options
        )
        if asset.url in seen:
            continue
        seen.add(asset.url)
        assets.append(asset)

    cover_url = _first(parsed, "cover", "cover_url", "thumbnail", "poster", default=None)
    if cover_url and str(cover_url).startswith(("http://", "https://")):
        for asset in assets:
            if asset.kind is AssetKind.COVER:
                assets.remove(asset)
                break
        assets.insert(
            0,
            _normalise_asset(
                platform,
                {"url": cover_url, "type": "cover", "is_original": True},
                index=0,
                parsed=parsed,
                options=options,
                default_kind=AssetKind.COVER,
                is_cover=True,
            ),
        )
        for offset, asset in enumerate(assets, start=1):
            asset.index = offset

    article = None
    article_payload = _first(parsed, "_article", "article", default=None)
    if isinstance(article_payload, Mapping) and options.save_article:
        article = ArticleArchive(
            markdown=str(article_payload.get("markdown") or article_payload.get("content") or ""),
            html=article_payload.get("html"),
            cover_url=str(cover_url) if cover_url else None,
            published_at=article_payload.get("published_at"),
            title=str(_first(parsed, "title", default="") or ""),
            author=str(_first(parsed, "author", "nickname", "account", default="") or ""),
        )
        if not article.markdown.strip() and not article.html:
            article = None

    title = str(_first(parsed, "title", "desc", "description", "name", default="") or "").strip()
    author = str(_first(parsed, "author", "nickname", "uploader", "account", default="") or "").strip()
    source_url = str(
        _first(parsed, "source_url", "url", "link", default=detection.canonical or detection.text) or ""
    )
    work_id = _work_id(platform, parsed, detection)

    bundle = ParsedMediaBundle(
        platform=platform,
        content_kind=_content_kind(parsed, assets),
        work_id=work_id,
        title=title or f"{platform.label} 作品 {work_id[:8]}",
        author=author,
        cover=str(cover_url) if cover_url else None,
        source_url=source_url,
        canonical_url=str(_first(parsed, "canonical_url", default=detection.canonical or source_url) or source_url),
        assets=assets,
        archive=article,
        warnings=[str(item) for item in _as_list(_first(parsed, "warnings", "warning", default=[]))],
        engine=engine,
        engine_history=[],
        download_label=str(_first(parsed, "download_label", default="") or ""),
        source_urls=[str(url) for url in _as_list(parsed.get("source_urls"))],
        extras={
            "aweme_id": parsed.get("aweme_id"),
            "note_id": parsed.get("note_id"),
            "platform_id": parsed.get("platform_id") or parsed.get("platform"),
            "prefer_original": options.prefer_original,
            "remove_watermark": options.remove_watermark,
            "save_article": options.save_article,
            "adapter": getattr(parsed, "adapter", None),
        },
    )
    bundle.download_label = bundle.download_label or _default_label(bundle)
    bundle.extras = {key: value for key, value in bundle.extras.items() if value not in (None, "", [], {})}
    return bundle


def _default_label(bundle: ParsedMediaBundle) -> str:
    images = len(bundle.image_assets())
    videos = len(bundle.video_assets())
    audios = len(bundle.audio_assets())
    if bundle.archive and bundle.archive.markdown and not bundle.assets:
        return "保存文章包"
    if videos and images:
        return f"下载全部（{videos} 视频 + {images} 图）"
    if videos:
        return "下载视频" if not audios else f"下载视频 + {audios} 段音频"
    if images:
        return f"下载全部 {images} 张图"
    if audios:
        return f"下载 {audios} 段音频"
    return "下载全部素材"


class MaterialEngine:
    """自研适配器引擎（豆包/公众号/视频号的唯一路径）。"""

    id = "material"
    label = "自研适配器"

    #: 这三个平台不允许降级到原生解析：原生路径拿不到内容，只会更糟。
    REQUIRED = frozenset({Platform.DOUBAO, Platform.WECHAT, Platform.CHANNELS})

    def __init__(self, registry: Any = None, adapters: Mapping[Any, Any] | None = None) -> None:
        self._registry = registry
        self._adapters: dict[str, Any] = {}
        for key, value in (adapters or {}).items():
            self._adapters[_key(key)] = value

    # -- adapter lookup --------------------------------------------------
    def _resolve(self, platform: Platform) -> Any:
        key = platform.value
        if key in self._adapters:
            return self._adapters[key]
        if self._registry is None:
            self._load_default_registry()
        registry = self._registry
        if registry is None:
            raise EngineError(Reason.UNSUPPORTED, f"{platform.label} 适配器未安装")
        for attribute in ("get", "adapter_for"):
            getter = getattr(registry, attribute, None)
            if callable(getter):
                try:
                    found = getter(key)
                except Exception:  # noqa: BLE001 - registry signature differs
                    found = None
                if found is not None:
                    return found
        adapters = getattr(registry, "adapters", None)
        if isinstance(adapters, Mapping):
            for name, adapter in adapters.items():
                if _key(getattr(adapter, "platform_id", name)) == key:
                    return adapter
        raise EngineError(Reason.UNSUPPORTED, f"{platform.label} 适配器未注册")

    def _load_default_registry(self) -> None:
        try:  # pragma: no cover - exercised on real runs
            from platform_adapters import build_default_registry
        except Exception:  # noqa: BLE001
            return
        try:
            self._registry = build_default_registry()
        except Exception:  # noqa: BLE001
            self._registry = None

    def supports(self, platform: Platform) -> bool:
        return platform is not Platform.UNKNOWN

    def parse(self, detection: Detection, options: ParseOptions) -> ParsedMediaBundle:
        platform = detection.platform
        if platform is Platform.UNKNOWN:
            raise EngineError(Reason.UNSUPPORTED, "未识别到受支持的平台", degradable=False)
        adapter = self._resolve(platform)
        hit = detection.primary
        share_text = detection.text
        self._apply_source_mode(adapter, platform, options)

        parse_callable = getattr(adapter, "parse", None)
        if not callable(parse_callable):
            raise EngineError(Reason.UNSUPPORTED, f"{platform.label} 适配器缺少 parse()", degradable=False)
        try:
            parsed = parse_callable(share_text, options.to_adapter_options())
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001 - adapters raise freely
            raise EngineError(classify_error(exc), f"{platform.label} 解析异常: {exc}") from exc

        bundle = bundle_from_adapter(platform, parsed, detection, options, engine=self.id)
        bundle.extras.setdefault("matched_rule", getattr(hit, "rule", "") if hit else "")
        return bundle

    @staticmethod
    def _apply_source_mode(adapter: Any, platform: Platform, options: ParseOptions) -> None:
        """Respect a user-forced browser/HTTP mode without touching adapter code."""

        if options.source_mode in (None, "", "auto"):
            return
        setter = getattr(adapter, "set_source_mode", None)
        if callable(setter):
            try:
                setter(options.source_mode)
            except Exception:  # noqa: BLE001
                pass
        existing = getattr(adapter, "options", None)
        if isinstance(existing, list):
            for item in existing:
                if isinstance(item, Mapping) and item.get("key") == "source_mode":
                    try:
                        item["default"] = options.source_mode
                    except TypeError:
                        pass


def _key(value: Any) -> str:
    return getattr(value, "value", str(value)).strip().lower()


__all__ = [
    "MaterialEngine",
    "bundle_from_adapter",
    "classify_error",
    "reason_text",
]
