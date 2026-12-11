"""Link recognition: one input box, six platform families.

The desktop shell only ever calls :func:`detect`.  Everything platform specific
(share codes, short links, bare ids, mixed text) is resolved here so the router
and the engines stay platform agnostic.

The recogniser is deliberately *permissive*: a share payload copied out of an
app looks like

    【标题】 https://v.douyin.com/iR9xQ2mA/ 复制此链接，打开Dou音搜索，直接观看视频！

so we clean invisible characters, unescape entities, pull every URL, and then
attach each URL to the most specific platform pattern it matches.
"""

from __future__ import annotations

import html
import re
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterable
from urllib.parse import parse_qs, urlparse

from .contract import Platform

# ---------------------------------------------------------------------------
# text normalisation
# ---------------------------------------------------------------------------
_ZERO_WIDTH = dict.fromkeys(
    [0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0xFEFF, 0x00AD], None
)
_TRAILING = ".,;:!?)]}>\"'`*“”‘’）】》」』，。、；：！？…·"
_MEDIA_EXT = (".mp4", ".m3u8", ".mpd", ".mov", ".webm", ".m4a", ".mp3", ".jpg", ".jpeg", ".png", ".webp")

_SHARE_NOISE = ("复制", "打开", "看看", "分享", "戳链接", "长按", "识别二维码", "小红书", "抖音", "快手", "哔哩哔哩")


def normalize_text(text: str) -> str:
    """NFKC + invisible character strip + entity unescape + slash repair."""

    if not text:
        return ""
    cleaned = str(text).translate(_ZERO_WIDTH)
    cleaned = unicodedata.normalize("NFKC", cleaned)
    cleaned = cleaned.replace("\\/", "/").replace("\\u002F", "/").replace("\\u002f", "/")
    if "\\." in cleaned or "\\/" in str(text):
        # JSON-escaped payloads keep the dots escaped: www\.douyin\.com
        cleaned = cleaned.replace("\\.", ".")
    for _ in range(2):  # nested entities are common in copied HTML
        unescaped = html.unescape(cleaned)
        if unescaped == cleaned:
            break
        cleaned = unescaped
    return cleaned.replace("\u3000", " ").strip()


def trim_url(url: str) -> str:
    candidate = str(url or "").strip().strip("<>\"'()[]（）【】")
    while candidate and candidate[-1] in _TRAILING:
        candidate = candidate[:-1]
    return candidate


def share_hints(text: str) -> list[str]:
    source = normalize_text(text)
    return [word for word in _SHARE_NOISE if word in source]


def looks_like_media_url(url: str) -> bool:
    path = urlparse(trim_url(url)).path.lower()
    return path.endswith(_MEDIA_EXT)


# ---------------------------------------------------------------------------
# platform patterns
# ---------------------------------------------------------------------------
#: Lower number == matched first.  Specific hosts beat generic ones, and
#: ``weixin.qq.com`` must be checked *after* ``channels.weixin.qq.com``.
PRIORITY = {
    Platform.CHANNELS: 10,
    Platform.WECHAT: 12,
    Platform.DOUBAO: 14,
    Platform.BILIBILI: 20,
    Platform.DOUYIN: 22,
    Platform.XIAOHONGSHU: 24,
}

_URL_PATTERN = re.compile(
    r"(?:https?|capture)://[^\s\u4e00-\u9fff\"'<>，。；、）】」』]+", re.IGNORECASE
)


@dataclass(frozen=True)
class _Rule:
    platform: Platform
    name: str
    pattern: re.Pattern[str]
    short: bool = False
    canonical: str = ""


