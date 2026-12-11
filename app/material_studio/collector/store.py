"""批量采集的断点续跑存储（一个批次一个 JSON，原子写入）。

存储位置：``%LOCALAPPDATA%/MaterialStudio/batches``（可用参数覆盖）。
保留策略：默认 7 天，超过的批次在启动时清理。

为什么不是数据库：批次数据是「一次性的工作状态」，JSON 便于用户自己看、
自己删，也便于崩溃后用记事本抢救；真正需要索引的是下载历史，那在
``link-downloader`` 的历史库里，不重复造轮子。
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from ..postprocess.naming import safe_filename

BATCH_VERSION = 1


def default_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache")
    return Path(base) / "MaterialStudio" / "batches"


@dataclass
class BatchStore:
    root: Path = field(default_factory=default_root)
    keep_days: int = 7

    def __post_init__(self) -> None:
        self.root = Path(self.root)

    def path_for(self, batch_id: str) -> Path:
        return self.root / f"{safe_filename(batch_id, fallback='batch', limit=64)}.json"

    def save(
        self,
        batch_id: str,
        items: Sequence[Any],
        meta: Mapping[str, Any] | None = None,
    ) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": BATCH_VERSION,
            "batch_id": batch_id,
            "saved_at": time.time(),
            "meta": dict(meta or {}),
            "items": [
                item.to_dict(with_bundle=True) if hasattr(item, "to_dict") else dict(item)
                for item in items
            ],
        }
        target = self.path_for(batch_id)
        handle, temp = tempfile.mkstemp(prefix=".batch-", dir=str(self.root))
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
            os.replace(temp, target)
        finally:
            if os.path.exists(temp):
                try:
                    os.unlink(temp)
                except OSError:
                    pass
        return target

    def load(self, batch_id: str) -> dict[str, Any] | None:
        path = self.path_for(batch_id)
        if not path.is_file():
            return None
        try:
            with path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        payload.setdefault("items", [])
        return payload

    def list(self) -> list[dict[str, Any]]:
        if not self.root.is_dir():
            return []
        rows: list[dict[str, Any]] = []
        for path in sorted(self.root.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
            try:
                with path.open("r", encoding="utf-8") as handle:
                    payload = json.load(handle)
            except (OSError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            items = payload.get("items") or []
            rows.append(
                {
                    "batch_id": payload.get("batch_id") or path.stem,
                    "saved_at": payload.get("saved_at"),
                    "total": len(items),
                    "done": sum(1 for item in items if str(item.get("status")) == "done"),
                    "failed": sum(1 for item in items if str(item.get("status")) == "failed"),
                    "paused": sum(1 for item in items if str(item.get("status")) == "paused"),
                    "meta": payload.get("meta") or {},
                }
            )
        return rows

    def delete(self, batch_id: str) -> bool:
        path = self.path_for(batch_id)
        try:
            path.unlink()
            return True
        except OSError:
            return False

    def prune(self, *, now: float | None = None) -> int:
        if not self.root.is_dir():
            return 0
        cutoff = (now or time.time()) - self.keep_days * 86400
        removed = 0
        for path in self.root.glob("*.json"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        return removed


def iter_texts(items: Iterable[Any]) -> list[str]:
    texts: list[str] = []
    for item in items:
        if isinstance(item, str):
            texts.append(item)
        elif isinstance(item, Mapping):
            for key in ("text", "url", "share_text", "link"):
                if item.get(key):
                    texts.append(str(item[key]))
                    break
        else:
            text = getattr(item, "text", None) or getattr(item, "url", None)
            if text:
                texts.append(str(text))
    return texts


__all__ = ["BATCH_VERSION", "BatchStore", "default_root", "iter_texts"]
