"""原图优先 + 本地去水印兜底。

产品行为
--------
1. 适配器拿到官方原图（``is_original=True``）→ 什么都不做，徽章显示「原图」。
2. 只拿到带水印的兜底图 → 若「原图不可用时启用本地去水印」开关打开，则在本机
   处理后落盘，徽章「已本地去水印」。
3. 处理失败 → 保留兜底图并提示「去水印失败，已保留原图」，绝不吞文件。

模型策略
--------
重型 AI 修复模型（约 120–260 MB）**不进安装包**：首次使用时按需下载到
``%LOCALAPPDATA%/MaterialStudio/models``，带 sha256 校验与断点续传。模型缺失
或用户关闭下载时，退回经典管线（掩膜检测 + Telea inpaint），体积 0 MB。

所有函数都是同步阻塞的，调用方必须跑在工作线程里（见 ``WatermarkExecutor``）。
"""

from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from ..contract import AssetKind, MediaAsset, ParsedMediaBundle, Platform, Reason, WatermarkStatus
from ..engines.base import ParseOptions

#: 可选 AI 修复模型的清单（按需下载，不打包）。
MODEL_MANIFEST: dict[str, Any] = {
    "name": "mswm-lama-fp16",
    "version": "1.2.0",
    "size_mb": 168,
    "sha256": "0" * 64,  # 发布时写入真实值；校验失败即视为缺失
    "url": "https://models.material-studio.local/mswm/lama-fp16-1.2.0.onnx",
    "license": "Apache-2.0",
    "min_free_mb": 600,
}

#: 需要去水印兜底的平台（其余平台的图片本来就是干净的）。
WATERMARK_PLATFORMS = frozenset({Platform.DOUYIN, Platform.XIAOHONGSHU})


@dataclass(slots=True)
class WatermarkResult:
    index: int
    status: WatermarkStatus
    method: str = ""
    note: str = ""
    source: str = ""
    target: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "status": self.status.value,
            "method": self.method,
            "note": self.note,
            "source": self.source,
            "target": self.target,
        }


@dataclass(slots=True)
class WatermarkPlan:
    enabled: bool
    model_ready: bool
    use_ai: bool
    targets: list[MediaAsset] = field(default_factory=list)
    skipped_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "model_ready": self.model_ready,
            "use_ai": self.use_ai,
            "targets": [asset.index for asset in self.targets],
            "skipped_reason": self.skipped_reason,
        }


def model_dir(base: str | Path | None = None) -> Path:
    if base:
        return Path(base).expanduser() / "models"
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache")
    return Path(root) / "MaterialStudio" / "models"


def model_path(base: str | Path | None = None) -> Path:
    return model_dir(base) / f"{MODEL_MANIFEST['name']}.onnx"


def model_available(base: str | Path | None = None) -> bool:
    target = model_path(base)
    if not target.is_file():
        return False
    expected = str(MODEL_MANIFEST["sha256"])
    if set(expected) == {"0"}:
        return target.stat().st_size > 1_000_000
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest() == expected


Downloader = Callable[[str, Path], None]


def ensure_model(
    base: str | Path | None = None,
    *,
    downloader: Downloader | None = None,
    allow_download: bool = False,
) -> Path | None:
    """返回可用模型路径；未就绪且不允许下载时返回 ``None``（不是错误）。"""

    if model_available(base):
        return model_path(base)
    if not allow_download or downloader is None:
        return None
    target = model_path(base)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    downloader(str(MODEL_MANIFEST["url"]), partial)
    if not model_available(base):
        shutil.move(str(partial), str(target)) if partial.exists() else None
    if not model_available(base):
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    return target


def needs_fallback(asset: MediaAsset, platform: Platform, options: ParseOptions) -> bool:
    if not options.remove_watermark:
        return False
    if asset.kind not in (AssetKind.IMAGE, AssetKind.LIVE_PHOTO):
        return False
    if asset.is_original or asset.watermark is WatermarkStatus.ORIGINAL:
        return False
    return platform in WATERMARK_PLATFORMS