RULES: tuple[_Rule, ...] = (
    # --- 视频号 -----------------------------------------------------------
    _Rule(
        Platform.CHANNELS,
        "channels_capture",
        re.compile(r"^capture://(?P<id>[0-9a-fA-F]{16,32})$"),
        canonical="capture://{id}",
    ),
    _Rule(
        Platform.CHANNELS,
        "channels_host",
        re.compile(
            r"^https?://channels\.weixin\.qq\.com/(?:finder-preview/pages/)?(?:feed|sph|live)?[^\s]*",
            re.IGNORECASE,
        ),
    ),
    _Rule(
        Platform.CHANNELS,
        "channels_sph",
        re.compile(r"^https?://(?:www\.)?weixin\.qq\.com/sph/(?P<id>[0-9A-Za-z_-]+)", re.IGNORECASE),
        canonical="https://weixin.qq.com/sph/{id}",
    ),
    # --- 公众号 -----------------------------------------------------------
    _Rule(
        Platform.WECHAT,
        "mp_article",
        re.compile(
            r"^https?://mp\.weixin\.qq\.com/s(?:/(?P<id>[0-9A-Za-z_-]+))?(?:\?[^\s]*)?$",
            re.IGNORECASE,
        ),
    ),
    _Rule(
        Platform.WECHAT,
        "mp_short",
        re.compile(r"^https?://mp\.weixin\.qq\.com/s/[0-9A-Za-z_-]{6,}", re.IGNORECASE),
    ),
    # --- 豆包 -------------------------------------------------------------
    _Rule(
        Platform.DOUBAO,
        "doubao_thread",
        re.compile(
            r"^https?://(?:www\.)?doubao\.com/(?:thread/|s/|video-sharing|share/)[^\s]*",
            re.IGNORECASE,
        ),
    ),
    # --- B站 --------------------------------------------------------------
    _Rule(
        Platform.BILIBILI,
        "b23",
        re.compile(r"^https?://(?:b23\.tv|bili2233\.cn)/[0-9A-Za-z]+", re.IGNORECASE),
        short=True,
    ),
    _Rule(
        Platform.BILIBILI,
        "bilibili_video",
        re.compile(
            r"^https?://(?:www\.|m\.)?bilibili\.com/(?:video/(?P<bvid>BV[0-9A-Za-z]{10})|video/av(?P<avid>\d+))",
            re.IGNORECASE,
        ),
    ),
    _Rule(
        Platform.BILIBILI,
        "bilibili_other",
        re.compile(
            r"^https?://(?:www\.|m\.|space\.|live\.)?bilibili\.com/(?:bangumi/play/|favlist|list/|space/|video/)[^\s]*",
            re.IGNORECASE,
        ),
    ),
    # --- 抖音 -------------------------------------------------------------
    _Rule(
        Platform.DOUYIN,
        "douyin_short",
        re.compile(r"^https?://v\.douyin\.com/[0-9A-Za-z_-]+", re.IGNORECASE),
        short=True,
    ),
    _Rule(
        Platform.DOUYIN,
        "douyin_work",
        re.compile(
            r"^https?://(?:www\.|m\.)?(?:douyin|iesdouyin)\.com/(?:share/)?(?:video|note|slides)/(?P<id>\d{6,})",
            re.IGNORECASE,
        ),
    ),
    _Rule(
        Platform.DOUYIN,
        "douyin_other",
        re.compile(r"^https?://(?:www\.|m\.)?(?:douyin|iesdouyin)\.com/[^\s]*", re.IGNORECASE),
    ),
    # --- 小红书 -----------------------------------------------------------
    _Rule(
        Platform.XIAOHONGSHU,
        "xhs_short",
        re.compile(r"^https?://(?:www\.)?xhslink\.com/[0-9A-Za-z/_-]+", re.IGNORECASE),
        short=True,
    ),
    _Rule(
        Platform.XIAOHONGSHU,
        "xhs_note",
        re.compile(
            r"^https?://(?:www\.)?xiaohongshu\.com/(?:explore|discovery/item|user/profile)/(?P<id>[0-9a-f]{16,32})",
            re.IGNORECASE,
        ),
    ),
    _Rule(
        Platform.XIAOHONGSHU,
        "xhs_other",
        re.compile(r"^https?://(?:www\.)?xiaohongshu\.com/[^\s]*", re.IGNORECASE),
    ),
)

_BVID = re.compile(r"(?<![0-9A-Za-z])BV1[1-9A-HJ-NP-Za-km-z]{9}(?![0-9A-Za-z])")
_AVID = re.compile(r"(?<![0-9A-Za-z])av(\d{5,})(?![0-9])", re.IGNORECASE)


@dataclass(slots=True)
class UrlHit:
    platform: Platform
    url: str
    rule: str
    priority: int
    short: bool = False
    work_id: str = ""
    canonical: str = ""
    start: int = 0
    confidence: float = 0.9

    def to_dict(self) -> dict[str, object]:
        return {
            "platform": self.platform.value,
            "url": self.url,
            "rule": self.rule,
            "short": self.short,
            "work_id": self.work_id,
            "canonical": self.canonical,
            "confidence": self.confidence,
        }


