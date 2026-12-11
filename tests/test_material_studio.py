"""material_studio 接入层的单元测试（不联网、不起浏览器）。

覆盖 PRD 第 6 章验收清单里能自动化跑的部分：

* 六大平台链接识别 + 分享口令噪音 + 短链特征；
* 统一契约校验（Headers / 平台 / 素材列表）；
* 双引擎路由：验证路径失败 → 自动降级；豆包/公众号/视频号不降级；
* 命名、目录校验、图文包归档；
* 去水印兜底计划与「失败保留原图」；
* 多连接分段下载（本地 HTTP 服务）+ 403 换源；
* 批量队列限流与熔断；
* Flask 蓝图（/detect、/parse、/download 任务状态机）。
"""

from __future__ import annotations

import http.server
import json
import threading
import time
from pathlib import Path

import pytest

from app.material_studio import build_router, detect, parse_text
from app.material_studio.collector.queue import (
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PAUSED,
    BatchQueue,
    Throttle,
    split_batch,
)
from app.material_studio.collector.store import BatchStore
from app.material_studio.contract import (
    ArticleArchive,
    AssetKind,
    ContentKind,
    ContractError,
    MediaAsset,
    ParsedMediaBundle,
    Platform,
    Reason,
    RouteDecision,
    WatermarkStatus,
)
from app.material_studio.detect import extract_urls, normalize_text
from app.material_studio.download import AssetDownloader, attach_local_paths
from app.material_studio.engines.base import EngineError, ParseOptions
from app.material_studio.engines.material import MaterialEngine
from app.material_studio.hooks import HookRegistry
from app.material_studio.postprocess.archive import plan_files, write_article_package
from app.material_studio.postprocess.naming import (
    ensure_writable,
    resolve_output_dir,
    safe_filename,
)
from app.material_studio.postprocess.watermark import build_plan, process_files
from app.material_studio.router import Router

DOUYIN_TEXT = "7.43 复制打开抖音，看看【测试的作品】太好玩了 https://v.douyin.com/iAbCdEf/ 复制此链接，打开Dou音搜索"
XHS_TEXT = "56 小七发布了一篇小红书笔记，快来看吧！😆 http://xhslink.com/a/AbCd12 复制本条信息"
BILI_TEXT = "【测试视频】 https://www.bilibili.com/video/BV1xx411c7mD/?share_source=copy_web"
DOUBAO_TEXT = "豆包生成的图 https://www.doubao.com/thread/w1a2b3c4d5e6f7g8h 分享给你"
WECHAT_TEXT = "https://mp.weixin.qq.com/s/AbCdEfGhIjKlMn"
CHANNELS_TEXT = "https://channels.weixin.qq.com/pages/home/index?export_id=AbCdEf123456"
CAPTURE_TEXT = "capture://9f2c1d4e5a6b7c8d9e0f1a2b3c4d5e6f"


# ---------------------------------------------------------------------------
# 识别
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,platform",
    [
        (DOUYIN_TEXT, Platform.DOUYIN),
        (XHS_TEXT, Platform.XIAOHONGSHU),
        (BILI_TEXT, Platform.BILIBILI),
        (DOUBAO_TEXT, Platform.DOUBAO),
        (WECHAT_TEXT, Platform.WECHAT),
        (CHANNELS_TEXT, Platform.CHANNELS),
        (CAPTURE_TEXT, Platform.CHANNELS),
    ],
)
def test_detect_six_platforms(text, platform):
    found = detect(text)
    assert found.platform is platform
    assert found.is_empty is False
    assert found.hits


def test_detect_from_noisy_share_text():
    found = detect(DOUYIN_TEXT)
    assert found.primary.work_id == "iAbCdEf"
    assert found.primary.short is True
    assert "复制打开抖音" in found.text


