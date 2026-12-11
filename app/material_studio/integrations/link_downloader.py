"""接入层：把 material_studio 挂到现有 Flask 桌面壳上。

三个接缝，全部集中在这一个文件里，方便跟着上游一起升级：

1. :class:`BridgeAdapter` —— 长得像 ``PlatformAdapter``，可以塞进现有
   ``AdapterRegistry`` 和 ``TaskManager``，但内部走统一契约 + 通用下载器；
2. :func:`bundle_to_parsed` / :func:`parsed_to_bundle` —— 新旧数据形状互转；
3. :func:`install` —— 注册 Flask 蓝图（``web_api``）与 RouterHook。

原则：**原版 ``main.py`` / 适配器一行不用改**，需要接入时只加一行
``from app.material_studio.integrations import install; install(app)``。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ..contract import (
    AssetKind,
    ContentKind,
    MediaAsset,
    ParsedMediaBundle,
    Platform,
    Reason,
    WatermarkStatus,
)
from ..detect import detect
from ..download import AssetDownloader, attach_local_paths, download_bundle
from ..engines.base import ParseOptions
from ..engines.material import bundle_from_adapter
from ..hooks import HOOKS, install as install_hook
from ..router import Router, build_default_router

#: 平台枚举 → 现有适配器的 ``platform_id``。
PLATFORM_IDS: dict[Platform, str] = {
    Platform.DOUYIN: "douyin",
    Platform.BILIBILI: "bilibili",
    Platform.DOUBAO: "doubao",
    Platform.WECHAT: "wechat",
    Platform.XIAOHONGSHU: "xiaohongshu",
    Platform.CHANNELS: "channels",
}

#: 现有适配器解析结果里可能出现的字段 → 素材列表。
_ASSET_KEYS = ("assets", "medias", "items", "images", "photos", "files", "videos")


def adapter_id(platform: Platform | str) -> str:
    if isinstance(platform, Platform):
        return PLATFORM_IDS.get(platform, platform.value)
    return PLATFORM_IDS.get(Platform(str(platform)), str(platform))


def platform_of(value: Any) -> Platform:
    text = getattr(value, "platform_id", None) or getattr(value, "platform", None) or value
    text = str(text or "").lower()
    for member in Platform:
        if member.value == text:
            return member
    for member, pid in PLATFORM_IDS.items():
        if pid == text:
            return member
    return Platform.UNKNOWN


# ---------------------------------------------------------------------------
# 数据形状互转
# ---------------------------------------------------------------------------
def bundle_to_parsed(bundle: ParsedMediaBundle) -> dict[str, Any]:
    """契约 → 现有适配器/下载器的 ``parsed`` 字典（尽量填满老字段）。"""

    assets = [
        {
            "url": asset.url,
            "backup_urls": list(asset.backup_urls),
            "type": asset.kind.value,
            "kind": asset.kind.value,
            "headers": dict(asset.http_headers),
            "allow_multiconn": asset.allow_multiconn,
            "filename": asset.filename,
            "preview_url": asset.preview_url,
            "decode_key": asset.decode_key,
        }
        for asset in bundle.assets
    ]
    content_type = {
        ContentKind.VIDEO: "video",
        ContentKind.NOTE: "note",
        ContentKind.ARTICLE: "article",
        ContentKind.MIXED: "note",
        ContentKind.COLLECTION: "collection",
    }.get(bundle.content_kind, "note")

    parsed: dict[str, Any] = {
        "platform": adapter_id(bundle.platform),
        "content_type": content_type,
        "title": bundle.title,
        "author": bundle.author,
        "work_id": bundle.work_id,
        "aweme_id": bundle.work_id,
        "source_url": bundle.source_url,
        "assets": assets,
        "cover": bundle.cover,
        "engine": bundle.engine,
        "warnings": list(bundle.warnings),
        "download_label": bundle.download_label,
        "_material_bundle": bundle.to_dict(),
        "_request_headers": dict(bundle.assets[0].http_headers) if bundle.assets else {},
    }
    if bundle.archive is not None:
        parsed["article"] = {
            "markdown": bundle.archive.markdown,
            "html": bundle.archive.html,
            "cover_url": bundle.archive.cover_url,
            "published_at": bundle.archive.published_at,
            "title": bundle.archive.title or bundle.title,
            "author": bundle.archive.author or bundle.author,
        }
    return parsed


def parsed_to_bundle(
    parsed: Mapping[str, Any],
    *,
    options: ParseOptions | None = None,
    platform: Platform | str | None = None,
) -> ParsedMediaBundle:
    """现有适配器的 ``parsed`` → 契约（给老链路的结果补统一出口）。"""

    target = platform_of(platform if platform is not None else parsed.get("platform"))
    source = str(parsed.get("source_url") or parsed.get("canonical_url") or parsed.get("url") or "")
    detection = detect(source) if source else detect("")
    return bundle_from_adapter(
        target, dict(parsed), detection, options or ParseOptions(), engine="adapter"
    )


def _bundle_from_parsed(parsed: Mapping[str, Any]) -> ParsedMediaBundle | None:
    payload = parsed.get("_material_bundle")
    if isinstance(payload, Mapping):
        try:
            return ParsedMediaBundle.from_dict(dict(payload))
        except Exception:  # noqa: BLE001 - 脏数据就退回重建
            return None
    if parsed.get("assets"):
        return parsed_to_bundle(parsed)
    return None


# ---------------------------------------------------------------------------
# 通用下载适配器
# ---------------------------------------------------------------------------
@dataclass
class BridgeAdapter:
    """满足 ``PlatformAdapter`` 形状的薄适配器（可注册进现有 registry）。

    ``download`` 优先复用原平台适配器；原适配器不存在或抛错时，回落到
    通用下载器 + 后处理。这样新平台能跑，老平台不改行为。
    """

    platform: Platform = Platform.UNKNOWN
    registry: Any = None
    router: Router | None = None
    downloader: AssetDownloader | None = None
    prefer_native: bool = False

    # -- PlatformAdapter 表面 --------------------------------------------
    @property
    def platform_id(self) -> str:
        return adapter_id(self.platform)

    @property
    def name(self) -> str:
        return self.platform.label

    @property
    def folder_name(self) -> str:
        return self.platform.folder

    @property
    def short_name(self) -> str:
        return self.platform.label

    description = ""
    placeholder = ""
    accent = "#111111"
    download_label = "下载全部素材"
    supports_batch = False
    options: list[dict[str, Any]] = field(default_factory=list)

    def public_info(self) -> dict[str, Any]:
        return {
            "id": self.platform_id,
            "name": self.name,
            "short_name": self.short_name,
            "description": self.description,
            "placeholder": self.placeholder,
            "accent": self.accent,
            "download_label": self.download_label,
            "supports_batch": self.supports_batch,
            "options": self.options,
        }

    def can_handle(self, text: str) -> bool:
        return self._active_router().detect(text).platform is self.platform

    def parse(self, share_text: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        opts = ParseOptions()
        for key in ("prefer_original", "remove_watermark", "save_article", "download_audio", "quality", "source_mode"):
            if isinstance(options, Mapping) and key in options:
                setattr(opts, key, options[key])
        if isinstance(options, Mapping) and options.get("output_dir"):
            opts.output_dir = str(options["output_dir"])
        bundle = self._active_router().route(share_text, opts).bundle
        if bundle is None:
            raise ValueError("没有可下载素材（所有解析引擎都没命中）")
        return bundle_to_parsed(bundle)

    def download(self, parsed: dict[str, Any], output_dir: Path, options: dict[str, Any], task: Any) -> Path:
        options = dict(options or {})
        if self.prefer_native:
            native = self._native_adapter()
            if native is not None:
                try:
                    return native.download(parsed, output_dir, options, task)
                except Exception:  # noqa: BLE001 - 原生失败就回落
                    pass
        bundle = _bundle_from_parsed(parsed)
        if bundle is None:
            raise ValueError("解析结果缺少素材信息")
        return self.download_bundle(bundle, output_dir, options, task)

    # -- 真正干活的部分 ---------------------------------------------------
    def download_bundle(
        self,
        bundle: ParsedMediaBundle,
        output_dir: Path | str,
        options: Mapping[str, Any] | None = None,
        task: Any = None,
    ) -> Path:
        from ..postprocess.archive import write_article_package
        from ..postprocess.naming import ensure_writable
        from ..postprocess.watermark import annotate, process_files

        options = dict(options or {})
        root = Path(output_dir)
        check = ensure_writable(root)
        if not check.ok:
            raise RuntimeError(check.message)

        def progress(done: int, total: int) -> None:
            if task is None:
                return
            percent = min(98, int(done / total * 100)) if total else 0
            task.update(percent=percent, downloaded_bytes=done, total_bytes=total)

        downloader = self.downloader or AssetDownloader(progress=progress)
        if self.downloader is None:
            downloader.progress = progress
        results = download_bundle(bundle, root, downloader=downloader)
        for result in results:
            if task is not None:
                if result.ok and result.path is not None:
                    task.add_file(result.path)
                elif result.note:
                    task.add_warning(f"第 {result.index} 项失败：{result.note}")
        attach_local_paths(bundle, results)

        if bundle.archive is not None and (options.get("save_article", True)):
            from ..postprocess.archive import relative as _relative

            by_index = {result.index: result for result in results if result.ok and result.path is not None}
            image_map: dict[str, str] = {}
            file_entries: list[tuple[MediaAsset, str]] = []
            for asset in bundle.assets:
                outcome = by_index.get(asset.index)
                if outcome is None or outcome.path is None:
                    continue
                rel = _relative(root, outcome.path)
                file_entries.append((asset, rel))
                if asset.kind in (AssetKind.IMAGE, AssetKind.LIVE_PHOTO):
                    image_map[asset.url] = rel
                    if asset.preview_url:
                        image_map.setdefault(asset.preview_url, rel)
            package = write_article_package(
                bundle,
                root,
                image_map=image_map,
                files=file_entries,
            )
            if task is not None:
                for path in (package.markdown, package.html, package.manifest):
                    if path is not None:
                        task.add_file(path)

        if options.get("remove_watermark", True):
            pairs = _watermark_pairs(bundle)
            if pairs:
                outcomes = process_files(
                    pairs,
                    processor=options.get("watermark_processor"),
                )
                annotate(bundle, outcomes)
                for outcome in outcomes:
                    if outcome.status.value.startswith("fallback") and task is not None:
                        task.add_warning(outcome.note)

        if task is not None:
            task.update(percent=99, current="写入清单")
        return root

    # -- helpers ---------------------------------------------------------
    def _active_router(self) -> Router:
        return self.router or build_default_router()

    def _native_adapter(self) -> Any:
        if self.registry is None:
            return None
        try:
            return self.registry.get(self.platform_id)
        except Exception:  # noqa: BLE001 - 没注册就是没有
            return None


def _watermark_pairs(bundle: ParsedMediaBundle) -> list[tuple[MediaAsset, Path, Path]]:
    """(asset, 原图, 修复图) —— 只有落盘成功、且确实是兜底图的才排队。"""

    pairs: list[tuple[MediaAsset, Path, Path]] = []
    for asset in bundle.assets:
        if asset.kind not in (AssetKind.IMAGE, AssetKind.LIVE_PHOTO):
            continue
        local = asset.extras.get("local_path")
        if not local:
            continue
        source = Path(str(local))
        if not source.is_file():
            continue
        if asset.is_original or asset.watermark not in (
            WatermarkStatus.ORIGINAL,
            WatermarkStatus.SKIPPED,
        ):
            continue
        pairs.append((asset, source, source.with_name(f"{source.stem}_clean{source.suffix}")))
    return pairs


# ---------------------------------------------------------------------------
# 安装入口
# ---------------------------------------------------------------------------
def install(
    flask_app: Any = None,
    *,
    registry: Any = None,
    router: Router | None = None,
    hooks: Any = None,
    url_prefix: str = "/api/material",
    with_hooks: bool = True,
) -> Router:
    """把蓝图 + Hook 装上；重复调用无副作用。"""

    active = router or build_default_router()
    if with_hooks:
        from ..hooks import HookRegistry

        hook_registry = hooks if hooks is not None else HOOKS
        active_hooks = getattr(active, "hooks", None)
        if not isinstance(active_hooks, HookRegistry):
            active_hooks = hook_registry
        posts = [getattr(item, "name", "") for item in active_hooks.posts("before_download")]
        try:
            from ..postprocess.watermark import WatermarkPostProcessor

            if "watermark-fallback" not in posts:
                active_hooks.add_post(WatermarkPostProcessor(), phase="before_download")
        except Exception:  # noqa: BLE001 - 后处理缺失不影响路由
            pass
        active.post_processor = lambda bundle, options: active_hooks.run_post(bundle, options, "before_download")
        try:
            active.hooks = active_hooks  # type: ignore[attr-defined]
        except AttributeError:  # pragma: no cover
            pass
        install_hook(active, registry=hook_registry)
    if flask_app is not None:
        from ..web_api import build_blueprint

        blueprint = build_blueprint(router=active, registry=registry)
        name = blueprint.name

        def _rules() -> list[Any]:
            url_map = getattr(flask_app, "url_map", None)
            iterator = getattr(url_map, "iter_rules", None)
            if callable(iterator):
                try:
                    return list(iterator())
                except Exception:  # noqa: BLE001 - 允许测试替身
                    return []
            return []

        already = any(
            str(getattr(rule, "endpoint", "")).startswith(name + ".") for rule in _rules()
        )
        if not already:
            flask_app.register_blueprint(blueprint, url_prefix=url_prefix)
    return active


def describe_capabilities(router: Router | None = None, registry: Any = None) -> dict[str, Any]:
    active = router or build_default_router()
    table = active.capabilities()
    adapters: list[dict[str, Any]] = []
    if registry is not None:
        try:
            adapters = registry.public_platforms()
        except Exception:  # noqa: BLE001
            adapters = []
    return {"router": table, "adapters": adapters, "platforms": [p.value for p in Platform]}


__all__ = [
    "PLATFORM_IDS",
    "adapter_id",
    "platform_of",
    "bundle_to_parsed",
    "parsed_to_bundle",
    "BridgeAdapter",
    "install",
    "describe_capabilities",
]
