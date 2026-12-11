"""解析引擎集合（Router 的插件位）。

Every engine implements the same one-method protocol::

    engine.id: str
    engine.parse(detection: Detection, options: ParseOptions) -> ParsedMediaBundle

and raises :class:`~app.material_studio.engines.base.EngineError` with a stable
reason code plus a ``degradable`` flag.  The router turns that flag into the
fallback decision, so an engine never needs to know what runs next.
"""

from .base import (
    ACCEPT_IMAGE,
    ACCEPT_VIDEO,
    REFERERS,
    UA,
    Engine,
    EngineError,
    EngineSpec,
    ParseOptions,
    Stopwatch,
    headers_for,
)
from .browser import BrowserEngine, CaptureEngine
from .material import MaterialEngine, bundle_from_adapter, classify_error
from .native import NativeEngine
from .sniff import SniffEngine

__all__ = [
    "ACCEPT_IMAGE",
    "ACCEPT_VIDEO",
    "REFERERS",
    "UA",
    "Engine",
    "EngineError",
    "EngineSpec",
    "ParseOptions",
    "Stopwatch",
    "headers_for",
    "MaterialEngine",
    "bundle_from_adapter",
    "classify_error",
    "BrowserEngine",
    "CaptureEngine",
    "NativeEngine",
    "SniffEngine",
    "build_engines",
]


def build_engines(*, adapters=None) -> list:
    """Return the five engines in chain order (material first)."""

    return [
        MaterialEngine(adapters=adapters),
        CaptureEngine(),
        BrowserEngine(),
        NativeEngine(),
        SniffEngine(),
    ]
