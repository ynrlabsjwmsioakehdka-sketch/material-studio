"""采集助手（主页 / 批量采集）的队列调度与防风控限流。

产品约束（PRD FR-05）
---------------------
* **串行 + 间隔**：同平台默认串行，按平台给不同间隔；不做并发轰炸。
* **指数退避**：命中 ``E_RATE_LIMIT`` / ``E_CAPTCHA`` 时翻倍等待，封顶 60s。
* **熔断**：连续失败达到阈值即暂停队列，把剩下条目标记 ``paused``，等用户处理。
* **可续跑**：每条结果实时落盘，关窗口后可从断点继续（``store.py``）。
* **可取消**：``cancel_event`` 一置位，当前条目完成后立刻退出。

时间是注入的（``clock`` / ``sleeper``），测试不需要真的等 3 秒。
"""

from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ..contract import ParsedMediaBundle, Platform, Reason, RouteDecision
from ..engines.base import ParseOptions
from ..router import Router

#: 每个平台的默认最小间隔（毫秒）—— 取自实测的首页接口舒适区。
DEFAULT_INTERVALS_MS: dict[str, int] = {
    Platform.DOUYIN.value: 3000,
    Platform.XIAOHONGSHU.value: 3000,
    Platform.BILIBILI.value: 2000,
    Platform.DOUBAO.value: 1200,
    Platform.WECHAT.value: 2500,
    Platform.CHANNELS.value: 4000,
    Platform.UNKNOWN.value: 1500,
}

#: 触发退避的原因码。
BACKOFF_CODES = frozenset({Reason.RATE_LIMIT.value, Reason.CAPTCHA.value, Reason.TIMEOUT.value})

Clock = Callable[[], float]
Sleeper = Callable[[float], None]


@dataclass(slots=True)
class Throttle:
    """Per-platform spacing + exponential backoff."""

    intervals_ms: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_INTERVALS_MS))
    jitter_ms: int = 700
    factor: float = 2.0
    max_ms: int = 60_000
    clock: Clock = time.monotonic
    sleeper: Sleeper = time.sleep
    _last: dict[str, float] = field(default_factory=dict)
    _penalty: dict[str, float] = field(default_factory=dict)
    _rng: random.Random = field(default_factory=random.Random)

    def base_ms(self, platform: Platform | str) -> int:
        key = getattr(platform, "value", str(platform))
        return int(self.intervals_ms.get(key, self.intervals_ms.get("unknown", 1500)))

    def delay_ms(self, platform: Platform | str, *, seed: int | None = None) -> int:
        key = getattr(platform, "value", str(platform))
        base = self.base_ms(platform) * self._penalty.get(key, 1.0)
        if seed is None:
            jitter = self._rng.randint(0, max(self.jitter_ms, 0))
        else:
            jitter = seed % (self.jitter_ms + 1) if self.jitter_ms else 0
        return int(min(base + jitter, self.max_ms))

    def ready_in_ms(self, platform: Platform | str) -> int:
        key = getattr(platform, "value", str(platform))
        last = self._last.get(key)
        if last is None:
            return 0
        elapsed = (self.clock() - last) * 1000
        return max(int(self.delay_ms(platform) - elapsed), 0)

    def acquire(
        self,
        platform: Platform | str,
        *,
        cancel: threading.Event | None = None,
        seed: int | None = None,
    ) -> int:
        """Sleep until the platform slot is free; returns the ms actually waited."""

        waited = 0
        while True:
            remaining = self.ready_in_ms(platform)
            if remaining <= 0:
                break
            if cancel is not None and cancel.is_set():
                return waited
            chunk = min(remaining, 250) / 1000.0
            self.sleeper(chunk)
            waited += int(chunk * 1000)
        key = getattr(platform, "value", str(platform))
        self._last[key] = self.clock()
        return waited

    def penalise(self, platform: Platform | str, code: str | None) -> float:
        key = getattr(platform, "value", str(platform))
        if code and code in BACKOFF_CODES:
            current = self._penalty.get(key, 1.0) * self.factor
            self._penalty[key] = min(current, self.max_ms / max(self.base_ms(platform), 1))
        else:
            self._penalty[key] = 1.0
        return self._penalty.get(key, 1.0)

    def reset(self) -> None:
        self._last.clear()
        self._penalty.clear()

    def snapshot(self) -> dict[str, Any]:
        return {
            "intervals_ms": dict(self.intervals_ms),
            "jitter_ms": self.jitter_ms,
            "penalty": dict(self._penalty),
        }