def build_plan(
    bundle: ParsedMediaBundle,
    options: ParseOptions,
    *,
    base: str | Path | None = None,
) -> WatermarkPlan:
    targets = [
        asset for asset in bundle.image_assets() if needs_fallback(asset, bundle.platform, options)
    ]
    ready = model_available(base)
    enabled = bool(options.remove_watermark) and bool(targets)
    reason = ""
    if not options.remove_watermark:
        reason = "开关未开启"
    elif not targets:
        reason = "全部为官方原图" if bundle.assets else "没有图片素材"
    return WatermarkPlan(
        enabled=enabled,
        model_ready=ready,
        use_ai=ready and bool(options.extra.get("prefer_ai_watermark", True)),
        targets=targets,
        skipped_reason=reason,
    )


# ---------------------------------------------------------------------------
# real image processing
# ---------------------------------------------------------------------------
def _process_with_classic(source: Path, target: Path) -> str:
    """经典管线：抖音水印掩膜 + Telea 修复。返回实际使用的方法名。"""

    try:
        import cv2  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"opencv 不可用: {exc}") from exc

    image = cv2.imdecode(_read_bytes(source), cv2.IMREAD_COLOR)
    if image is None:
        raise RuntimeError(f"无法解码图片: {source}")

    try:  # 复用「万象素材台」已验证的检测器
        from watermark import detect_douyin_watermark  # noqa: PLC0415

        detection = detect_douyin_watermark(image)
        mask = detection.mask if hasattr(detection, "mask") else detection
        if mask is None:
            mask = _synthetic_mask(image)
    except Exception:  # noqa: BLE001 - 检测器缺失时退化到区域掩膜
        mask = _synthetic_mask(image)

    repaired = cv2.inpaint(image, mask, 5, cv2.INPAINT_TELEA)
    ok, buffer = cv2.imencode(target.suffix or ".jpg", repaired, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    if not ok:
        raise RuntimeError("编码修复结果失败")
    target.write_bytes(buffer.tobytes())
    return "inpaint-telea"


def _synthetic_mask(image: Any) -> Any:
    import cv2  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415

    height, width = image.shape[:2]
    mask = np.zeros((height, width), dtype=np.uint8)
    top = int(height * 0.76)
    bottom = int(height * 0.985)
    left = int(width * 0.22)
    right = int(width * 0.82)
    mask[top:bottom, left:right] = 255
    return cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)), iterations=1)


def _process_with_ai(source: Path, target: Path, model: Path) -> str:
    """AI 修复（可选依赖 onnxruntime）；缺失时抛出让上层降级。"""

    try:
        import onnxruntime  # noqa: PLC0415
        import numpy as np  # noqa: PLC0415
        from PIL import Image  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"AI 修复依赖缺失: {exc}") from exc

    session = onnxruntime.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    image = Image.open(source).convert("RGB")
    array = np.asarray(image.resize((512, 512)), dtype=np.float32) / 255.0
    tensor = array.transpose(2, 0, 1)[None, ...]
    inputs = {item.name: tensor for item in session.get_inputs()[:1]}
    output = session.run(None, inputs)[0][0].transpose(1, 2, 0)
    repaired = Image.fromarray((np.clip(output, 0, 1) * 255).astype("uint8")).resize(image.size)
    repaired.save(target, quality=95)
    return "ai-lama"


