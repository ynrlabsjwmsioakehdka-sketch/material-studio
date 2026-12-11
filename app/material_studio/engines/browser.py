"""Engine 2/5 & 5/5 — 浏览器渲染 / 登录态，以及视频号播放采集。

``BrowserEngine`` covers everything that needs a real rendering context:

* 抖音   —— ``core.douyin_browser.resolve_douyin``（内置浏览器 + 登录态）
* 公众号 —— 强制 ``source_mode="browser"`` 的适配器（本机 Edge 渲染正文）
* 视频号 —— ``core.video_browser.read_channels_profile``（自动播放取流）
* 小红书 —— ``core.video_browser.read_xhs_note``
* B站    —— 仅补 Cookie，解析仍交回 native/material（这里直接降级）

``CaptureEngine`` reads the MITM capture cache filled by
``core.channels_capture.CaptureService`` — that is the only way to get a
``capture://`` payload the user copied out of the injected page.

Both engines import their core dependencies lazily; the QA suite injects fakes
and never launches a browser.
"""

from __future__ import annotations

import inspect
from dataclasses import replace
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
from .base import REFERERS, EngineError, ParseOptions, headers_for
from .material import MaterialEngine, bundle_from_adapter, classify_error

Handler = Callable[[Detection, ParseOptions], Mapping[str, Any]]

#: 抖音 / 公众号 / 视频号 只能用浏览器或自研适配器完成解析。
_BROWSER_REQUIRED = frozenset({Platform.DOUYIN, Platform.WECHAT, Platform.CHANNELS, Platform.XIAOHONGSHU})


def _call_adaptive(fn: Callable[..., Any], *, url: str, options: ParseOptions, **extra: Any) -> Any:
    """Call a core function whose signature we do not own.

    The open-source ``core`` modules gain parameters between releases, so we
    bind by name instead of by position and ignore anything with a default.
    """

    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):  # pragma: no cover - C callables
        return fn(url)
    kwargs: dict[str, Any] = {}
    positional = False
    for name, param in signature.parameters.items():
        if param.kind is inspect.Parameter.VAR_KEYWORD:
            kwargs.setdefault("url", url)
            kwargs.setdefault("options", options.to_adapter_options())
            continue
        if param.kind is inspect.Parameter.VAR_POSITIONAL:
            positional = True
            continue
        if name in ("url", "share_url", "link", "source_url", "page_url", "profile_url"):
            kwargs[name] = url
        elif name == "options":
            kwargs[name] = options.to_adapter_options()
        elif name in extra:
            kwargs[name] = extra[name]
        elif param.default is not inspect.Parameter.empty:
            continue
        elif name.endswith("_event"):
            kwargs[name] = None
        else:
            positional = True
    if positional:
        try:
            return fn(url, **{k: v for k, v in kwargs.items() if k != "url"})
        except TypeError:
            return fn(url)
    return fn(**kwargs)


def _passthrough(platform: Platform, payload: Any) -> Mapping[str, Any]:
    """Accept both adapter-shaped dicts and raw note/profile dicts."""

    if not isinstance(payload, Mapping):
        raise EngineError(Reason.CONTRACT, f"浏览器结果结构异常: {type(payload)!r}", degradable=False)
    if payload.get("assets") or payload.get("medias"):
        return payload
    assets: list[dict[str, Any]] = []
    for key in ("images", "image_list", "photos"):
        for item in payload.get(key) or []:
            if isinstance(item, Mapping):
                assets.append({**item, "type": "image"})
            elif isinstance(item, str):
                assets.append({"url": item, "type": "image"})
    for key in ("video_url", "play_url", "master_url"):
        if payload.get(key):
            assets.append({"url": payload[key], "type": "video", "decode_key": payload.get("decode_key")})
    for item in payload.get("feeds") or payload.get("items") or payload.get("videos") or []:
        if not isinstance(item, Mapping):
            continue
        url = item.get("video_url") or item.get("url") or item.get("play_url") or item.get("src")
        if not url:
            continue
        assets.append(
            {
                "url": url,
                "type": "video",
                "decode_key": item.get("decode_key") or item.get("decodeKey"),
                "preview_url": item.get("cover") or item.get("thumb"),
                "filename": item.get("title") or item.get("desc"),
            }
        )
    if not assets:
        raise EngineError(Reason.EMPTY, "浏览器渲染后仍没有媒体地址")
    merged = dict(payload)
    merged["assets"] = assets
    merged.setdefault("content_type", "collection" if len(assets) > 1 else "video")
    return merged


