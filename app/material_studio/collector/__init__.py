"""采集助手：批量队列、防风控限流、断点续跑。"""

from .queue import (
    BACKOFF_CODES,
    DEFAULT_INTERVALS_MS,
    STATUS_CANCELLED,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PAUSED,
    STATUS_PENDING,
    STATUS_RUNNING,
    BatchItem,
    BatchQueue,
    BatchSummary,
    RateLimiter,
    Throttle,
    split_batch,
)
from .store import BATCH_VERSION, BatchStore, default_root, iter_texts

__all__ = [
    "BACKOFF_CODES",
    "DEFAULT_INTERVALS_MS",
    "STATUS_CANCELLED",
    "STATUS_DONE",
    "STATUS_FAILED",
    "STATUS_PAUSED",
    "STATUS_PENDING",
    "STATUS_RUNNING",
    "BatchItem",
    "BatchQueue",
    "BatchSummary",
    "RateLimiter",
    "Throttle",
    "split_batch",
    "BATCH_VERSION",
    "BatchStore",
    "default_root",
    "iter_texts",
]