def test_detect_fullwidth_and_escaped_url():
    text = normalize_text("看看这个 https:\\/\\/www\\.douyin\\.com\\/video\\/7312345678901234567")
    found = detect(text)
    assert found.platform is Platform.DOUYIN
    assert found.primary.work_id == "7312345678901234567"


def test_detect_bare_bv_and_no_url():
    assert detect("BV1xx411c7mD").platform is Platform.BILIBILI
    empty = detect("https://example.com/hello")
    assert empty.is_empty is True
    assert empty.hits == []


def test_extract_urls_strips_trailing_punctuation():
    urls = [url for _start, url in extract_urls("地址是 https://v.douyin.com/abc123/，试试看。")]
    assert urls == ["https://v.douyin.com/abc123/"]


# ---------------------------------------------------------------------------
# 契约
# ---------------------------------------------------------------------------
def _image(index: int = 1, url: str = "https://cdn.example.com/a.jpg") -> MediaAsset:
    return MediaAsset(
        index=index,
        kind=AssetKind.IMAGE,
        url=url,
        filename=f"{index}.jpg",
        http_headers={"Referer": "https://www.douyin.com/", "User-Agent": "UA"},
        is_original=False,
        watermark=WatermarkStatus.SKIPPED,
    )


def test_contract_rejects_media_without_referer():
    asset = _image()
    asset.http_headers = {"User-Agent": "UA"}
    with pytest.raises(ContractError):
        asset.validate()


def test_contract_rejects_unknown_platform_and_empty_assets():
    bundle = ParsedMediaBundle(
        platform=Platform.UNKNOWN,
        content_kind=ContentKind.VIDEO,
        work_id="x",
        title="t",
        source_url="https://example.com/x",
        assets=[_image()],
    )
    with pytest.raises(ContractError):
        bundle.validate()

    ok_bundle = ParsedMediaBundle(
        platform=Platform.DOUYIN,
        content_kind=ContentKind.VIDEO,
        work_id="x",
        title="t",
        source_url="https://v.douyin.com/x/",
        assets=[],
    )
    with pytest.raises(ContractError):
        ok_bundle.validate()


def test_contract_roundtrip():
    bundle = ParsedMediaBundle(
        platform=Platform.WECHAT,
        content_kind=ContentKind.ARTICLE,
        work_id="wx1",
        title="文章",
        source_url=WECHAT_TEXT,
        assets=[_image()],
        archive=ArticleArchive(markdown="# 正文"),
    )
    payload = bundle.to_dict()
    restored = ParsedMediaBundle.from_dict(json.loads(json.dumps(payload, ensure_ascii=False)))
    assert restored.platform is Platform.WECHAT
    assert restored.assets[0].kind is AssetKind.IMAGE
    assert restored.archive.markdown == "# 正文"
    restored.validate()


# ---------------------------------------------------------------------------
# 路由降级
# ---------------------------------------------------------------------------
class StubEngine:
    def __init__(self, engine_id: str, outcome, label: str | None = None) -> None:
        self.id = engine_id
        self.label = label or engine_id
        self.outcome = outcome
        self.calls = 0

    def parse(self, detection, options):
        self.calls += 1
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome() if callable(self.outcome) else self.outcome


def _bundle(platform: Platform) -> ParsedMediaBundle:
    return ParsedMediaBundle(
        platform=platform,
        content_kind=ContentKind.VIDEO,
        work_id="abc",
        title="测试",
        source_url="https://v.douyin.com/abc/",
        assets=[_image()],
    )


def test_router_degrades_when_material_engine_fails():
    router = Router(engines={})
    failing = StubEngine("material", EngineError(Reason.CDN_403, "直链 403"))
    fallback = StubEngine("sniff", lambda: _bundle(Platform.DOUYIN))
    router.register(failing, platforms=[Platform.DOUYIN])
    router.register(fallback, platforms=[Platform.DOUYIN])
    router.plan[Platform.DOUYIN] = ("material", "sniff")

    decision = router.route(DOUYIN_TEXT, ParseOptions())
    assert decision.bundle is not None
    assert decision.bundle.engine == "sniff"
    assert decision.bundle.degraded is True
    assert [record.engine for record in decision.history] == ["material", "sniff"]
    assert failing.calls == 1


