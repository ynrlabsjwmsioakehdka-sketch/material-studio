"""统一素材下载器：带 Headers 透传、多连接 Range 分段、失败换源。

为什么不用 ``requests.get`` 直落盘：六大平台的 CDN 有一半会挑 Referer，
另一半对并发 Range 有限制。这里把「怎么下」和「下什么」分开：

* :class:`MediaAsset` 决定 ``http_headers`` 与 ``allow_multiconn``；
* 本模块只管按声明执行，并在 403 / 416 / 超时时按 ``backup_urls`` 换源。

线程模型：所有方法都在**后台工作线程**里调用（Flask 任务线程 / 批量队列），
内部不再自行开线程池以外的调度；分段下载的线程数由 ``conns`` 控制。
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence
from urllib.parse import urlparse

from .contract import AssetKind, MediaAsset, Reason

ProgressFn = Callable[[int, int], None]
DecoderFn = Callable[[Path, str], Path]

#: 低于这个体积不值得分段（握手开销大于收益）。
MULTICONN_MIN_BYTES = 6 * 1024 * 1024


@dataclass(slots=True)
class DownloadResult:
    index: int
    path: Path | None
    ok: bool
    bytes: int = 0
    url: str = ""
    code: str | None = None
    note: str = ""
    attempts: int = 0
    elapsed_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "path": str(self.path) if self.path else None,
            "ok": self.ok,
            "bytes": self.bytes,
            "url": self.url,
            "code": self.code,
            "note": self.note,
            "attempts": self.attempts,
            "elapsed_ms": self.elapsed_ms,
        }


class _Http:
    """薄薄一层 requests 包装，方便测试时替换。"""

    def __init__(self, timeout: float = 30.0, proxy: str | None = None) -> None:
        self.timeout = timeout
        self.proxy = proxy

    def session(self):
        import requests

        session = requests.Session()
        if self.proxy:
            session.proxies.update({"http": self.proxy, "https": self.proxy})
        adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=32, max_retries=0)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    def head(self, session, url: str, headers: dict[str, str]) -> Any:
        return session.head(url, headers=headers, timeout=self.timeout, allow_redirects=True)

    def get(self, session, url: str, headers: dict[str, str], *, stream: bool = True, **kwargs: Any) -> Any:
        return session.get(
            url,
            headers=headers,
            timeout=self.timeout,
            stream=stream,
            allow_redirects=True,
            **kwargs,
        )


@dataclass
class AssetDownloader:
    """按 :class:`MediaAsset` 声明下载到指定路径。"""

    chunk_size: int = 256 * 1024
    conns: int = 8
    timeout: float = 30.0
    retries: int = 3
    backoff_s: float = 1.5
    http: _Http = field(default_factory=_Http)
    progress: ProgressFn | None = None
    cancel: threading.Event | None = None
    decoder: DecoderFn | None = None

    # -- public API ------------------------------------------------------
    def download(self, asset: MediaAsset, target: Path | str) -> DownloadResult:
        started = time.monotonic()
        target_path = Path(target)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        result = DownloadResult(index=asset.index, path=target_path, ok=False, url=asset.url)

        candidates = [url for url in asset.all_urls() if url]
        if not candidates:
            result.code = Reason.LINK_INVALID.value
            result.note = "素材没有可用地址"
            return result

        last_error = ""
        for url in candidates:
            result.url = url
            for attempt in range(1, self.retries + 1):
                result.attempts += 1
                if self._is_cancelled():
                    result.code = Reason.TIMEOUT.value
                    result.note = "已取消"
                    result.elapsed_ms = int((time.monotonic() - started) * 1000)
                    return result
                try:
                    written = self._fetch(url, asset, target_path)
                except Exception as exc:  # noqa: BLE001 - 换源重试
                    last_error = str(exc)
                    result.code = _code_from_error(exc)
                    if attempt < self.retries:
                        time.sleep(self.backoff_s * attempt)
                        continue
                    break
                if written <= 0:
                    last_error = "服务器返回空内容"
                    result.code = Reason.EMPTY.value
                    continue

                if asset.decode_key and self.decoder is not None:
                    try:
                        decoded = self.decoder(target_path, asset.decode_key)
                        if decoded and Path(decoded).is_file():
                            target_path = Path(decoded)
                    except Exception as exc:  # noqa: BLE001 - 解密失败保留原文件
                        result.note = f"解密失败，已保留原始流：{exc}"
                        result.code = Reason.DECODE.value

                result.path = target_path
                result.bytes = target_path.stat().st_size if target_path.exists() else written
                result.ok = result.bytes > 0
                result.elapsed_ms = int((time.monotonic() - started) * 1000)
                if result.ok and not result.note:
                    result.code = None
                return result

        result.note = last_error or "下载失败"
        result.elapsed_ms = int((time.monotonic() - started) * 1000)
        return result

    def download_many(
        self,
        pairs: Iterable[tuple[MediaAsset, Path | str]],
        *,
        on_result: Callable[[DownloadResult], None] | None = None,
    ) -> list[DownloadResult]:
        results: list[DownloadResult] = []
        for asset, target in pairs:
            if self._is_cancelled():
                break
            outcome = self.download(asset, target)
            results.append(outcome)
            if on_result is not None:
                on_result(outcome)
        return results

    # -- internals -------------------------------------------------------
    def _is_cancelled(self) -> bool:
        return bool(self.cancel is not None and self.cancel.is_set())

    def _fetch(self, url: str, asset: MediaAsset, target: Path) -> int:
        headers = asset.http_headers or {}
        session = self.http.session()
        try:
            if asset.allow_multiconn:
                size, ranges = self._probe(session, url, headers)
                if ranges and size >= MULTICONN_MIN_BYTES:
                    return self._fetch_ranges(session, url, headers, target, size)
            return self._fetch_stream(session, url, headers, target)
        finally:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass

    def _probe(self, session, url: str, headers: dict[str, str]) -> tuple[int, bool]:
        probe_headers = dict(headers)
        probe_headers["Range"] = "bytes=0-0"
        try:
            response = self.http.get(session, url, probe_headers, stream=False)
        except Exception:  # noqa: BLE001 - 探测失败就走单连接
            return 0, False
        try:
            if response.status_code == 206:
                content_range = response.headers.get("Content-Range") or ""
                total = content_range.rsplit("/", 1)[-1].strip()
                if total.isdigit():
                    return int(total), True
                return 0, False
            if response.status_code == 200:
                length = response.headers.get("Content-Length")
                return (int(length), True) if length and length.isdigit() else (0, False)
            return 0, False
        finally:
            try:
                response.close()
            except Exception:  # noqa: BLE001
                pass

    def _fetch_stream(self, session, url: str, headers: dict[str, str], target: Path) -> int:
        with self.http.get(session, url, headers, stream=True) as response:
            if response.status_code in (403, 401):
                raise PermissionError(f"HTTP {response.status_code} CDN 拒绝访问")
            if response.status_code == 404:
                raise FileNotFoundError(f"HTTP 404 资源不存在：{url}")
            response.raise_for_status()
            total = _int_header(response.headers.get("Content-Length"))
            temp = target.with_suffix(target.suffix + ".part")
            written = 0
            with temp.open("wb") as stream:
                for block in response.iter_content(chunk_size=self.chunk_size):
                    if self._is_cancelled():
                        break
                    if not block:
                        continue
                    stream.write(block)
                    written += len(block)
                    self._report(written, total)
            if written == 0:
                temp.unlink(missing_ok=True)
                return 0
            os.replace(temp, target)
            return written

    def _fetch_ranges(
        self,
        session,
        url: str,
        headers: dict[str, str],
        target: Path,
        size: int,
    ) -> int:
        parts = max(2, min(self.conns, 16))
        step = size // parts
        spans: list[tuple[int, int]] = []
        start = 0
        for index in range(parts):
            end = size - 1 if index == parts - 1 else start + step - 1
            spans.append((start, end))
            start = end + 1

        temp = target.with_suffix(target.suffix + ".part")
        lock = threading.Lock()
        written = 0
        failures: list[str] = []

        def worker(span: tuple[int, int], slot: int) -> None:
            nonlocal written
            begin, end = span
            part_path = temp.with_name(f"{temp.name}.{slot}")
            chunk_headers = dict(headers)
            chunk_headers["Range"] = f"bytes={begin}-{end}"
            try:
                with self.http.get(session, url, chunk_headers, stream=True) as response:
                    if response.status_code not in (200, 206):
                        failures.append(f"分段 {slot} 返回 HTTP {response.status_code}")
                        return
                    with part_path.open("wb") as stream:
                        for block in response.iter_content(chunk_size=self.chunk_size):
                            if self._is_cancelled():
                                return
                            if not block:
                                continue
                            stream.write(block)
                            with lock:
                                written += len(block)
                                self._report(written, size)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"分段 {slot} 失败：{exc}")

        threads = [
            threading.Thread(target=worker, args=(span, index), daemon=True)
            for index, span in enumerate(spans)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        if failures:
            for slot in range(parts):
                temp.with_name(f"{temp.name}.{slot}").unlink(missing_ok=True)
            # 分段不可靠 → 退回单连接，别把半成品当成品。
            return self._fetch_stream(session, url, headers, target)

        with temp.open("wb") as merged:
            for slot in range(parts):
                part_path = temp.with_name(f"{temp.name}.{slot}")
                if not part_path.is_file():
                    failures.append(f"分段 {slot} 缺失")
                    break
                with part_path.open("rb") as stream:
                    while True:
                        block = stream.read(self.chunk_size)
                        if not block:
                            break
                        merged.write(block)
                part_path.unlink(missing_ok=True)

        if failures:
            temp.unlink(missing_ok=True)
            return 0
        os.replace(temp, target)
        return target.stat().st_size

    def _report(self, done: int, total: int) -> None:
        if self.progress is None:
            return
        try:
            self.progress(done, total)
        except Exception:  # noqa: BLE001 - UI 回调失败不影响下载
            pass


def _int_header(value: str | None) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _code_from_error(exc: Exception) -> str:
    text = str(exc).lower()
    if isinstance(exc, PermissionError) or "403" in text or "401" in text:
        return Reason.CDN_403.value
    if isinstance(exc, FileNotFoundError) or "404" in text:
        return Reason.LINK_INVALID.value
    if "range" in text or "416" in text:
        return Reason.RANGE_UNSUPPORTED.value
    if "timed out" in text or "timeout" in text:
        return Reason.TIMEOUT.value
    return Reason.PARTIAL.value


def plan_targets(bundle: Any, root: Path | str, *, template: str | None = None) -> dict[int, Path]:
    """给契约里的每张素材规划落盘路径（复用 naming 的规则）。"""

    from .postprocess.archive import plan_files

    try:
        return plan_files(bundle, Path(root), template=template)
    except Exception:  # noqa: BLE001 - 归档规划失败时退化为平铺
        fallback: dict[int, Path] = {}
        base = Path(root)
        for asset in bundle.assets:
            suffix = Path(urlparse(asset.url).path).suffix or ".bin"
            fallback[asset.index] = base / f"{asset.index:02d}{suffix}"
        return fallback


def download_bundle(
    bundle: Any,
    root: Path | str,
    *,
    downloader: AssetDownloader | None = None,
    on_result: Callable[[DownloadResult], None] | None = None,
) -> list[DownloadResult]:
    """按契约把整包素材下到目录（不含后处理）。"""

    targets = plan_targets(bundle, root)
    pairs: list[tuple[MediaAsset, Path]] = []
    for asset in bundle.assets:
        if asset.kind is AssetKind.DOCUMENT:
            continue
        target = targets.get(asset.index)
        if target is None:
            continue
        pairs.append((asset, target))
    active = downloader or AssetDownloader()
    return active.download_many(pairs, on_result=on_result)


def attach_local_paths(bundle: Any, results: Sequence[DownloadResult]) -> None:
    """把下载结果写回 ``asset.extras['local_path']``，供归档与去水印复用。"""

    by_index = {result.index: result for result in results}
    for asset in bundle.assets:
        outcome = by_index.get(asset.index)
        if outcome is None or not outcome.ok or outcome.path is None:
            if outcome is not None and outcome.note:
                bundle.warnings.append(f"第 {asset.index} 张下载失败：{outcome.note}")
            continue
        asset.extras["local_path"] = str(outcome.path)
        if outcome.bytes:
            asset.bytes_hint = outcome.bytes


__all__ = [
    "MULTICONN_MIN_BYTES",
    "DownloadResult",
    "AssetDownloader",
    "download_bundle",
    "plan_targets",
    "attach_local_paths",
]
