"""Engine protocol, shared option bag and the header presets.

An *engine* is one way of turning a detected link into a
:class:`~app.material_studio.contract.ParsedMediaBundle`.  Engines are
registered by id and composed into a per-platform chain by the router:

    material  -> 自研适配器（万象素材台已跑通的路径）
    browser   -> 本机浏览器 / 登录态渲染
    native    -> link-downloader 原生 yt-dlp 解析
    sniff     -> 页面嗅探兜底
    capture   -> 视频号播放采集（capture://）

Every engine runs in the worker thread that the router is called from; nothing
here may touch Qt.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, runtime_checkable

from ..contract import Platform, Reason, reason_text

#: Chrome-on-Windows UA used by every engine.  Douyin/Bilibili CDNs sniff it.
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)

#: Referer presets, one per platform.  A wrong Referer is the number one cause
#: of CDN 403 on the download path, so the router never lets an asset leave an
#: engine without one (enforced by ``MediaAsset.validate``).
REFERERS: dict[Platform, str] = {
    Platform.DOUYIN: "https://www.douyin.com/",
    Platform.BILIBILI: "https://www.bilibili.com/",
    Platform.DOUBAO: "https://www.doubao.com/",
    Platform.WECHAT: "https://mp.weixin.qq.com/",
    Platform.XIAOHONGSHU: "https://www.xiaohongshu.com/",
    Platform.CHANNELS: "https://channels.weixin.qq.com/",
    Platform.UNKNOWN: "",
}

ACCEPT_IMAGE = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
ACCEPT_VIDEO = "video/webm,video/mp4,video/*;q=0.9,*/*;q=0.8"


def headers_for(
    platform: Platform,
    *,
    kind: str = "video",
    referer: str | None = None,
    cookie: str | None = None,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build the header set an asset is downloaded with."""

    headers = {
        "User-Agent": UA,
        "Accept": ACCEPT_VIDEO if kind == "video" else ACCEPT_IMAGE,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": referer or REFERERS.get(platform, ""),
    }
    if cookie:
        headers["Cookie"] = cookie
    for key, value in (extra or {}).items():
        if value:
            headers[str(key)] = str(value)
    return {key: value for key, value in headers.items() if value}


@dataclass(slots=True)
class ParseOptions:
    """Everything the UI can toggle, resolved once and passed down."""

    output_dir: str = ""
    prefer_original: bool = True
    remove_watermark: bool = True
    save_article: bool = True
    download_audio: bool = True
    capture_danmaku: bool = False
    quality: str = "best"
    cookies: dict[str, str] = field(default_factory=dict)
    source_mode: str = "auto"
    allow_browser: bool = True
    allow_sniff: bool = True
    timeout_s: float = 20.0
    extra: dict[str, Any] = field(default_factory=dict)
    extra_dirs: dict[str, str] = field(default_factory=dict)

    def cookie_for(self, platform: Platform) -> str | None:
        return self.cookies.get(platform.value) or self.cookies.get(platform.name)

    def to_adapter_options(self) -> dict[str, Any]:
        """Shape the legacy adapters already understand."""

        return {
            "prefer_original": self.prefer_original,
            "remove_watermark": self.remove_watermark,
            "save_article": self.save_article,
            "download_audio": self.download_audio,
            "capture_danmaku": self.capture_danmaku,
            "quality": self.quality,
            "source_mode": self.source_mode,
            "output_dir": self.output_dir,
            "timeout": self.timeout_s,
            **dict(self.extra),
        }


class EngineError(RuntimeError):
    """Engine failure that the router can classify and possibly degrade past."""

    def __init__(
        self,
        code: str | Reason,
        detail: str = "",
        *,
        degradable: bool = True,
        retry_after: float | None = None,
    ) -> None:
        value = code.value if isinstance(code, Reason) else str(code)
        super().__init__(f"{value}: {detail or reason_text(value)}")
        self.code = value
        self.detail = detail or reason_text(value)
        self.degradable = degradable
        self.retry_after = retry_after


@runtime_checkable
class Engine(Protocol):
    """Minimal surface the router needs; duck typing keeps tests tiny."""

    id: str

    def parse(self, detection: Any, options: ParseOptions) -> Any:  # -> ParsedMediaBundle
        ...


@dataclass(slots=True)
class EngineSpec:
    """Registration record: an engine plus the platforms it may serve."""

    engine: Any
    platforms: frozenset[Platform] | None = None  # None = every platform
    label: str = ""

    @property
    def id(self) -> str:
        return str(getattr(self.engine, "id", "") or "")

    def supports(self, platform: Platform) -> bool:
        return self.platforms is None or platform in self.platforms


class Stopwatch:
    __slots__ = ("_start",)

    def __init__(self) -> None:
        self._start = time.monotonic()

    @property
    def ms(self) -> int:
        return int((time.monotonic() - self._start) * 1000)


__all__ = [
    "UA",
    "REFERERS",
    "ACCEPT_IMAGE",
    "ACCEPT_VIDEO",
    "headers_for",
    "ParseOptions",
    "EngineError",
    "Engine",
    "EngineSpec",
    "Stopwatch",
]