#: 兼容旧命名（PRD 里写的是 RateLimiter）。
RateLimiter = Throttle

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_PAUSED = "paused"
STATUS_CANCELLED = "cancelled"


@dataclass(slots=True)
class BatchItem:
    seq: int
    text: str
    platform: Platform = Platform.UNKNOWN
    status: str = STATUS_PENDING
    attempts: int = 0
    code: str | None = None
    title: str = ""
    engine: str = ""
    degraded: bool = False
    elapsed_ms: int = 0
    error: str = ""
    bundle: ParsedMediaBundle | None = None

    @property
    def ok(self) -> bool:
        return self.status == STATUS_DONE

    def to_dict(self, *, with_bundle: bool = False) -> dict[str, Any]:
        payload = {
            "seq": self.seq,
            "text": self.text,
            "platform": self.platform.value,
            "status": self.status,
            "attempts": self.attempts,
            "code": self.code,
            "title": self.title,
            "engine": self.engine,
            "degraded": self.degraded,
            "elapsed_ms": self.elapsed_ms,
            "error": self.error,
        }
        if with_bundle and self.bundle is not None:
            payload["bundle"] = self.bundle.to_dict()
        return payload

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "BatchItem":
        bundle = payload.get("bundle")
        return cls(
            seq=int(payload.get("seq") or 0),
            text=str(payload.get("text") or ""),
            platform=_platform(payload.get("platform")),
            status=str(payload.get("status") or STATUS_PENDING),
            attempts=int(payload.get("attempts") or 0),
            code=payload.get("code"),
            title=str(payload.get("title") or ""),
            engine=str(payload.get("engine") or ""),
            degraded=bool(payload.get("degraded")),
            elapsed_ms=int(payload.get("elapsed_ms") or 0),
            error=str(payload.get("error") or ""),
            bundle=ParsedMediaBundle.from_dict(bundle) if bundle else None,
        )


def _platform(value: Any) -> Platform:
    text = str(value or "").lower()
    for member in Platform:
        if member.value == text:
            return member
    return Platform.UNKNOWN


@dataclass(slots=True)
class BatchSummary:
    total: int = 0
    done: int = 0
    failed: int = 0
    paused: int = 0
    cancelled: bool = False
    elapsed_ms: int = 0
    circuit_open: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "done": self.done,
            "failed": self.failed,
            "paused": self.paused,
            "cancelled": self.cancelled,
            "elapsed_ms": self.elapsed_ms,
            "circuit_open": self.circuit_open,
        }