def test_router_never_degrades_for_doubao():
    router = Router(engines={})
    router.register(StubEngine("material", EngineError(Reason.UNSUPPORTED, "适配器拒绝")), platforms=[Platform.DOUBAO])
    router.register(StubEngine("sniff", lambda: _bundle(Platform.DOUBAO)), platforms=[Platform.DOUBAO])
    router.plan[Platform.DOUBAO] = ("material",)

    decision = router.route(DOUBAO_TEXT, ParseOptions())
    assert decision.bundle is None
    assert decision.code == Reason.UNSUPPORTED.value
    assert [record.engine for record in decision.history] == ["material"]


def test_router_rejects_bundle_violating_contract():
    broken = _bundle(Platform.DOUYIN)
    broken.assets[0].http_headers = {}
    router = Router(engines={})
    router.register(StubEngine("material", broken), platforms=[Platform.DOUYIN])
    router.register(StubEngine("sniff", lambda: _bundle(Platform.DOUYIN)), platforms=[Platform.DOUYIN])
    router.plan[Platform.DOUYIN] = ("material", "sniff")

    decision = router.route(DOUYIN_TEXT, ParseOptions())
    assert decision.bundle is not None
    assert decision.bundle.engine == "sniff"
    assert decision.history[0].outcome == "rejected"


def test_material_engine_uses_registry_adapter(tmp_path):
    class FakeAdapter:
        platform_id = "doubao"

        def parse(self, share_text, options=None):
            return {
                "success": True,
                "title": "豆包原图",
                "work_id": "w123",
                "assets": [
                    {
                        "url": "https://p3.doubao.com/a.webp",
                        "type": "image",
                        "headers": {"Referer": "https://www.doubao.com/", "User-Agent": "UA"},
                    }
                ],
            }

    engine = MaterialEngine(adapters={Platform.DOUBAO: FakeAdapter()})
    router = Router(engines={})
    router.register(engine)
    router.plan[Platform.DOUBAO] = ("material",)

    bundle = router.parse(DOUBAO_TEXT, ParseOptions(output_dir=str(tmp_path)))
    assert bundle.platform is Platform.DOUBAO
    assert bundle.work_id == "w123"
    assert bundle.assets[0].url.endswith("a.webp")
    assert bundle.assets[0].http_headers["Referer"] == "https://www.doubao.com/"


# ---------------------------------------------------------------------------
# 命名 / 目录
# ---------------------------------------------------------------------------
def test_safe_filename_and_dir(tmp_path):
    cleaned = safe_filename('a/b:c*?"<>|')
    assert cleaned.startswith("a_b_c")
    assert not set(cleaned) & set('/\\:*?"<>|')
    assert len(safe_filename("长" * 200)) <= 96
    assert ensure_writable(tmp_path).ok is True

    folder = resolve_output_dir(tmp_path, _bundle(Platform.DOUYIN))
    assert folder.parent.name == "抖音"
    assert folder.parent.parent == tmp_path


def test_plan_files_names_are_unique(tmp_path):
    bundle = ParsedMediaBundle(
        platform=Platform.DOUYIN,
        content_kind=ContentKind.NOTE,
        work_id="n1",
        title="同名标题",
        source_url="https://v.douyin.com/n1/",
        assets=[_image(1, "https://cdn.example.com/a.jpg"), _image(2, "https://cdn.example.com/a.jpg")],
    )
    plan = plan_files(bundle, tmp_path)
    assert set(plan) == {1, 2}
    assert plan[1] != plan[2]
    assert all(str(path).startswith(str(tmp_path)) for path in plan.values())


