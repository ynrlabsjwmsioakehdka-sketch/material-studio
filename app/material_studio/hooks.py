"""非侵入式挂载点：Router Hook 与 Post-Processor Hook。

``link-downloader`` 的 ``gui.py`` / ``core.py`` 只增加三处一行调用（见 PRD
§4.4 H-A / H-B / H-C），所有新能力都住在这些 hook 里：

    H-A  入口路由      RouterHookRegistry  -> 谁负责这条链接（material / native）
    H-B  下载前处理    post(bundle, "before_download")  -> 去水印、归档、目录校验
    H-C  下载后处理    post(bundle, "after_download")   -> manifest、封面、通知

设计约束
--------
* hook 抛异常永远不能打断主流程（逐个隔离 + 记录 warning）。
* hook 按 ``priority`` 升序执行（数字小的先跑），同优先级按注册顺序。
* 注册/注销是线程安全的（UI 设置页可能在下载线程运行时改开关）。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Protocol, runtime_checkable

from .contract import ParsedMediaBundle, Platform
from .detect import Detection
from .engines.base import ParseOptions

PHASES = ("after_parse", "before_download", "after_download")


@runtime_checkable
class RouterHook(Protocol):
    """H-A：能在主输入框之前接管一条链接。"""

    name: str

    def match(self, text: str, detection: Detection | None = None) -> bool: ...

    def parse(self, text: str, options: ParseOptions) -> ParsedMediaBundle: ...


@runtime_checkable
class PostProcessor(Protocol):
    """H-B / H-C：拿到 bundle 后的增强步骤。"""

    name: str

    def process(
        self,
        bundle: ParsedMediaBundle,
        options: ParseOptions,
        phase: str = "before_download",
    ) -> ParsedMediaBundle: ...


@dataclass(slots=True)
class HookRecord:
    name: str
    priority: int
    phase: str = ""
    calls: int = 0
    failures: int = 0
    last_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "priority": self.priority,
            "phase": self.phase,
            "calls": self.calls,
            "failures": self.failures,
            "last_error": self.last_error,
        }


@dataclass
class HookRegistry:
    """Ordered, isolated hook lists. One instance per application process."""

    _routers: list[tuple[int, int, RouterHook]] = field(default_factory=list)
    _posts: list[tuple[int, int, str, PostProcessor]] = field(default_factory=list)
    _callbacks: dict[str, list[Callable[..., None]]] = field(default_factory=dict)
    _records: dict[str, HookRecord] = field(default_factory=dict)
    _lock: threading.RLock = field(default_factory=threading.RLock)
    _seq: int = 0

    # -- registration ----------------------------------------------------
    def _next(self) -> int:
        self._seq += 1
        return self._seq

    def add_router(self, hook: RouterHook, *, priority: int = 100) -> HookRecord:
        with self._lock:
            self._routers.append((priority, self._next(), hook))
            self._routers.sort(key=lambda item: (item[0], item[1]))
            return self._record(getattr(hook, "name", type(hook).__name__), priority)

    def add_post(
        self,
        processor: PostProcessor,
        *,
        phase: str = "before_download",
        priority: int = 100,
    ) -> HookRecord:
        if phase not in PHASES:
            raise ValueError(f"未知 phase: {phase}")
        with self._lock:
            self._posts.append((priority, self._next(), phase, processor))
            self._posts.sort(key=lambda item: (item[0], item[1]))
            return self._record(getattr(processor, "name", type(processor).__name__), priority, phase)

    def add_callback(self, event: str, callback: Callable[..., None]) -> None:
        with self._lock:
            self._callbacks.setdefault(event, []).append(callback)

    def remove(self, name: str) -> bool:
        with self._lock:
            before = len(self._routers) + len(self._posts)
            self._routers = [item for item in self._routers if getattr(item[2], "name", "") != name]
            self._posts = [item for item in self._posts if getattr(item[3], "name", "") != name]
            self._records.pop(name, None)
            return len(self._routers) + len(self._posts) != before

    def clear(self) -> None:
        with self._lock:
            self._routers.clear()
            self._posts.clear()
            self._callbacks.clear()
            self._records.clear()

    # -- inspection ------------------------------------------------------
    def _record(self, name: str, priority: int, phase: str = "") -> HookRecord:
        record = self._records.get(name)
        if record is None:
            record = HookRecord(name=name, priority=priority, phase=phase)
            self._records[name] = record
        return record

    @property
    def routers(self) -> list[RouterHook]:
        with self._lock:
            return [item[2] for item in self._routers]

    def posts(self, phase: str | None = None) -> list[PostProcessor]:
        with self._lock:
            return [item[3] for item in self._posts if phase is None or item[2] == phase]

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [record.to_dict() for record in self._records.values()]

    # -- execution -------------------------------------------------------
    def find_router(self, text: str, detection: Detection | None = None) -> RouterHook | None:
        for hook in self.routers:
            try:
                if hook.match(text, detection) if _accepts_two(hook.match) else hook.match(text):
                    return hook
            except Exception as exc:  # noqa: BLE001
                self._fail(getattr(hook, "name", type(hook).__name__), exc)
        return None

    def run_router(
        self,
        text: str,
        options: ParseOptions,
        *,
        fallback: Callable[[str, ParseOptions], ParsedMediaBundle] | None = None,
        detection: Detection | None = None,
    ) -> ParsedMediaBundle:
        hook = self.find_router(text, detection)
        if hook is not None:
            name = getattr(hook, "name", type(hook).__name__)
            try:
                bundle = hook.parse(text, options)
                self._ok(name)
                return bundle
            except Exception as exc:  # noqa: BLE001 - 降级而不是崩溃
                self._fail(name, exc)
                if fallback is None:
                    raise
        if fallback is None:
            raise RuntimeError("没有可用的 RouterHook，也没有提供 fallback")
        return fallback(text, options)

    def run_post(
        self,
        bundle: ParsedMediaBundle,
        options: ParseOptions,
        *,
        phase: str = "before_download",
    ) -> ParsedMediaBundle:
        current = bundle
        for processor in self.posts(phase):
            name = getattr(processor, "name", type(processor).__name__)
            try:
                result = processor.process(current, options, phase)
                if isinstance(result, ParsedMediaBundle):
                    current = result
                self._ok(name)
            except Exception as exc:  # noqa: BLE001
                self._fail(name, exc)
                current.warnings.append(f"{name} 处理失败：{exc}")
        return current

    def emit(self, event: str, *args: Any, **kwargs: Any) -> None:
        for callback in list(self._callbacks.get(event, [])):
            try:
                callback(*args, **kwargs)
            except Exception:  # noqa: BLE001 - UI callbacks are best effort
                continue

    # -- counters --------------------------------------------------------
    def _ok(self, name: str) -> None:
        with self._lock:
            record = self._records.setdefault(name, HookRecord(name=name, priority=100))
            record.calls += 1

    def _fail(self, name: str, exc: BaseException) -> None:
        with self._lock:
            record = self._records.setdefault(name, HookRecord(name=name, priority=100))
            record.calls += 1
            record.failures += 1
            record.last_error = f"{type(exc).__name__}: {exc}"


def _accepts_two(method: Callable[..., Any]) -> bool:
    try:
        import inspect

        params = [
            param
            for param in inspect.signature(method).parameters.values()
            if param.kind in (param.POSITIONAL_ONLY, param.POSITIONAL_OR_KEYWORD)
        ]
        return len(params) >= 2
    except (TypeError, ValueError):  # pragma: no cover
        return False


#: 进程级单例，桌面端在 ``main.py`` 里注册，Android 端通过 HTTP bridge 复用。
HOOKS = HookRegistry()


@dataclass(slots=True)
class PlatformRouterHook:
    """把 Router 包装成 H-A hook —— 这是与 ``link-downloader`` 的唯一接缝。"""

    router: Any
    name: str = "material-studio-router"
    platforms: frozenset[Platform] = frozenset()
    priority: int = 50

    def match(self, text: str, detection: Detection | None = None) -> bool:
        found = detection or self.router.detect(text)
        if found.is_empty:
            return False
        if self.platforms and not (set(found.platforms()) & set(self.platforms)):
            return False
        return True

    def parse(self, text: str, options: ParseOptions) -> ParsedMediaBundle:
        return self.router.parse(text, options)


def install(
    router: Any,
    registry: HookRegistry | None = None,
    *,
    platforms: Iterable[Platform] | None = None,
    posts: Mapping[str, Iterable[PostProcessor]] | None = None,
) -> HookRegistry:
    """Idempotent wiring used by ``main.py`` and by the tests."""

    hooks = registry or HOOKS
    name = PlatformRouterHook(router, platforms=frozenset(platforms or ())).name
    if not any(getattr(hook, "name", "") == name for hook in hooks.routers):
        hooks.add_router(
            PlatformRouterHook(router, platforms=frozenset(platforms or ())),
            priority=PlatformRouterHook.priority,
        )
    for phase, processors in (posts or {}).items():
        for processor in processors:
            hooks.add_post(processor, phase=phase)
    return hooks


__all__ = [
    "PHASES",
    "RouterHook",
    "PostProcessor",
    "HookRecord",
    "HookRegistry",
    "HOOKS",
    "PlatformRouterHook",
    "install",
]