@dataclass(slots=True)
class Detection:
    raw_text: str
    text: str
    hits: list[UrlHit] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    media_url: str | None = None

    # -- platform views --------------------------------------------------
    @property
    def platform(self) -> Platform:
        if self.hits:
            return min(self.hits, key=lambda hit: (hit.priority, hit.start)).platform
        return Platform.UNKNOWN

    @property
    def primary(self) -> UrlHit | None:
        if not self.hits:
            return None
        return min(self.hits, key=lambda hit: (hit.priority, hit.start))

    @property
    def canonical(self) -> str:
        hit = self.primary
        if hit is None:
            return ""
        return hit.canonical or hit.url

    @property
    def confidence(self) -> float:
        hit = self.primary
        return hit.confidence if hit else 0.0

    @property
    def ambiguous(self) -> bool:
        return len({hit.platform for hit in self.hits}) > 1

    @property
    def is_empty(self) -> bool:
        return not self.hits and not self.media_url

    def urls_for(self, platform: Platform) -> list[str]:
        return [hit.url for hit in self.hits if hit.platform is platform]

    def platforms(self) -> list[Platform]:
        ordered: list[Platform] = []
        for hit in sorted(self.hits, key=lambda item: (item.priority, item.start)):
            if hit.platform not in ordered:
                ordered.append(hit.platform)
        return ordered

    def to_dict(self) -> dict[str, object]:
        return {
            "text": self.text,
            "platform": self.platform.value,
            "confidence": round(self.confidence, 2),
            "ambiguous": self.ambiguous,
            "hints": list(self.hints),
            "media_url": self.media_url,
            "hits": [hit.to_dict() for hit in self.hits],
        }


def _work_id(platform: Platform, url: str, match: re.Match[str]) -> str:
    groups = match.groupdict()
    for key in ("id", "bvid", "avid"):
        value = groups.get(key)
        if value:
            return value
    parsed = urlparse(url)
    if platform is Platform.WECHAT:
        query = parse_qs(parsed.query)
        for key in ("__biz", "mid", "idx", "sn"):
            if query.get(key):
                return f"{key}:{query[key][0]}"
        return (query.get("__biz", ["article"])[0])[:24]
    if platform is Platform.BILIBILI:
        found = re.search(r"(BV[0-9A-Za-z]{10}|av\d+)", parsed.path)
        if found:
            return found.group(1)
    if platform is Platform.DOUBAO:
        pieces = [piece for piece in parsed.path.split("/") if piece]
        return pieces[-1] if pieces else "thread"
    if platform is Platform.XIAOHONGSHU:
        pieces = [piece for piece in parsed.path.split("/") if piece]
        return pieces[-1] if pieces else "note"
    return parsed.path.strip("/").split("/")[-1] if parsed.path.strip("/") else url


def canonical_url(rule: _Rule, url: str, match: re.Match[str]) -> str:
    template = rule.canonical
    if not template:
        return url
    try:
        return template.format(**{k: v for k, v in match.groupdict().items() if v})
    except (KeyError, IndexError):
        return url


def match_url(url: str) -> UrlHit | None:
    candidate = trim_url(url)
    if not candidate:
        return None
    for rule in RULES:
        found = rule.pattern.match(candidate)
        if not found:
            continue
        work_id = _work_id(rule.platform, candidate, found)
        return UrlHit(
            platform=rule.platform,
            url=candidate,
            rule=rule.name,
            priority=PRIORITY[rule.platform],
            short=rule.short,
            work_id=work_id,
            canonical=canonical_url(rule, candidate, found),
            confidence=0.8 if rule.short else 0.96,
        )
    return None


def extract_urls(text: str) -> list[tuple[int, str]]:
    cleaned = normalize_text(text)
    found: list[tuple[int, str]] = []
    for match in _URL_PATTERN.finditer(cleaned):
        url = trim_url(match.group(0))
        if len(url) <= len("https://"):
            continue
        found.append((match.start(), url))
    return found


