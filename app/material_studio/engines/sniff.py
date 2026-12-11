"""Engine 4/5 — 页面嗅探兜底（``page_sniff`` 的等价实现）。

Used when the直链 path failed and yt-dlp has nothing to say: fetch the page HTML
and pull out ``og:video`` / ``<video>`` / ``<source>`` / embedded JSON play
addresses.  This is intentionally dumb and safe — it never executes JavaScript
(that is the browser engine's job) and it always respects the Referer.

The fetcher is injectable so the QA suite can run the whole chain offline.
"""

from __future__ import annotations

import html
import re
from typing import Any, Callable, Mapping
from urllib.parse import urljoin, urlparse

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

Fetcher = Callable[[str, Mapping[str, str]], str]

META = re.compile(
    r"""<meta[^>]+(?:property|name)\s*=\s*["'](?P<key>[^"']+)["'][^>]*content\s*=\s*["'](?P<value>[^"']*)["']""",
    re.IGNORECASE,
)
META_REVERSED = re.compile(
    r"""<meta[^>]+content\s*=\s*["'](?P<value>[^"']*)["'][^>]*(?:property|name)\s*=\s*["'](?P<key>[^"']+)["']""",
    re.IGNORECASE,
)
VIDEO_TAG = re.compile(r"""<video[^>]+src\s*=\s*["'](?P<src>[^"']+)["']""", re.IGNORECASE)
SOURCE_TAG = re.compile(r"""<source[^>]+src\s*=\s*["'](?P<src>[^"']+)["']""", re.IGNORECASE)
IMG_TAG = re.compile(
    r"""<img[^>]+(?:data-src|data-original|src)\s*=\s*["'](?P<src>[^"']+)["']""", re.IGNORECASE
)
JSON_PLAY = re.compile(
    r"""["'](?:playAddr|play_addr|playUrl|play_url|masterUrl|master_url|url_list|src)["']\s*:\s*
        (?:\[\s*["'](?P<list1>[^"']+)["']|["'](?P<single>https?:[^"']+)["'])""",
    re.VERBOSE,
)
BARE_MEDIA = re.compile(r"""https?://[^\s"'<>\\]+?\.(?:mp4|m3u8|m4a|mp3)(?:\?[^\s"'<>\\]*)?""", re.IGNORECASE)
TITLE_TAG = re.compile(r"<title[^>]*>(?P<title>[^<]{1,200})</title>", re.IGNORECASE)
MEDIA_SUFFIX = (".mp4", ".m3u8", ".m4a", ".mp3", ".webm", ".mov")


def _default_fetcher(url: str, headers: Mapping[str, str]) -> str:  # pragma: no cover
    try:
        import requests
    except Exception as exc:  # noqa: BLE001
        raise EngineError(Reason.UNSUPPORTED, f"requests 不可用: {exc}", degradable=False) from exc
    response = requests.get(str(url), headers=dict(headers), timeout=15)
    if response.status_code >= 400:
        raise EngineError(
            Reason.CDN_403 if response.status_code in (401, 403) else Reason.EMPTY,
            f"页面返回 {response.status_code}",
        )
    response.encoding = response.apparent_encoding or response.encoding or "utf-8"
    return response.text[:4_000_000]