# ---------------------------------------------------------------------------
# 图文包归档
# ---------------------------------------------------------------------------
def test_wechat_article_package(tmp_path):
    bundle = ParsedMediaBundle(
        platform=Platform.WECHAT,
        content_kind=ContentKind.ARTICLE,
        work_id="wx001",
        title="一篇测试文章",
        author="作者",
        source_url=WECHAT_TEXT,
        assets=[_image(1, "https://mmbiz.qpic.cn/a.jpg"), _image(2, "https://mmbiz.qpic.cn/b.jpg")],
        archive=ArticleArchive(
            markdown="# 一篇测试文章\n\n正文段落\n\n![图](https://mmbiz.qpic.cn/a.jpg)",
            title="一篇测试文章",
        ),
    )
    package = write_article_package(
        bundle,
        tmp_path,
        image_map={"https://mmbiz.qpic.cn/a.jpg": "assets/01_图_1.jpg"},
        files=[(bundle.assets[0], "assets/01_图_1.jpg")],
    )
    assert package.markdown.is_file()
    text = package.markdown.read_text(encoding="utf-8")
    assert "assets/01_图_1.jpg" in text
    assert "platform: \"wechat\"" in text
    manifest = json.loads(package.manifest.read_text(encoding="utf-8"))
    assert manifest["files"][0]["path"] == "assets/01_图_1.jpg"
    assert manifest["article"]["markdown"] == "article.md"
    assert (tmp_path / "assets").is_dir()


# ---------------------------------------------------------------------------
# 去水印兜底
# ---------------------------------------------------------------------------
def test_watermark_plan_only_targets_fallback_images():
    bundle = ParsedMediaBundle(
        platform=Platform.DOUYIN,
        content_kind=ContentKind.NOTE,
        work_id="n2",
        title="t",
        source_url="https://v.douyin.com/n2/",
        assets=[_image(), _image(2, "https://cdn.example.com/b.jpg")],
    )
    bundle.assets[1].is_original = True
    bundle.assets[1].watermark = WatermarkStatus.ORIGINAL
    plan = build_plan(bundle, ParseOptions(remove_watermark=True))
    assert plan.enabled is True
    assert [asset.index for asset in plan.targets] == [1]

    off = build_plan(bundle, ParseOptions(remove_watermark=False))
    assert off.enabled is False
    assert off.skipped_reason


def test_watermark_failure_keeps_original(tmp_path):
    source = tmp_path / "1.jpg"
    source.write_bytes(b"fake-jpeg-bytes")
    asset = _image()

    def boom(_src, _dst):
        raise RuntimeError("模型炸了")

    results = process_files([(asset, source, tmp_path / "1_clean.jpg")], processor=boom)
    assert asset.watermark is WatermarkStatus.FALLBACK_FAILED
    assert source.is_file()
    assert not (tmp_path / "1_clean.jpg").exists()
    assert results[0].status is WatermarkStatus.FALLBACK_FAILED


def test_watermark_success_marks_applied(tmp_path):
    source = tmp_path / "1.jpg"
    source.write_bytes(b"fake-jpeg-bytes")

    def fake(_src, dst):
        Path(dst).write_bytes(b"clean")
        return "unit-test"

    asset = _image()
    process_files([(asset, source, tmp_path / "1_clean.jpg")], processor=fake)
    assert asset.watermark is WatermarkStatus.FALLBACK_APPLIED
    assert asset.extras["watermark_method"] == "unit-test"