def detect(text: str, *, max_urls: int = 8) -> Detection:
    """Recognise the platform(s) referenced by a pasted share payload."""

    cleaned = normalize_text(text)
    result = Detection(raw_text=str(text or ""), text=cleaned, hints=share_hints(cleaned))
    if not cleaned:
        return result

    for start, url in extract_urls(cleaned)[:max_urls]:
        capture = re.match(r"^capture://[0-9a-fA-F]{16,32}$", url)
        if capture:
            result.hits.append(
                UrlHit(
                    platform=Platform.CHANNELS,
                    url=url,
                    rule="channels_capture",
                    priority=PRIORITY[Platform.CHANNELS],
                    work_id=url.split("://", 1)[1],
                    canonical=url,
                    start=start,
                    confidence=1.0,
                )
            )
            continue
        hit = match_url(url)
        if hit is None:
            if looks_like_media_url(url):
                result.media_url = result.media_url or url
            continue
        hit.start = start
        result.hits.append(hit)

    # bare ids pasted without a URL ("BV1xx411c7mD", "av170001")
    if not result.hits or all(hit.platform is not Platform.BILIBILI for hit in result.hits):
        bvid = _BVID.search(cleaned)
        if bvid:
            url = f"https://www.bilibili.com/video/{bvid.group(0)}"
            result.hits.append(
                UrlHit(
                    platform=Platform.BILIBILI,
                    url=url,
                    rule="bilibili_bvid",
                    priority=PRIORITY[Platform.BILIBILI],
                    work_id=bvid.group(0),
                    canonical=url,
                    start=bvid.start(),
                    confidence=0.7,
                )
            )
        else:
            avid = _AVID.search(cleaned)
            if avid and ("bilibili" in cleaned.lower() or "b站" in cleaned or "哔哩" in cleaned):
                url = f"https://www.bilibili.com/video/av{avid.group(1)}"
                result.hits.append(
                    UrlHit(
                        platform=Platform.BILIBILI,
                        url=url,
                        rule="bilibili_avid",
                        priority=PRIORITY[Platform.BILIBILI],
                        work_id=url.rsplit("/", 1)[-1],
                        canonical=url,
                        start=avid.start(),
                        confidence=0.65,
                    )
                )

    result.hits.sort(key=lambda hit: (hit.start, hit.priority))
    return result


def detect_url(url: str) -> UrlHit | None:
    """Single URL variant used by the collector and the deep links."""

    hit = match_url(url)
    if hit is None:
        capture = re.match(r"^capture://[0-9a-fA-F]{16,32}$", trim_url(url))
        if capture:
            return UrlHit(
                platform=Platform.CHANNELS,
                url=trim_url(url),
                rule="channels_capture",
                priority=PRIORITY[Platform.CHANNELS],
                work_id=trim_url(url).split("://", 1)[1],
                canonical=trim_url(url),
                confidence=1.0,
            )
    return hit


# ---------------------------------------------------------------------------
# short link expansion (optional, injectable so tests never touch the network)
# ---------------------------------------------------------------------------
Expander = Callable[[str], str]


def expand_short_links(
    detection: Detection,
    expander: Expander,
    *,
    budget_s: float = 2.0,
    max_links: int = 3,
) -> Detection:
    """Resolve ``v.douyin.com`` / ``b23.tv`` / ``xhslink.com`` before routing.

    ``expander`` receives a URL and returns the final URL (or the input when it
    cannot be resolved).  Failures are swallowed: the router still gets a chance
    to parse the short link itself.
    """

    spent = 0.0
    for hit in [item for item in detection.hits if item.short][:max_links]:
        if spent >= budget_s:
            break
        started = time.monotonic()
        try:
            resolved = expander(hit.url)
        except Exception:  # noqa: BLE001 - short links are best effort
            resolved = ""
        finally:
            spent += max(time.monotonic() - started, 0.0)
        if not resolved or resolved == hit.url:
            continue
        target = match_url(resolved)
        if target is None or target.platform is not hit.platform:
            continue
        hit.url = target.url
        hit.canonical = target.canonical
        hit.work_id = target.work_id or hit.work_id
        hit.rule = f"{hit.rule}->{target.rule}"
        hit.short = False
        hit.confidence = 0.94
    return detection


__all__ = [
    "PRIORITY",
    "RULES",
    "UrlHit",
    "Detection",
    "normalize_text",
    "trim_url",
    "share_hints",
    "looks_like_media_url",
    "match_url",
    "extract_urls",
    "detect",
    "detect_url",
    "expand_short_links",
]


def platforms_of(text: str) -> Iterable[Platform]:
    return detect(text).platforms()