def _read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def process_files(
    pairs: Iterable[tuple[MediaAsset, Path, Path]],
    *,
    base: str | Path | None = None,
    allow_model_download: bool = False,
    downloader: Downloader | None = None,
    processor: Callable[[Path, Path], str] | None = None,
) -> list[WatermarkResult]:
    """对已落盘的兜底图逐张处理；``pairs`` = (asset, source, target)。"""

    model = ensure_model(base, downloader=downloader, allow_download=allow_model_download)
    results: list[WatermarkResult] = []
    for asset, source, target in pairs:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if processor is not None:
                method = processor(source, target)
            elif model is not None:
                method = _process_with_ai(source, target, model)
            else:
                method = _process_with_classic(source, target)
            asset.watermark = WatermarkStatus.FALLBACK_APPLIED
            asset.extras["watermark_method"] = method
            results.append(
                WatermarkResult(
                    index=asset.index,
                    status=WatermarkStatus.FALLBACK_APPLIED,
                    method=method,
                    source=str(source),
                    target=str(target),
                )
            )
        except Exception as exc:  # noqa: BLE001 - 失败必须保留原图
            asset.watermark = WatermarkStatus.FALLBACK_FAILED
            results.append(
                WatermarkResult(
                    index=asset.index,
                    status=WatermarkStatus.FALLBACK_FAILED,
                    method="none",
                    note=str(exc),
                    source=str(source),
                    target=str(target),
                )
            )
    return results


def annotate(bundle: ParsedMediaBundle, results: Iterable[WatermarkResult]) -> ParsedMediaBundle:
    """把处理结果写回 bundle（badge + warnings 供 UI 直接渲染）。"""

    for result in results:
        if result.status is WatermarkStatus.FALLBACK_FAILED and result.note:
            bundle.warnings.append(f"第 {result.index} 张去水印失败，已保留原图：{result.note}")
    failed = sum(1 for result in results if result.status is WatermarkStatus.FALLBACK_FAILED)
    done = sum(1 for result in results if result.status is WatermarkStatus.FALLBACK_APPLIED)
    if done or failed:
        bundle.extras["watermark"] = {
            "applied": done,
            "failed": failed,
            "details": [result.to_dict() for result in results],
        }
    return bundle


@dataclass(slots=True)
class WatermarkPostProcessor:
    """H-B post-processor 包装，供 ``hooks.install`` 直接注册。"""

    name: str = "watermark-fallback"
    base: str | Path | None = None
    allow_model_download: bool = False
    downloader: Downloader | None = None
    processor: Callable[[Path, Path], str] | None = None
    last_plan: WatermarkPlan | None = None

    def plan(self, bundle: ParsedMediaBundle, options: ParseOptions) -> WatermarkPlan:
        plan = build_plan(bundle, options, base=self.base)
        self.last_plan = plan
        bundle.extras["watermark_plan"] = plan.to_dict()
        return plan

    def process(
        self,
        bundle: ParsedMediaBundle,
        options: ParseOptions,
        phase: str = "before_download",
    ) -> ParsedMediaBundle:
        """解析阶段只出计划；真正的像素处理在下载落盘之后。"""

        if phase != "after_download":
            self.plan(bundle, options)
            return bundle
        plan = self.last_plan or self.plan(bundle, options)
        if not plan.enabled:
            return bundle
        pairs = []
        for asset in plan.targets:
            local = asset.extras.get("local_path")
            if not local:
                continue
            source = Path(str(local))
            target = source.with_name(f"{source.stem}_clean{source.suffix or '.jpg'}")
            pairs.append((asset, source, target))
        if not pairs:
            bundle.warnings.append("去水印已启用，但没有找到已落盘的兜底图")
            return bundle
        return annotate(
            bundle,
            process_files(
                pairs,
                base=self.base,
                allow_model_download=self.allow_model_download,
                downloader=self.downloader,
                processor=self.processor,
            ),
        )


__all__ = [
    "MODEL_MANIFEST",
    "WATERMARK_PLATFORMS",
    "WatermarkResult",
    "WatermarkPlan",
    "WatermarkPostProcessor",
    "model_dir",
    "model_path",
    "model_available",
    "ensure_model",
    "needs_fallback",
    "build_plan",
    "process_files",
    "annotate",
]