def _douyin_handler(detection: Detection, options: ParseOptions) -> Mapping[str, Any]:
    from core.douyin_browser import resolve_douyin  # noqa: PLC0415 - lazy by design

    url = detection.primary.url if detection.primary else detection.canonical
    payload = _call_adaptive(resolve_douyin, url=url, options=options)
    if not payload:
        raise EngineError(Reason.EMPTY, "浏览器没有解析出作品")
    return _passthrough(Platform.DOUYIN, payload)


def _wechat_handler(detection: Detection, options: ParseOptions) -> Mapping[str, Any]:
    forced = replace(options, source_mode="browser")
    engine = MaterialEngine()
    adapter = engine._resolve(Platform.WECHAT)  # noqa: SLF001 - internal by design
    setter = getattr(adapter, "set_source_mode", None)
    if callable(setter):
        setter("browser")
    parsed = adapter.parse(detection.text, forced.to_adapter_options())
    return _passthrough(Platform.WECHAT, parsed)


def _channels_handler(detection: Detection, options: ParseOptions) -> Mapping[str, Any]:
    from core.video_browser import read_channels_profile  # noqa: PLC0415

    url = detection.primary.url if detection.primary else detection.canonical
    payload = _call_adaptive(read_channels_profile, url=url, options=options)
    if not payload:
        raise EngineError(Reason.EMPTY, "视频号渲染没有拿到作品")
    merged = dict(_passthrough(Platform.CHANNELS, payload))
    merged.setdefault("source_url", url)
    return merged


def _xhs_handler(detection: Detection, options: ParseOptions) -> Mapping[str, Any]:
    from core.video_browser import read_xhs_note  # noqa: PLC0415

    url = detection.primary.url if detection.primary else detection.canonical
    payload = _call_adaptive(read_xhs_note, url=url, options=options)
    return _passthrough(Platform.XIAOHONGSHU, payload)


def _bilibili_handler(detection: Detection, options: ParseOptions) -> Mapping[str, Any]:
    from core.video_browser import read_bilibili_cookies  # noqa: PLC0415

    cookies = _call_adaptive(read_bilibili_cookies, url=detection.canonical, options=options)
    if isinstance(cookies, Mapping) and cookies:
        options.cookies.setdefault(Platform.BILIBILI.value, "; ".join(f"{k}={v}" for k, v in cookies.items()))
    raise EngineError(Reason.UNSUPPORTED, "B站 浏览器态只用于补 Cookie，解析交给原生引擎")


DEFAULT_HANDLERS: dict[Platform, Handler] = {
    Platform.DOUYIN: _douyin_handler,
    Platform.WECHAT: _wechat_handler,
    Platform.CHANNELS: _channels_handler,
    Platform.XIAOHONGSHU: _xhs_handler,
    Platform.BILIBILI: _bilibili_handler,
}


class BrowserEngine:
    """浏览器渲染 / 登录态引擎（id ``browser``）。"""

    id = "browser"
    label = "浏览器渲染"

    def __init__(self, handlers: Mapping[Any, Handler] | None = None) -> None:
        self._handlers: dict[str, Handler] = {}
        for key, handler in (handlers or DEFAULT_HANDLERS).items():
            self._handlers[getattr(key, "value", str(key)).lower()] = handler

    def supports(self, platform: Platform) -> bool:
        return platform in _BROWSER_REQUIRED and platform.value in self._handlers

    def parse(self, detection: Detection, options: ParseOptions) -> ParsedMediaBundle:
        platform = detection.platform
        if not options.allow_browser:
            raise EngineError(Reason.BROWSER_BUSY, "设置里关闭了浏览器解析")
        handler = self._handlers.get(platform.value)
        if handler is None:
            raise EngineError(Reason.UNSUPPORTED, f"{platform.label} 没有浏览器通道")
        try:
            payload = handler(detection, options)
        except EngineError:
            raise
        except ImportError as exc:
            raise EngineError(Reason.UNSUPPORTED, f"浏览器依赖缺失: {exc}") from exc
        except Exception as exc:  # noqa: BLE001
            raise EngineError(classify_error(exc), f"{platform.label} 浏览器解析失败: {exc}") from exc
        bundle = bundle_from_adapter(platform, payload, detection, options, engine=self.id)
        if not bundle.extras.get("prefer_original"):
            bundle.extras["prefer_original"] = options.prefer_original
        return bundle


