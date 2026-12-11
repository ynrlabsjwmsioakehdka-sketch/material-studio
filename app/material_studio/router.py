"""Engine registry + 双引擎路由与 Fallback 状态机。

The router is the only public entry point the shells (PySide6 / Compose via the
HTTP bridge) are allowed to call.  It owns three policies:

1. **Mandatory adapter platforms** — 豆包 / 公众号 / 视频号 never fall back to
   yt-dlp; they only ever try 自研适配器（+ 浏览器渲染）。
2. **Verified-path platforms** — 抖音 / 小红书 / B站 try the verified direct
   path first and silently degrade to browser → native → sniff.
3. **Hardening** — every attempt is timed, every failure is turned into a stable
   reason code, and a bundle that violates the contract is rejected *before* it
   reaches the downloader.

Nothing here touches Qt, and nothing blocks: the caller runs ``route()`` inside
a worker thread (see ``app/material_studio/README`` for the thread model).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

from .contract import (
    ContractError,
    EngineRecord,
    ParsedMediaBundle,
    Platform,
    Reason,
    RouteDecision,
    RouteFailure,
    reason_text,
)
from .detect import Detection, Expander, detect, expand_short_links
from .engines.base import EngineError, EngineSpec, ParseOptions

PostProcessor = Callable[[ParsedMediaBundle, ParseOptions], ParsedMediaBundle]

#: 每个平台的引擎链（按顺序尝试，第一个成功即返回）。
DEFAULT_PLAN: dict[Platform, tuple[str, ...]] = {
    Platform.DOUYIN: ("material", "browser", "native", "sniff"),
    Platform.XIAOHONGSHU: ("material", "browser", "native", "sniff"),
    Platform.BILIBILI: ("material", "native", "browser", "sniff"),
    Platform.DOUBAO: ("material",),  # 强制自研适配器，不降级
    Platform.WECHAT: ("material", "browser"),  # 同为自研路径，browser=强制渲染正文
    Platform.CHANNELS: ("capture", "browser", "material"),
}

#: 没有识别到平台、但链接本身是媒体直链时使用。
DIRECT_PLAN: tuple[str, ...] = ("sniff",)

#: 这些原因码是不可降级的：链提前终止，避免把错误放大成多次请求。
FATAL_CODES = frozenset(
    {
        Reason.NO_URL.value,
        Reason.UNSUPPORTED.value,
        Reason.CAPTCHA.value,
        Reason.DRM.value,
        Reason.PROXY_PORT.value,
    }
)

#: 单平台整条链的总预算（毫秒），超出即返回最后一个失败码。
CHAIN_BUDGET_MS = {
    Platform.DOUBAO: 25_000,
    Platform.WECHAT: 30_000,
    Platform.CHANNELS: 45_000,
    Platform.BILIBILI: 40_000,
    Platform.DOUYIN: 30_000,
    Platform.XIAOHONGSHU: 30_000,
    Platform.UNKNOWN: 20_000,
}


@dataclass
class Router:
    """Compose engines into per-platform chains and run them."""

    engines: dict[str, EngineSpec] = field(default_factory=dict)
    plan: dict[Platform, tuple[str, ...]] = field(default_factory=lambda: dict(DEFAULT_PLAN))
    expander: Expander | None = None
    post_processor: PostProcessor | None = None
    budget_ms: dict[Platform, int] = field(default_factory=lambda: dict(CHAIN_BUDGET_MS))

    # -- registration ----------------------------------------------------
    def register(
        self,
        engine: Any,
        platforms: Iterable[Platform] | None = None,
        *,
        replace: bool = False,
    ) -> EngineSpec:
        engine_id = str(getattr(engine, "id", "") or "")
        if not engine_id:
            raise ValueError("engine 必须有非空 id")
        if engine_id in self.engines and not replace:
            raise ValueError(f"engine 已注册: {engine_id}")
        spec = EngineSpec(
            engine=engine,
            platforms=frozenset(platforms) if platforms is not None else None,
            label=str(getattr(engine, "label", engine_id)),
        )
        self.engines[engine_id] = spec
        return spec

    def register_all(self, engines: Iterable[Any]) -> "Router":
        for engine in engines:
            self.register(engine, replace=True)
        return self

    def get(self, engine_id: str) -> Any:
        spec = self.engines.get(engine_id)
        return spec.engine if spec else None

    # -- planning --------------------------------------------------------
    def plan_for(self, platform: Platform) -> tuple[str, ...]:
        chain = self.plan.get(platform, ())
        return tuple(engine_id for engine_id in chain if engine_id in self.engines)

    def capabilities(self) -> dict[str, Any]:
        rows = []
        for platform in Platform:
            if platform is Platform.UNKNOWN:
                continue
            chain = self.plan_for(platform)
            rows.append(
                {
                    "platform": platform.value,
                    "label": platform.label,
                    "accent": platform.accent,
                    "chain": list(chain),
                    "forced_adapter": platform in (Platform.DOUBAO, Platform.WECHAT, Platform.CHANNELS),
                    "supported": bool(chain),
                }
            )
        return {
            "platforms": rows,
            "engines": [
                {"id": spec.id, "label": spec.label, "platforms": sorted(
                    platform.value for platform in (spec.platforms or ())
                ) or ["*"]}
                for spec in self.engines.values()
            ],
        }

    # -- public API ------------------------------------------------------
    def detect(self, text: str) -> Detection:
        return detect(text)

    def route(
        self,
        payload: str | Detection,
        options: ParseOptions | None = None,
        *,
        expander: Expander | None = None,
        plan: Sequence[str] | None = None,
    ) -> RouteDecision:
        options = options or ParseOptions()
        detection = payload if isinstance(payload, Detection) else detect(payload)
        expand = expander or self.expander
        if expand is not None and detection.hits:
            detection = expand_short_links(detection, expand)

        platform = detection.platform
        if detection.is_empty:
            decision = RouteDecision(platform=Platform.UNKNOWN, chain=[], code=Reason.NO_URL.value)
            decision.detection = detection
            return decision

        if plan is not None:
            chain = tuple(engine_id for engine_id in plan if engine_id in self.engines)
        elif platform is Platform.UNKNOWN:
            chain = DIRECT_PLAN if detection.media_url else ()
        else:
            chain = self.plan_for(platform)

        decision = RouteDecision(platform=platform, chain=list(chain), detection=detection)
        if not chain:
            decision.code = Reason.UNSUPPORTED.value
            return decision

        started = time.monotonic()
        budget = self.budget_ms.get(platform, 30_000)
        last_code: str | None = None

        for engine_id in chain:
            if (time.monotonic() - started) * 1000 > budget:
                decision.history.append(
                    EngineRecord(engine=engine_id, outcome="skipped", code=Reason.TIMEOUT.value, detail="链路预算耗尽")
                )
                last_code = last_code or Reason.TIMEOUT.value
                break

            spec = self.engines[engine_id]
            if not spec.supports(platform) and not (platform is Platform.UNKNOWN and detection.media_url):
                decision.history.append(
                    EngineRecord(engine=engine_id, outcome="skipped", code=Reason.UNSUPPORTED.value, detail="平台不在引擎支持范围")
                )
                last_code = last_code or Reason.UNSUPPORTED.value
                continue

            attempt_start = time.monotonic()
            try:
                bundle = spec.engine.parse(detection, options)
                if not isinstance(bundle, ParsedMediaBundle):
                    raise EngineError(Reason.CONTRACT, f"{engine_id} 返回了 {type(bundle)!r}", degradable=False)
                bundle.validate()
            except EngineError as exc:
                elapsed = int((time.monotonic() - attempt_start) * 1000)
                decision.history.append(
                    EngineRecord(engine=engine_id, outcome="failed", code=exc.code, ms=elapsed, detail=exc.detail)
                )
                last_code = exc.code
                if not exc.degradable or exc.code in FATAL_CODES:
                    break
                continue
            except ContractError as exc:
                elapsed = int((time.monotonic() - attempt_start) * 1000)
                decision.history.append(
                    EngineRecord(engine=engine_id, outcome="rejected", code=Reason.CONTRACT.value, ms=elapsed, detail=str(exc))
                )
                last_code = Reason.CONTRACT.value
                continue
            except Exception as exc:  # noqa: BLE001 - a broken engine must not kill the chain
                elapsed = int((time.monotonic() - attempt_start) * 1000)
                decision.history.append(
                    EngineRecord(
                        engine=engine_id, outcome="crashed", code=Reason.EMPTY.value, ms=elapsed, detail=f"{type(exc).__name__}: {exc}"
                    )
                )
                last_code = Reason.EMPTY.value
                continue

            elapsed = int((time.monotonic() - attempt_start) * 1000)
            decision.history.append(EngineRecord(engine=engine_id, outcome="success", ms=elapsed))
            bundle.engine = engine_id
            bundle.degraded = any(record.outcome != "success" for record in decision.history)
            bundle.engine_history = [record.to_dict() for record in decision.history]
            if bundle.platform is Platform.UNKNOWN and detection.media_url:
                bundle.extras.setdefault("direct_media", True)
            if self.post_processor is not None:
                try:
                    processed = self.post_processor(bundle, options)
                    bundle = processed or bundle
                except Exception as exc:  # noqa: BLE001 - post-processing is additive
                    bundle.warnings.append(f"后处理失败：{exc}")
            decision.bundle = bundle
            decision.code = None
            decision.elapsed_ms = int((time.monotonic() - started) * 1000)
            return decision

        decision.code = last_code or Reason.EMPTY.value
        decision.elapsed_ms = int((time.monotonic() - started) * 1000)
        return decision

    def parse(
        self,
        payload: str | Detection,
        options: ParseOptions | None = None,
        **kwargs: Any,
    ) -> ParsedMediaBundle:
        decision = self.route(payload, options, **kwargs)
        if decision.bundle is None:
            raise RouteFailure(decision.code or Reason.EMPTY.value, decision)
        return decision.bundle

    def route_many(
        self,
        payloads: Iterable[str],
        options: ParseOptions | None = None,
        *,
        on_result: Callable[[str, RouteDecision], None] | None = None,
    ) -> list[RouteDecision]:
        """Sequential batch helper; the collector adds rate limiting on top."""

        results: list[RouteDecision] = []
        for item in payloads:
            decision = self.route(item, options)
            results.append(decision)
            if on_result is not None:
                on_result(item, decision)
        return results


def build_default_router(*, adapters: Mapping[Any, Any] | None = None) -> Router:
    """Assemble the production engine chain (no network is touched here)."""

    from .engines.browser import BrowserEngine, CaptureEngine
    from .engines.material import MaterialEngine
    from .engines.native import NativeEngine
    from .engines.sniff import SniffEngine

    router = Router()
    router.register(MaterialEngine(adapters=adapters))
    router.register(CaptureEngine())
    router.register(BrowserEngine())
    router.register(NativeEngine())
    router.register(SniffEngine())
    return router


__all__ = [
    "Router",
    "DEFAULT_PLAN",
    "DIRECT_PLAN",
    "FATAL_CODES",
    "CHAIN_BUDGET_MS",
    "build_default_router",
    "reason_text",
]
