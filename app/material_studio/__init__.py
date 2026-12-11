"""万象素材台 · 接入层（Material Studio integration layer）。

这一层**不碰** ``link-downloader`` 的界面与下载器，只做三件事：

1. **识别与路由**：给一段分享文本，判断平台、选引擎链、产出统一契约；
2. **后处理**：统一命名/目录、原图优先、去水印兜底、公众号图文包；
3. **批量**：采集助手的串行队列、限流、断点续跑。

典型用法（PC 端与 Android/Chaquopy 端都一样）::

    from material_studio import parse_text, ParseOptions

    bundle = parse_text("3.14 复制打开抖音 ... https://v.douyin.com/xxxx/ ...")
    for asset in bundle.assets:
        print(asset.kind, asset.url, asset.allow_multiconn)

装进主程序（只做一次，重复调用无副作用）::

    from material_studio import install
    install()                       # 注册 RouterHook 到 HOOKS 单例

与 `gui.py` / `core.py` 的耦合点全部集中在 ``integrations.link_downloader``，
方便同步上游更新时只改一个文件。
"""

from __future__ import annotations

from typing import Any

from .contract import (
    SCHEMA_VERSION,
    ArticleArchive,
    AssetKind,
    ContentKind,
    ContractError,
    EngineRecord,
    MediaAsset,
    ParsedMediaBundle,
    Platform,
    Reason,
    RouteDecision,
    RouteFailure,
    WatermarkStatus,
    reason_text,
)
from .detect import Detection, UrlHit, detect, detect_url, extract_urls, match_url, normalize_text
from .engines.base import EngineError, EngineSpec, ParseOptions
from .hooks import HOOKS, HookRegistry, PlatformRouterHook, install as install_hook
from .router import DEFAULT_PLAN, Router, build_default_router

__version__ = "1.0.0"
__all__ = [
    "SCHEMA_VERSION",
    "__version__",
    "ArticleArchive",
    "AssetKind",
    "ContentKind",
    "ContractError",
    "EngineRecord",
    "MediaAsset",
    "ParsedMediaBundle",
    "Platform",
    "Reason",
    "RouteDecision",
    "RouteFailure",
    "WatermarkStatus",
    "reason_text",
    "Detection",
    "UrlHit",
    "detect",
    "detect_url",
    "extract_urls",
    "match_url",
    "normalize_text",
    "EngineError",
    "EngineSpec",
    "ParseOptions",
    "HOOKS",
    "HookRegistry",
    "PlatformRouterHook",
    "install_hook",
    "DEFAULT_PLAN",
    "Router",
    "build_default_router",
    "build_router",
    "parse_text",
    "install",
    "capabilities",
]


def build_router(
    adapters: Any = None,
    *,
    with_hooks: bool = True,
    registry: HookRegistry | None = None,
) -> Router:
    """构造默认路由：material / capture / browser / native / sniff 五引擎。

    ``router.post_processor`` 在契约里是「一个可调用对象」，所以这里把
    :class:`HookRegistry` 包成一个函数；需要增删后处理时改 ``router.hooks``。
    """

    router = build_default_router(adapters=adapters)
    hooks = registry if registry is not None else HOOKS
    if with_hooks:
        existing = {getattr(item, "name", type(item).__name__) for item in hooks.posts("before_download")}
        for processor in _default_processors():
            if getattr(processor, "name", type(processor).__name__) in existing:
                continue
            hooks.add_post(processor, phase="before_download")
    router.post_processor = lambda bundle, options: hooks.run_post(bundle, options, "before_download")
    try:
        router.hooks = hooks  # type: ignore[attr-defined]
    except AttributeError:  # pragma: no cover - 未来改成 slots 时退化
        pass
    return router


def _default_processors() -> list[Any]:
    from .postprocess.watermark import WatermarkPostProcessor

    return [WatermarkPostProcessor()]


def parse_text(
    text: str,
    options: ParseOptions | None = None,
    *,
    router: Router | None = None,
    adapters: Any = None,
) -> ParsedMediaBundle:
    """一段文本 → 统一契约。失败抛 :class:`RouteFailure`（带 code）。"""

    active = router or build_router(adapters=adapters)
    decision = active.route(text, options or ParseOptions())
    if decision.bundle is None:
        raise RouteFailure(decision.code or Reason.CONTRACT.value, decision)
    return decision.bundle


def install(
    router: Router | None = None,
    *,
    registry: HookRegistry | None = None,
    platforms: Any = None,
    posts: bool = True,
    adapters: Any = None,
) -> PlatformRouterHook:
    """把接入层注册到 ``HOOKS``（幂等，可按需限定平台）。"""

    active = router or build_router(adapters=adapters, with_hooks=posts)
    return install_hook(active, registry=registry or HOOKS, platforms=platforms)


def capabilities(router: Router | None = None) -> dict[str, Any]:
    """平台 × 引擎能力表，供设置页/诊断面板展示。"""

    active = router or build_router()
    table = active.capabilities()
    table["version"] = __version__
    table["schema"] = SCHEMA_VERSION
    return table