# ---------------------------------------------------------------------------
# 下载器
# ---------------------------------------------------------------------------
class _RangeHandler(http.server.BaseHTTPRequestHandler):
    payload = b"x" * (300 * 1024)
    deny_once: set[str] = set()

    def log_message(self, *args):  # noqa: D401 - 静音
        return

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/deny"):
            self.send_response(403)
            self.end_headers()
            return
        data = self.payload
        range_header = self.headers.get("Range")
        if range_header:
            start, _, end = range_header.split("=", 1)[1].partition("-")
            begin = int(start or 0)
            finish = int(end) if end else len(data) - 1
            chunk = data[begin : finish + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {begin}-{finish}/{len(data)}")
            self.send_header("Content-Length", str(len(chunk)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(chunk)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def http_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RangeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(autouse=True)
def _small_multiconn(monkeypatch):
    from app.material_studio import download as download_module

    monkeypatch.setattr(download_module, "MULTICONN_MIN_BYTES", 64 * 1024)


def test_downloader_multiconn(http_server, tmp_path):
    asset = MediaAsset(
        index=1,
        kind=AssetKind.VIDEO,
        url=f"{http_server}/video.bin",
        filename="video.mp4",
        http_headers={"Referer": "https://www.douyin.com/", "User-Agent": "UA"},
        allow_multiconn=True,
    )
    result = AssetDownloader(conns=4).download(asset, tmp_path / "video.mp4")
    assert result.ok is True
    assert (tmp_path / "video.mp4").stat().st_size == len(_RangeHandler.payload)


def test_downloader_switches_to_backup_on_403(http_server, tmp_path):
    asset = MediaAsset(
        index=1,
        kind=AssetKind.IMAGE,
        url=f"{http_server}/deny/1.jpg",
        backup_urls=[f"{http_server}/ok.jpg"],
        filename="1.jpg",
        http_headers={"Referer": "https://www.douyin.com/", "User-Agent": "UA"},
    )
    result = AssetDownloader().download(asset, tmp_path / "1.jpg")
    assert result.ok is True
    assert result.url.endswith("ok.jpg")
    assert (tmp_path / "1.jpg").is_file()


def test_attach_local_paths(tmp_path):
    bundle = ParsedMediaBundle(
        platform=Platform.DOUYIN,
        content_kind=ContentKind.NOTE,
        work_id="n3",
        title="t",
        source_url="https://v.douyin.com/n3/",
        assets=[_image()],
    )
    target = tmp_path / "1.jpg"
    target.write_bytes(b"x")
    from app.material_studio.download import DownloadResult

    attach_local_paths(bundle, [DownloadResult(index=1, path=target, ok=True, bytes=1)])
    assert bundle.assets[0].extras["local_path"] == str(target)


# ---------------------------------------------------------------------------
# 批量队列
# ---------------------------------------------------------------------------
class _FakeClock:
    """throttle 用：sleep 时推进时间，避免真实等待。"""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _fake_throttle() -> Throttle:
    clock = _FakeClock()
    return Throttle(jitter_ms=0, clock=clock, sleeper=clock.sleep)


def test_split_batch_and_plan():
    texts = split_batch(f"{DOUYIN_TEXT}\n{XHS_TEXT}\n\nhttps://example.com/x")
    assert len(texts) == 3
    router = build_router()
    queue = BatchQueue(router=router)
    items = queue.plan(texts)
    assert [item.platform for item in items[:2]] == [Platform.DOUYIN, Platform.XIAOHONGSHU]
    assert items[2].status == STATUS_FAILED


def test_throttle_spacing_and_backoff():
    now = [0.0]
    slept: list[float] = []

    def clock():
        return now[0]

    def sleeper(seconds: float):
        slept.append(seconds)
        now[0] += seconds

    throttle = Throttle(jitter_ms=0, clock=clock, sleeper=sleeper)
    assert throttle.acquire(Platform.DOUYIN, seed=0) == 0
    waited = throttle.acquire(Platform.DOUYIN, seed=0)
    assert waited >= 3000
    assert throttle.penalise(Platform.DOUYIN, Reason.CAPTCHA.value) == pytest.approx(2.0)
    assert throttle.delay_ms(Platform.DOUYIN, seed=0) > 3000
    throttle.penalise(Platform.DOUYIN, None)
    assert throttle.delay_ms(Platform.DOUYIN, seed=0) <= 3000


def test_batch_circuit_breaker(tmp_path):
    router = Router(engines={})
    router.register(StubEngine("material", EngineError(Reason.CAPTCHA, "验证码")), platforms=[Platform.DOUYIN])
    router.plan[Platform.DOUYIN] = ("material",)
    queue = BatchQueue(
        router=router,
        throttle=_fake_throttle(),
        circuit_threshold=2,
    )
    queue.plan([DOUYIN_TEXT, DOUYIN_TEXT, DOUYIN_TEXT, DOUYIN_TEXT])
    summary = queue.run()
    assert summary.circuit_open is True
    assert summary.failed == 2
    assert summary.paused == 2
    assert [item.status for item in queue.items] == [STATUS_FAILED, STATUS_FAILED, STATUS_PAUSED, STATUS_PAUSED]


def test_batch_store_roundtrip(tmp_path):
    store = BatchStore(root=tmp_path / "batches")
    router = Router(engines={})
    router.register(StubEngine("sniff", lambda: _bundle(Platform.DOUYIN)), platforms=[Platform.DOUYIN])
    router.plan[Platform.DOUYIN] = ("sniff",)
    queue = BatchQueue(
        router=router,
        throttle=_fake_throttle(),
    )
    queue.plan([DOUYIN_TEXT])
    summary = queue.run()
    assert summary.done == 1
    assert queue.items[0].status == STATUS_DONE
    store.save("batch-1", queue.items)
    rows = store.list()
    assert rows[0]["batch_id"] == "batch-1"
    assert rows[0]["done"] == 1
    payload = store.load("batch-1")
    assert payload["items"][0]["status"] == STATUS_DONE


# ---------------------------------------------------------------------------
# Flask 蓝图
# ---------------------------------------------------------------------------
def test_flask_blueprint_parse_job(tmp_path):
    from flask import Flask

    from app.material_studio.web_api import build_blueprint

    router = Router(engines={})
    router.register(StubEngine("sniff", lambda: _bundle(Platform.DOUYIN)), platforms=[Platform.DOUYIN])
    router.plan[Platform.DOUYIN] = ("sniff",)

    demo = Flask(__name__)
    demo.register_blueprint(build_blueprint(router=router), url_prefix="/api/material")
    client = demo.test_client()

    health = client.get("/api/material/health").json
    assert health["success"] is True

    detected = client.post("/api/material/detect", json={"text": DOUYIN_TEXT}).json
    assert detected["detection"]["platform"] == "douyin"

    accepted = client.post("/api/material/parse", json={"text": DOUYIN_TEXT})
    assert accepted.status_code == 202
    job_id = accepted.json["job_id"]

    deadline = time.time() + 5
    job = {}
    while time.time() < deadline:
        job = client.get(f"/api/material/jobs/{job_id}").json["job"]
        if job["status"] in ("done", "failed"):
            break
        time.sleep(0.02)
    assert job["status"] == "done"
    assert job["result"]["bundle"]["platform"] == "douyin"


def test_flask_blueprint_needs_bundle_for_download():
    from flask import Flask

    from app.material_studio.web_api import build_blueprint

    demo = Flask(__name__)
    demo.register_blueprint(build_blueprint(router=build_router()), url_prefix="/api/material")
    client = demo.test_client()
    response = client.post("/api/material/download", json={"output_dir": "."})
    assert response.status_code == 400
    assert response.json["code"] == Reason.CONTRACT.value


# ---------------------------------------------------------------------------
# Hook 注册
# ---------------------------------------------------------------------------
def test_install_registers_idempotent_hook():
    from app.material_studio import install

    registry = HookRegistry()
    router = build_router()
    first = install(router, registry=registry)
    second = install(router, registry=registry)
    assert first is second is registry
    names = [hook.name for hook in registry.routers]
    assert names.count("material-studio-router") == 1
    assert registry.find_router(DOUYIN_TEXT) is not None