def _meta_map(page: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for pattern in (META, META_REVERSED):
        for match in pattern.finditer(page):
            key = match.group("key").strip().lower()
            value = html.unescape(match.group("value") or "").strip()
            if key and value and key not in found:
                found[key] = value
    return found


def _absolute(base: str, url: str) -> str:
    candidate = html.unescape(str(url or "").strip())
    if not candidate or candidate.startswith(("data:", "blob:")):
        return ""
    if candidate.startswith("//"):
        return f"{urlparse(base).scheme or 'https'}:{candidate}"
    if candidate.startswith(("http://", "https://")):
        return candidate
    return urljoin(base, candidate)


class SniffEngine:
    """HTML 嗅探兜底（id ``sniff``）。"""

    id = "sniff"
    label = "页面嗅探"

    def __init__(self, fetcher: Fetcher | None = None, *, max_assets: int = 40) -> None:
        self._fetcher = fetcher or _default_fetcher
        self._max_assets = max_assets

    def supports(self, platform: Platform) -> bool:
        return True

    def parse(self, detection: Detection, options: ParseOptions) -> ParsedMediaBundle:
        platform = detection.platform
        hit = detection.primary
        page_url = (hit.url if hit else "") or detection.media_url or detection.canonical
        if not page_url:
            raise EngineError(Reason.NO_URL, "没有可嗅探的页面地址", degradable=False)

        direct_media = bool(detection.media_url) and not hit
        if direct_media:
            return self._direct_media_bundle(platform, detection.media_url or page_url, options)

        headers = headers_for(
            platform, kind="image", referer=REFERERS.get(platform, "") or page_url
        )
        try:
            page = self._fetcher(page_url, headers)
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngineError(classify_error(exc), f"嗅探请求失败: {exc}") from exc
        if not page or not str(page).strip():
            raise EngineError(Reason.EMPTY, "页面内容为空")

        metas = _meta_map(page)
        video_urls: list[str] = []
        for key in ("og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream"):
            if metas.get(key):
                video_urls.append(_absolute(page_url, metas[key]))
        for match in VIDEO_TAG.finditer(page):
            video_urls.append(_absolute(page_url, match.group("src")))
        for match in SOURCE_TAG.finditer(page):
            video_urls.append(_absolute(page_url, match.group("src")))
        for match in JSON_PLAY.finditer(page):
            for candidate in (match.group("list1"), match.group("single")):
                if candidate:
                    video_urls.append(_absolute(page_url, candidate.replace("\\u002F", "/").replace("\\/", "/")))
        for match in BARE_MEDIA.finditer(page):
            video_urls.append(_absolute(page_url, match.group(0)))

        image_urls: list[str] = []
        for key in ("og:image", "og:image:url", "twitter:image"):
            if metas.get(key):
                image_urls.append(_absolute(page_url, metas[key]))
        for match in IMG_TAG.finditer(page):
            image_urls.append(_absolute(page_url, match.group("src")))

        video_urls = [url for url in dict.fromkeys(video_urls) if url.lower().split("?")[0].endswith(MEDIA_SUFFIX)]
        image_urls = [url for url in dict.fromkeys(image_urls) if url.startswith(("http://", "https://"))]
        if not video_urls and not image_urls:
            raise EngineError(Reason.EMPTY, "页面里没有可下载的媒体地址")

        assets: list[MediaAsset] = []
        for candidate in video_urls[: self._max_assets]:
            is_stream = ".m3u8" in candidate.lower()
            kind = AssetKind.VIDEO
            assets.append(
                MediaAsset(
                    index=len(assets) + 1,
                    kind=kind,
                    url=candidate,
                    filename=f"sniff_{len(assets) + 1:02d}{'.m3u8' if is_stream else '.mp4'}",
                    preview_url=image_urls[0] if image_urls else None,
                    mime="application/vnd.apple.mpegurl" if is_stream else "video/mp4",
                    is_original=False,
                    watermark=WatermarkStatus.SKIPPED,
                    http_headers=headers_for(
                        platform,
                        kind="video",
                        referer=REFERERS.get(platform, "") or page_url,
                        cookie=options.cookie_for(platform),
                    ),
                    allow_multiconn=not is_stream,
                    extras={"sniffed_from": page_url},
                )
            )
        for candidate in image_urls[: self._max_assets]:
            assets.append(
                MediaAsset(
                    index=len(assets) + 1,
                    kind=AssetKind.IMAGE,
                    url=candidate,
                    filename=f"sniff_{len(assets) + 1:02d}.jpg",
                    http_headers=headers_for(
                        platform,
                        kind="image",
                        referer=REFERERS.get(platform, "") or page_url,
                        cookie=options.cookie_for(platform),
                    ),
                    is_original=False,
                    watermark=WatermarkStatus.SKIPPED,
                    extras={"sniffed_from": page_url},
                )
            )

        title = html.unescape(metas.get("og:title") or metas.get("twitter:title") or "").strip()
        if not title:
            match = TITLE_TAG.search(page)
            title = html.unescape(match.group("title")).strip() if match else ""
        author = html.unescape(metas.get("og:site_name") or "").strip()

        content_kind = ContentKind.VIDEO if video_urls else ContentKind.NOTE
        if video_urls and image_urls:
            content_kind = ContentKind.MIXED
        work_id = _work_id_from_url(page_url)
        bundle = ParsedMediaBundle(
            platform=platform if platform is not Platform.UNKNOWN else Platform.UNKNOWN,
            content_kind=content_kind,
            work_id=work_id,
            title=title or f"{platform.label} 嗅探结果",
            author=author,
            cover=image_urls[0] if image_urls else None,
            source_url=page_url,
            canonical_url=str(metas.get("og:url") or page_url),
            assets=assets,
            engine=self.id,
            download_label=f"下载嗅探到的 {len(assets)} 个素材",
            extras={
                "sniffed_from": page_url,
                "matched_rule": getattr(hit, "rule", "") if hit else "",
                "direct_media": direct_media or None,
            },
        )
        bundle.extras = {key: value for key, value in bundle.extras.items() if value is not None}
        return bundle

    def _direct_media_bundle(
        self, platform: Platform, url: str, options: ParseOptions
    ) -> ParsedMediaBundle:
        lowered = url.lower().split("?")[0]
        is_stream = lowered.endswith(".m3u8")
        kind = (
            AssetKind.AUDIO
            if lowered.endswith((".m4a", ".mp3"))
            else AssetKind.VIDEO
        )
        asset = MediaAsset(
            index=1,
            kind=kind,
            url=url,
            filename=f"direct_{abs(hash(url)) % 10**6:06d}{'.m3u8' if is_stream else lowered[-5:] if lowered[-5:].startswith('.') else '.mp4'}",
            mime="application/vnd.apple.mpegurl" if is_stream else None,
            is_original=True,
            watermark=WatermarkStatus.ORIGINAL,
            http_headers=headers_for(
                platform,
                kind="video",
                referer=REFERERS.get(platform, "") or url,
                cookie=options.cookie_for(platform),
            ),
            allow_multiconn=not is_stream,
            extras={"direct_media": True},
        )
        return ParsedMediaBundle(
            platform=platform,
            content_kind=ContentKind.VIDEO if kind is AssetKind.VIDEO else ContentKind.NOTE,
            work_id=_work_id_from_url(url),
            title=urlparse(url).path.rsplit("/", 1)[-1] or "直链素材",
            source_url=url,
            canonical_url=url,
            assets=[asset],
            engine=self.id,
            download_label="下载直链",
            extras={"direct_media": True},
        )


def _work_id_from_url(url: str) -> str:
    parsed = urlparse(str(url or ""))
    pieces = [piece for piece in parsed.path.split("/") if piece]
    tail = pieces[-1] if pieces else ""
    tail = re.sub(r"\.(mp4|m3u8|m4a|mp3|webm|mov)$", "", tail, flags=re.IGNORECASE)
    if tail and len(tail) <= 48:
        return re.sub(r"[^0-9A-Za-z_-]", "", tail) or "sniff"
    digest = f"{abs(hash(str(url))) % 10**8:08d}"
    return f"sniff-{digest}"


__all__ = ["SniffEngine", "_meta_map", "_absolute"]