class CaptureEngine:
    """视频号 ``capture://`` 播放采集引擎（id ``capture``）。"""

    id = "capture"
    label = "播放采集"

    def __init__(self, service: Any = None) -> None:
        self._service = service

    def _get_service(self) -> Any:
        if self._service is not None:
            return self._service
        try:  # pragma: no cover - real runtime
            from core.channels_capture import capture_service
        except Exception as exc:  # noqa: BLE001
            raise EngineError(Reason.UNSUPPORTED, f"采集服务不可用: {exc}") from exc
        self._service = capture_service
        return self._service

    def supports(self, platform: Platform) -> bool:
        return platform is Platform.CHANNELS

    def parse(self, detection: Detection, options: ParseOptions) -> ParsedMediaBundle:
        hit = detection.primary
        if hit is None or not str(hit.url).startswith("capture://"):
            raise EngineError(Reason.DECODE, "不是采集链接，本引擎只处理 capture:// 载荷")
        capture_id = str(hit.url).split("://", 1)[1]
        service = self._get_service()
        try:
            record = service.get(capture_id)
        except Exception as exc:  # noqa: BLE001
            raise EngineError(classify_error(exc), f"读取采集缓存失败: {exc}") from exc
        if not record:
            raise EngineError(Reason.DECODE, "采集记录不存在或已过期（默认保留 30 分钟）")

        payload = dict(record) if isinstance(record, Mapping) else getattr(record, "__dict__", {})
        url = (
            payload.get("video_url")
            or payload.get("url")
            or payload.get("play_url")
            or payload.get("src")
            or ""
        )
        if not url:
            raise EngineError(Reason.DECODE, "采集记录里没有视频地址")

        headers = headers_for(
            Platform.CHANNELS,
            kind="video",
            referer=str(payload.get("referer") or REFERERS[Platform.CHANNELS]),
            cookie=str(payload.get("cookie") or options.cookie_for(Platform.CHANNELS) or "") or None,
            extra={str(k): str(v) for k, v in dict(payload.get("headers") or {}).items() if v},
        )
        asset = MediaAsset(
            index=1,
            kind=AssetKind.VIDEO,
            url=str(url),
            filename=str(payload.get("filename") or payload.get("title") or "channels_capture") + ".mp4",
            mime="video/mp4",
            is_original=True,
            watermark=WatermarkStatus.ORIGINAL,
            http_headers=headers,
            allow_multiconn=False,
            decode_key=str(payload.get("decode_key") or payload.get("decodeKey") or "") or None,
            extras={"capture_id": capture_id, "captured_at": payload.get("captured_at")},
        )
        return ParsedMediaBundle(
            platform=Platform.CHANNELS,
            content_kind=ContentKind.VIDEO,
            work_id=str(payload.get("feed_id") or payload.get("work_id") or capture_id),
            title=str(payload.get("title") or "视频号作品"),
            author=str(payload.get("author") or payload.get("nickname") or ""),
            cover=payload.get("cover"),
            source_url=str(hit.url),
            canonical_url=str(payload.get("page_url") or hit.url),
            assets=[asset],
            engine=self.id,
            download_label="下载视频",
            extras={"capture_id": capture_id, "decode_key": asset.decode_key},
        )


__all__ = ["BrowserEngine", "CaptureEngine", "DEFAULT_HANDLERS", "_call_adaptive", "_passthrough"]
