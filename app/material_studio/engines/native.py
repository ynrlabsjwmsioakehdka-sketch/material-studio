"""Engine 3/5 — link-downloader 原生 yt-dlp 解析（抖音 / B站 / 小红书 …）。

The native engine is the *safety net*: every platform the open-source base
already supports can be routed here, including ones 万象素材台 never touched
(YouTube, X, Instagram, TikTok …).  It is also the first thing the router tries
for arbitrary http(s) media URLs.

Only yt-dlp is touched at call time, never at import time, because the Android
(Chaquopy) bundle ships yt-dlp as an optional module and the desktop build must
keep importing this package even when yt-dlp is broken.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from ..contract import (
    AssetKind,
    ContentKind,
    MediaAsset,
    ParsedMediaBundle,
    Platform,
    Reason,
    WatermarkStatus,
)
from ..detect import Detection
from .base import REFERERS, EngineError, ParseOptions, UA, headers_for
from .material import classify_error

Extractor = Callable[[str, ParseOptions], Mapping[str, Any]]

_BAD_PROTOCOLS = ("m3u8", "m3u8_native", "rtmp", "rtsp", "f4m", "ism")


def _default_extractor(url: str, options: ParseOptions) -> Mapping[str, Any]:  # pragma: no cover
    try:
        import yt_dlp
    except Exception as exc:  # noqa: BLE001
        raise EngineError(Reason.UNSUPPORTED, f"yt-dlp 不可用: {exc}", degradable=False) from exc

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "nocheckcertificate": True,
        "socket_timeout": int(options.timeout_s),
        "http_headers": dict(headers_for(Platform.UNKNOWN, kind="video", referer="")),
        "extractor_args": {"bilibili": {"prefer_multi_flv": ["false"]}},
    }
    cookie_file = options.extra.get("cookie_file")
    if cookie_file:
        ydl_opts["cookiefile"] = str(cookie_file)
    cookie = options.extra.get("cookie")
    if cookie:
        ydl_opts["http_headers"]["Cookie"] = str(cookie)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(url, download=False) or {}


def _score_format(fmt: Mapping[str, Any]) -> tuple[int, float]:
    has_video = fmt.get("vcodec") not in (None, "none")
    has_audio = fmt.get("acodec") not in (None, "none")
    return (int(has_video) * 2 + int(has_audio), float(fmt.get("tbr") or 0))


def _pick_format(info: Mapping[str, Any]) -> Mapping[str, Any] | None:
    formats = [fmt for fmt in info.get("formats") or [] if fmt.get("url")]
    if not formats:
        return None
    return max(formats, key=_score_format)


def _direct_url(info: Mapping[str, Any]) -> str:
    if info.get("url"):
        return str(info["url"])
    chosen = _pick_format(info)
    return str(chosen.get("url")) if chosen else ""


def _multiconn_ok(info: Mapping[str, Any], url: str) -> bool:
    protocol = str(info.get("protocol") or "").lower()
    if protocol in _BAD_PROTOCOLS or ".m3u8" in url.lower():
        return False
    return url.lower().split("?", 1)[0].endswith((".mp4", ".webm", ".m4a", ".mp3", ".flac"))


def _asset_from_info(
    info: Mapping[str, Any],
    *,
    index: int,
    platform: Platform,
    options: ParseOptions,
) -> MediaAsset | None:
    url = _direct_url(info)
    if not url.startswith(("http://", "https://")):
        return None
    headers = headers_for(
        platform,
        kind="video",
        referer=REFERERS.get(platform, "") or str(info.get("webpage_url") or ""),
        cookie=options.cookie_for(platform),
        extra={str(k): str(v) for k, v in dict(info.get("http_headers") or {}).items() if v},
    )
    return MediaAsset(
        index=index,
        kind=AssetKind.VIDEO,
        url=url,
        filename=str(info.get("title") or info.get("id") or "video") + "." + str(info.get("ext") or "mp4"),
        backup_urls=[],
        preview_url=info.get("thumbnail"),
        mime=None,
        width=int(info["width"]) if str(info.get("width") or "").isdigit() else None,
        height=int(info["height"]) if str(info.get("height") or "").isdigit() else None,
        duration_ms=int(float(info.get("duration") or 0) * 1000) or None,
        bytes_hint=info.get("filesize") or info.get("filesize_approx"),
        is_original=False,
        watermark=WatermarkStatus.SKIPPED,
        http_headers=headers,
        allow_multiconn=_multiconn_ok(info, url),
        extras={
            "format_id": info.get("format_id"),
            "protocol": info.get("protocol"),
            "extractor": info.get("extractor_key") or info.get("extractor"),
        },
    )


class NativeEngine:
    """yt-dlp based engine (id ``native``)."""

    id = "native"
    label = "原生 yt-dlp"

    #: 原生引擎对这三个平台没有意义（豆包/公众号/视频号不在 yt-dlp 支持范围）。
    UNSUPPORTED = frozenset({Platform.DOUBAO, Platform.WECHAT, Platform.CHANNELS})

    def __init__(self, extractor: Extractor | None = None) -> None:
        self._extractor = extractor or _default_extractor

    def supports(self, platform: Platform) -> bool:
        return platform not in self.UNSUPPORTED

    def parse(self, detection: Detection, options: ParseOptions) -> ParsedMediaBundle:
        platform = detection.platform
        hit = detection.primary
        url = (hit.url if hit else "") or detection.media_url or ""
        if not url:
            raise EngineError(Reason.NO_URL, "没有可交给 yt-dlp 的链接", degradable=False)
        if platform in self.UNSUPPORTED and not detection.media_url:
            raise EngineError(Reason.UNSUPPORTED, f"{platform.label} 不在原生引擎支持范围")

        try:
            info = self._extractor(url, options)
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001 - yt-dlp raises DownloadError
            raise EngineError(classify_error(exc), f"yt-dlp 解析失败: {exc}") from exc
        if not isinstance(info, Mapping):
            raise EngineError(Reason.CONTRACT, "yt-dlp 返回结构异常", degradable=False)

        entries = list(info.get("entries") or [])
        assets: list[MediaAsset] = []
        if entries:
            for entry in entries[:50]:
                if not isinstance(entry, Mapping):
                    continue
                asset = _asset_from_info(
                    entry, index=len(assets) + 1, platform=platform, options=options
                )
                if asset:
                    assets.append(asset)
            if not assets:
                raise EngineError(Reason.EMPTY, "播放列表里没有可用直链")
            return ParsedMediaBundle(
                platform=platform,
                content_kind=ContentKind.COLLECTION,
                work_id=str(info.get("id") or "playlist"),
                title=str(info.get("title") or f"{platform.label} 合集"),
                author=str(info.get("uploader") or ""),
                cover=info.get("thumbnail"),
                source_url=url,
                canonical_url=str(info.get("webpage_url") or url),
                assets=assets,
                engine=self.id,
                download_label=f"下载全部 {len(assets)} 个视频",
                extras={"playlist_count": len(entries)},
            )

        asset = _asset_from_info(info, index=1, platform=platform, options=options)
        if asset is None:
            raise EngineError(Reason.EMPTY, "yt-dlp 没有给出可下载的直链")

        has_image = bool(info.get("thumbnails"))
        content_kind = (
            ContentKind.MIXED
            if has_image and str(info.get("extractor_key") or "").lower() == "douyin"
            else ContentKind.VIDEO
        )
        return ParsedMediaBundle(
            platform=platform,
            content_kind=content_kind,
            work_id=str(info.get("id") or "unknown"),
            title=str(info.get("title") or f"{platform.label} 作品"),
            author=str(info.get("uploader") or info.get("channel") or ""),
            cover=info.get("thumbnail"),
            source_url=url,
            canonical_url=str(info.get("webpage_url") or url),
            assets=[asset],
            engine=self.id,
            download_label="下载视频",
            extras={
                "extractor": info.get("extractor_key") or info.get("extractor"),
                "duration_s": info.get("duration"),
                "view_count": info.get("view_count"),
            },
        )


__all__ = ["NativeEngine", "_default_extractor", "_pick_format"]