@dataclass
class BatchQueue:
    """串行批量解析队列（下载仍交给 TaskManager，一件一件来）。"""

    router: Router
    options: ParseOptions = field(default_factory=ParseOptions)
    throttle: Throttle = field(default_factory=Throttle)
    max_retries: int = 1
    circuit_threshold: int = 5
    on_event: Callable[[str, BatchItem], None] | None = None
    on_save: Callable[[Sequence[BatchItem]], None] | None = None
    items: list[BatchItem] = field(default_factory=list)

    # -- planning --------------------------------------------------------
    def plan(self, texts: Iterable[str], *, limit: int = 100) -> list[BatchItem]:
        self.items = []
        for seq, text in enumerate(list(texts)[:limit], start=1):
            cleaned = str(text or "").strip()
            if not cleaned:
                continue
            detection = self.router.detect(cleaned)
            self.items.append(
                BatchItem(
                    seq=seq,
                    text=cleaned,
                    platform=detection.platform,
                    status=STATUS_PENDING if not detection.is_empty else STATUS_FAILED,
                    code=None if not detection.is_empty else Reason.NO_URL.value,
                    error="" if not detection.is_empty else "没识别到链接",
                )
            )
        return self.items

    # -- execution -------------------------------------------------------
    def run(
        self,
        *,
        cancel: threading.Event | None = None,
        on_progress: Callable[[BatchItem, BatchSummary], None] | None = None,
    ) -> BatchSummary:
        cancel = cancel or threading.Event()
        started = time.monotonic()
        summary = BatchSummary(total=sum(1 for item in self.items if item.status == STATUS_PENDING))
        consecutive_failures = 0

        for item in self.items:
            if item.status != STATUS_PENDING:
                continue
            if cancel.is_set():
                item.status = STATUS_CANCELLED
                summary.cancelled = True
                self._emit("cancelled", item)
                continue

            self.throttle.acquire(item.platform, cancel=cancel)
            item.status = STATUS_RUNNING
            item.attempts += 1
            self._emit("start", item)
            attempt_start = time.monotonic()
            decision = self.router.route(item.text, self.options)
            item.elapsed_ms = int((time.monotonic() - attempt_start) * 1000)

            if decision.bundle is not None:
                item.status = STATUS_DONE
                item.bundle = decision.bundle
                item.title = decision.bundle.title
                item.engine = decision.bundle.engine
                item.degraded = decision.bundle.degraded
                item.code = None
                item.error = ""
                consecutive_failures = 0
                summary.done += 1
                self.throttle.penalise(item.platform, None)
                self._emit("done", item)
            else:
                item.code = decision.code
                item.error = _error_text(decision)
                item.status = STATUS_FAILED
                consecutive_failures += 1
                summary.failed += 1
                self.throttle.penalise(item.platform, decision.code)
                self._emit("failed", item)
                if item.attempts <= self.max_retries and decision.code not in BACKOFF_CODES:
                    item.status = STATUS_PENDING
                    item.attempts += 1

            if consecutive_failures >= self.circuit_threshold:
                summary.circuit_open = True
                for rest in self.items:
                    if rest.status == STATUS_PENDING:
                        rest.status = STATUS_PAUSED
                        summary.paused += 1
                self._emit("circuit", item)
                break

            if on_progress is not None:
                on_progress(item, summary)
            if self.on_save is not None:
                self.on_save(self.items)

        summary.elapsed_ms = int((time.monotonic() - started) * 1000)
        if self.on_save is not None:
            self.on_save(self.items)
        return summary

    def resume_targets(self) -> list[BatchItem]:
        return [item for item in self.items if item.status in (STATUS_PENDING, STATUS_PAUSED)]

    def pending(self) -> list[BatchItem]:
        return [item for item in self.items if item.status == STATUS_PENDING]

    def _emit(self, event: str, item: BatchItem) -> None:
        if self.on_event is not None:
            try:
                self.on_event(event, item)
            except Exception:  # noqa: BLE001 - UI 回调失败不影响队列
                pass


def _error_text(decision: RouteDecision) -> str:
    from ..contract import reason_text

    code = decision.code or ""
    last = decision.history[-1].detail if decision.history else ""
    text = reason_text(code)
    return f"{text}（{last}）" if last and last != text else text


def split_batch(text: str) -> list[str]:
    """把整段主页/合辑文本拆成条目：一行一条，或按链接切分。"""

    import re

    raw = str(text or "")
    lines = [line.strip() for line in re.split(r"[\r\n]+", raw) if line.strip()]
    if len(lines) > 1:
        return lines
    urls = re.findall(r"https?://[^\s\u4e00-\u9fff\"'<>]+", raw)
    return urls or ([raw.strip()] if raw.strip() else [])


__all__ = [
    "DEFAULT_INTERVALS_MS",
    "BACKOFF_CODES",
    "Throttle",
    "RateLimiter",
    "BatchItem",
    "BatchSummary",
    "BatchQueue",
    "STATUS_PENDING",
    "STATUS_RUNNING",
    "STATUS_DONE",
    "STATUS_FAILED",
    "STATUS_PAUSED",
    "STATUS_CANCELLED",
    "split_batch",
]
