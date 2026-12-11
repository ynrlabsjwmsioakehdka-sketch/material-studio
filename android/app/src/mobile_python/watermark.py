"""Android 兼容层：替换桌面端根目录的 ``watermark.py``。

桌面实现依赖 opencv + numpy + Pillow（本地去水印修复），这三个包在 APK 里体积
太大且 Chaquopy 轮子不全，所以手机端**不做本地去水印**：

* 抖音等平台的「原图直链」仍然优先拿无水印源；
* 拿不到原图时保持原样落盘（等价于桌面端「兜底失败保留原图」分支）；
* 保持函数签名一致，适配器代码不需要分叉。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class WatermarkDetection:
    detected: bool = False
    confidence: float = 0.0
    note: str = "android"


def open_image_bytes(content: bytes):
    """没有 Pillow 时不做解码，仅保留签名兼容。"""

    return content


def detect_douyin_watermark(image) -> WatermarkDetection:
    return WatermarkDetection(detected=False, confidence=0.0)


def remove_douyin_wallpaper_watermark(image):
    return image, False


def save_image_as_jpeg(
    content: bytes,
    output_path: str | Path,
    remove_watermark: bool = True,
    quality: int = 95,
) -> tuple[int, int]:
    """原样落盘（不重编码，避免二次压缩损失）。"""

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return (0, 0)
