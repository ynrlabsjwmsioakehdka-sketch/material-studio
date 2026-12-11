"""Flask 蓝图（``/api/material``）：给桌面壳与前端提供解析/下载/批量接口。

设计要点
--------
* **一切重活都在后台线程**：``/parse``、``/download``、``/batch`` 立即返回
  ``job_id``，前端轮询 ``/jobs/<id>``；Flask 主线程只做序列化。
* **零强制依赖**：只有 ``build_blueprint()`` 里才 ``import flask``，
  纯 Python 环境（Chaquopy/单元测试）可以完全不装 Flask。
* **契约优先**：接口输入输出都是 :class:`ParsedMediaBundle` 的 JSON，
  不再有「每个平台一套字段」的老问题。

路由表
------
============================  ======  ==========================================
路径                          方法    作用
============================  ======  ==========================================
/health                       GET     存活 + 版本
/capabilities                 GET     平台 × 引擎能力矩阵
/detect                       POST    只识别不解析（便宜、同步）
/parse                        POST    解析（后台任务）
/download                     POST    按 bundle 下载 + 后处理（后台任务）
/jobs/<job_id>                GET     任务进度/结果
/batch/plan                   POST    批量文本 → 条目表
/batch/run                    POST    批量解析（后台任务，串行限流）
/batches                      GET     历史批次（断点续跑用）
/watermark/model              GET     去水印模型状态
/watermark/model              POST    按需下载模型
============================  ======  ==========================================
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .collector.queue import BatchQueue, split_batch
from .collector.store import BatchStore, iter_texts
from .contract import ParsedMediaBundle, Platform, Reason, reason_text
from .engines.base import ParseOptions
from .router import Router, build_default_router

JOB_LIMIT = 64


@dataclass
class Job:
    id: str
    kind: str
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    percent: int = 0
    current: str = ""
    result: dict[str, Any] | None = None
    error: str = ""
    code: str | None = None
    warnings: list[str] = field(default_factory=list)

    def touch(self, **updates: Any) -> None:
        for key, value in updates.items():
            setattr(self, key, value)
        self.updated_at = time.time()

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.id,
            "kind": self.kind,
            "status": self.status,
            "percent": self.percent,
            "current": self.current,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "result": self.result,
            "error": self.error,
            "code": self.code,
            "warnings": list(self.warnings),
        }


class JobBook:
    """线程安全的小任务簿（只留最近 ``JOB_LIMIT`` 条）。"""

    def __init__(self, limit: int = JOB_LIMIT) -> None:
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()
        self.limit = limit

    def create(self, kind: str) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], kind=kind)
        with self._lock:
            self._jobs[job.id] = job
            self._order.append(job.id)
            while len(self._order) > self.limit:
                stale = self._order.pop(0)
                self._jobs.pop(stale, None)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def run(self, job: Job, target) -> None:
        def wrapper() -> None:
            job.touch(status="running", current="处理中")
            try:
                target(job)
                if job.status not in ("failed", "cancelled"):
                    job.touch(status="done", percent=100, current="完成")
            except Exception as exc:  # noqa: BLE001 - 后台任务异常要落到 job 上
                job.touch(status="failed", error=str(exc) or exc.__class__.__name__)

        threading.Thread(target=wrapper, daemon=True, name=f"material-{job.kind}-{job.id}").start()


BOOK = JobBook()


def _options(payload: Mapping[str, Any]) -> ParseOptions:
    options = ParseOptions()
    mapping = {
        "output_dir": ("output_dir", str),
        "prefer_original": ("prefer_original", bool),
        "remove_watermark": ("remove_watermark", bool),
        "save_article": ("save_article", bool),
        "download_audio": ("download_audio", bool),
        "capture_danmaku": ("capture_danmaku", bool),
        "quality": ("quality", str),
        "source_mode": ("source_mode", str),
        "allow_browser": ("allow_browser", bool),
        "allow_sniff": ("allow_sniff", bool),
        "timeout_s": ("timeout_s", float),
    }
    for key, (attr, caster) in mapping.items():
        if key in payload and payload[key] is not None:
            try:
                setattr(options, attr, caster(payload[key]))
            except (TypeError, ValueError):
                continue
    cookies = payload.get("cookies")
    if isinstance(cookies, Mapping):
        options.cookies = {str(k): str(v) for k, v in cookies.items()}
    extra = payload.get("extra")
    if isinstance(extra, Mapping):
        options.extra = dict(extra)
    return options


def build_blueprint(
    *,
    router: Router | None = None,
    registry: Any = None,
    store: BatchStore | None = None,
    name: str = "material_studio",
):
    """构造 Flask 蓝图（延迟导入 flask，避免污染纯 Python 环境）。"""

    from flask import Blueprint, jsonify, request

    active_router = router or build_default_router()
    batches = store or BatchStore()
    blueprint = Blueprint(name, __name__)

    def ok(payload: dict[str, Any], status: int = 200):
        return jsonify({"success": True, **payload}), status

    def fail(code: str, message: str | None = None, status: int = 400):
        return (
            jsonify(
                {
                    "success": False,
                    "code": code,
                    "error": message or reason_text(code),
                }
            ),
            status,
        )

    def body() -> dict[str, Any]:
        payload = request.get_json(silent=True)
        return dict(payload) if isinstance(payload, Mapping) else {}

    # -- 基础 ------------------------------------------------------------
    @blueprint.get("/health")
    def health():
        from . import __version__

        return ok({"version": __version__, "engines": sorted(active_router.engines), "jobs": len(BOOK._order)})

    @blueprint.get("/capabilities")
    def capabilities():
        table = active_router.capabilities()
        adapters: list[dict[str, Any]] = []
        if registry is not None:
            try:
                adapters = registry.public_platforms()
            except Exception:  # noqa: BLE001
                adapters = []
        return ok({"router": table, "adapters": adapters, "platforms": [p.value for p in Platform]})

    # -- 识别 / 解析 ------------------------------------------------------
    @blueprint.get("/detect")
    def detect_query():
        """GET 版识别：``/api/material/detect?url=...``（手机端/调试用）。"""

        text = str(request.args.get("url") or request.args.get("text") or "")
        if not text.strip():
            return fail(Reason.NO_URL.value, "请提供 url 或 text 参数")
        detection = active_router.detect(text)
        return ok({"detection": detection.to_dict(), "empty": detection.is_empty})

    @blueprint.post("/detect")
    def detect_route():
        payload = body()
        text = str(payload.get("text") or "")
        if not text.strip():
            return fail(Reason.NO_URL.value, "请输入链接或分享口令")
        detection = active_router.detect(text)
        return ok({"detection": detection.to_dict(), "empty": detection.is_empty})

    @blueprint.post("/parse")
    def parse_route():
        payload = body()
        text = str(payload.get("text") or "")
        if not text.strip():
            return fail(Reason.NO_URL.value, "请输入链接或分享口令")
        options = _options(payload)
        job = BOOK.create("parse")

        def work(target: Job) -> None:
            decision = active_router.route(text, options)
            target.touch(percent=100, current="解析完成", result=decision.to_dict())
            if decision.bundle is None:
                target.touch(status="failed", code=decision.code, error=reason_text(decision.code or ""))
            else:
                target.warnings = list(decision.bundle.warnings)

        BOOK.run(job, work)
        return ok({"job_id": job.id, "detection": active_router.detect(text).to_dict()}, status=202)

    # -- 下载 ------------------------------------------------------------
    @blueprint.post("/download")
    def download_route():
        payload = body()
        raw = payload.get("bundle")
        if not isinstance(raw, Mapping):
            return fail(Reason.CONTRACT.value, "缺少 bundle")
        try:
            bundle = ParsedMediaBundle.from_dict(dict(raw))
            bundle.validate(require_assets=False)
        except Exception as exc:  # noqa: BLE001
            return fail(Reason.CONTRACT.value, f"bundle 不合法：{exc}")
        options = _options(payload)
        root = payload.get("output_dir") or options.output_dir or ""
        if not str(root).strip():
            return fail(Reason.DIR_NOT_WRITABLE.value, "未指定保存目录")
        job = BOOK.create("download")

        def work(target: Job) -> None:
            from .integrations.link_downloader import BridgeAdapter
            from .postprocess.naming import ensure_writable

            directory = Path(str(root))
            check = ensure_writable(directory)
            if not check.ok:
                target.touch(status="failed", code=Reason.DIR_NOT_WRITABLE.value, error=check.message)
                return
            adapter = BridgeAdapter(platform=bundle.platform, registry=registry, router=active_router)
            task = _JobTask(target)
            adapter.download_bundle(bundle, directory, options.to_adapter_options(), task)
            target.touch(
                result={
                    "bundle": bundle.to_dict(),
                    "output_dir": str(directory),
                    "files": task.files,
                    "warnings": task.warnings,
                }
            )

        BOOK.run(job, work)
        return ok({"job_id": job.id}, status=202)

    # -- 批量 ------------------------------------------------------------
    @blueprint.post("/batch/plan")
    def batch_plan():
        payload = body()
        texts = split_batch(str(payload.get("text") or ""))
        if not texts:
            for item in payload.get("items") or []:
                texts.append(str(item))
        if not texts:
            return fail(Reason.NO_URL.value, "没有可采集的条目")
        queue = BatchQueue(router=active_router, options=_options(payload))
        items = queue.plan(texts, limit=int(payload.get("limit") or 100))
        return ok({"items": [item.to_dict() for item in items]})

    @blueprint.post("/batch/run")
    def batch_run():
        payload = body()
        texts = split_batch(str(payload.get("text") or "")) or iter_texts(payload.get("items") or [])
        if not texts:
            return fail(Reason.NO_URL.value, "没有可采集的条目")
        batch_id = str(payload.get("batch_id") or f"batch-{int(time.time())}")
        options = _options(payload)
        job = BOOK.create("batch")
        cancel = threading.Event()

        def work(target: Job) -> None:
            queue = BatchQueue(
                router=active_router,
                options=options,
                on_save=lambda items: batches.save(batch_id, items, meta={"text_count": len(texts)}),
                on_event=lambda event, item: target.touch(
                    percent=int((item.seq / max(len(texts), 1)) * 100),
                    current=f"{item.seq}/{len(texts)} {item.platform.label}",
                ),
            )
            queue.plan(texts, limit=int(payload.get("limit") or 100))
            summary = queue.run(cancel=cancel)
            target.touch(
                result={
                    "batch_id": batch_id,
                    "summary": summary.to_dict(),
                    "items": [item.to_dict(with_bundle=True) for item in queue.items],
                }
            )
            if summary.circuit_open:
                target.touch(status="failed", code=Reason.RATE_LIMIT.value, error="连续失败已熔断，建议稍后续跑")

        BOOK.run(job, work)
        return ok({"job_id": job.id, "batch_id": batch_id}, status=202)

    @blueprint.get("/batches")
    def batch_list():
        return ok({"batches": batches.list()})

    @blueprint.get("/batches/<batch_id>")
    def batch_detail(batch_id: str):
        payload = batches.load(batch_id)
        if payload is None:
            return fail("E_NOT_FOUND", "批次不存在", status=404)
        return ok(payload)

    # -- 去水印模型 -------------------------------------------------------
    @blueprint.get("/watermark/model")
    def watermark_state():
        from .postprocess.watermark import MODEL_MANIFEST, model_available, model_dir

        return ok(
            {
                "available": model_available(),
                "dir": str(model_dir()),
                "manifest": dict(MODEL_MANIFEST),
            }
        )

    @blueprint.post("/watermark/model")
    def watermark_install():
        from .postprocess.watermark import ensure_model

        payload = body()
        path = ensure_model(downloader=None, allow_download=bool(payload.get("download", True)))
        if path is None:
            return fail("E_MODEL_MISSING", "模型未就绪（可手动放入模型目录）", status=409)
        return ok({"path": str(path)})

    # -- 任务 ------------------------------------------------------------
    @blueprint.get("/jobs/<job_id>")
    def job_detail(job_id: str):
        job = BOOK.get(job_id)
        if job is None:
            return fail("E_NOT_FOUND", "任务不存在或已过期", status=404)
        return ok({"job": job.to_dict()})

    @blueprint.get("/jobs")
    def job_list():
        with BOOK._lock:
            rows = [BOOK._jobs[job_id].to_dict() for job_id in reversed(BOOK._order)]
        return ok({"jobs": rows})

    return blueprint


class _JobTask:
    """把 :class:`core.tasks.TaskContext` 的形状映射到 Job 上。"""

    def __init__(self, job: Job) -> None:
        self.job = job
        self.files: list[str] = []
        self.warnings: list[str] = []

    def update(self, **updates: Any) -> None:
        percent = updates.get("percent")
        current = updates.get("current")
        payload: dict[str, Any] = {}
        if isinstance(percent, (int, float)):
            payload["percent"] = int(percent)
        if current:
            payload["current"] = str(current)
        if payload:
            self.job.touch(**payload)

    def add_file(self, path: Path | str) -> None:
        self.files.append(str(path))

    def add_warning(self, message: str) -> None:
        self.warnings.append(str(message))
        self.job.warnings = list(self.warnings)


__all__ = ["JOB_LIMIT", "Job", "JobBook", "BOOK", "build_blueprint"]
