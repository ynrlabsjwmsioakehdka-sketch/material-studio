"""接入层与既有适配器注册表的桥接测试（不联网）。

这一层是 PRD「非侵入式架构」的验收点：新增能力只通过 blueprint + hook
挂到既有 Flask 应用上，原有 ``/api/*`` 路由行为不变。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from flask import Flask

from app.material_studio import build_router
from app.material_studio.contract import (
    ArticleArchive,
    AssetKind,
    ContentKind,
    MediaAsset,
    ParsedMediaBundle,
    Platform,
    WatermarkStatus,
)
from app.material_studio.integrations import (
    BridgeAdapter,
    bundle_to_parsed,
    describe_capabilities,
    install,
    parsed_to_bundle,
)
from app.material_studio.integrations.link_downloader import PLATFORM_IDS


def _bundle(**overrides) -> ParsedMediaBundle:
    payload = dict(
        platform=Platform.DOUYIN,
        content_kind=ContentKind.NOTE,
        work_id="7312345678901234567",
        title="测试作品",
        author="作者",
        source_url="https://v.douyin.com/iAbCdEf/",
        assets=[
            MediaAsset(
                index=1,
                kind=AssetKind.IMAGE,
                url="https://p3.douyin.com/a.jpg",
                backup_urls=["https://p9.douyin.com/a.jpg"],
                filename="01.jpg",
                http_headers={"Referer": "https://www.douyin.com/", "User-Agent": "UA"},
                is_original=False,
                watermark=WatermarkStatus.SKIPPED,
            )
        ],
    )
    payload.update(overrides)
    return ParsedMediaBundle(**payload)


def test_platform_ids_cover_every_platform():
    assert set(PLATFORM_IDS) == {p for p in Platform if p is not Platform.UNKNOWN}
    assert PLATFORM_IDS[Platform.WECHAT] == "wechat"
    assert PLATFORM_IDS[Platform.CHANNELS] == "channels"


def test_bundle_to_parsed_keeps_everything_legacy_needs():
    bundle = _bundle(extras={"aweme_id": "7312345678901234567"})
    parsed = bundle_to_parsed(bundle)
    assert parsed["platform"] == "douyin"
    assert parsed["content_type"] == "note"
    assert parsed["work_id"] == "7312345678901234567"
    assert parsed["aweme_id"] == "7312345678901234567"
    asset = parsed["assets"][0]
    assert asset["url"] == "https://p3.douyin.com/a.jpg"
    assert asset["backup_urls"] == ["https://p9.douyin.com/a.jpg"]
    assert asset["headers"]["Referer"] == "https://www.douyin.com/"
    assert parsed["_request_headers"]["Referer"] == "https://www.douyin.com/"
    # 序列化后的快照（供 /api/parse 回传前端），不是同一个对象
    assert parsed["_material_bundle"]["work_id"] == "7312345678901234567"
    json.dumps(parsed)  # 必须可 JSON 序列化


def test_parsed_to_bundle_roundtrip():
    bundle = _bundle()
    parsed = bundle_to_parsed(bundle)
    restored = parsed_to_bundle(parsed)
    assert restored.platform is Platform.DOUYIN
    assert restored.work_id == "7312345678901234567"
    assert restored.assets[0].url == "https://p3.douyin.com/a.jpg"
    restored.validate()


def test_parsed_to_bundle_keeps_article():
    bundle = _bundle(
        platform=Platform.WECHAT,
        content_kind=ContentKind.ARTICLE,
        work_id="wx001",
        archive=ArticleArchive(markdown="# 标题\n\n正文", title="标题"),
    )
    parsed = bundle_to_parsed(bundle)
    assert parsed["article"]["markdown"].startswith("# 标题")
    restored = parsed_to_bundle(parsed, platform=Platform.WECHAT)
    assert restored.archive is not None
    assert "正文" in restored.archive.markdown


def test_bridge_adapter_shape():
    adapter = BridgeAdapter(platform=Platform.CHANNELS)
    info = adapter.public_info()
    assert info["id"] == "channels"
    assert info["name"] == "视频号"
    assert info["supports_batch"] is False
    assert isinstance(info["options"], list)
    assert adapter.folder_name == "视频号"


def test_install_registers_blueprint_once():
    app = Flask(__name__)
    calls = []

    @app.get("/api/health")
    def health():  # noqa: D401 - 原有路由
        calls.append(1)
        return {"success": True}

    registry = build_router()
    install(app, registry=registry)
    install(app, registry=registry, router=registry)

    rules = [rule.rule for rule in app.url_map.iter_rules() if rule.rule.startswith("/api/material")]
    assert "/api/material/health" in rules
    assert len([rule for rule in rules if rule == "/api/material/health"]) == 1

    client = app.test_client()
    assert client.get("/api/health").json == {"success": True}
    assert calls == [1]
    assert client.get("/api/material/health").json["success"] is True


def test_download_route_uses_bridge(monkeypatch, tmp_path):
    app = Flask(__name__)
    router = build_router()
    install(app, registry=router)

    written: list[Path] = []

    def fake_download(bundle, root, downloader=None, on_result=None, **kwargs):
        from app.material_studio.download import DownloadResult

        target = Path(root) / "01.jpg"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"img")
        written.append(target)
        results = [
            DownloadResult(index=1, path=target, ok=True, bytes=3, url=bundle.assets[0].url)
        ]
        if on_result is not None:
            on_result(results[0])
        return results

    import app.material_studio.integrations.link_downloader as bridge

    class FakeDownloader:
        def __init__(self, *args, **kwargs):
            pass

        def download(self, asset, target):  # pragma: no cover - 走 download_bundle 替身
            raise AssertionError("不应直接调用")

    monkeypatch.setattr(bridge, "AssetDownloader", FakeDownloader)
    monkeypatch.setattr(
        bridge,
        "download_bundle",
        fake_download,
    )

    client = app.test_client()
    response = client.post(
        "/api/material/download",
        json={
            "bundle": _bundle().to_dict(),
            "output_dir": str(tmp_path),
            "workers": 2,
        },
    )
    assert response.status_code == 202
    job_id = response.json["job_id"]

    import time

    job = {}
    for _ in range(200):
        job = client.get(f"/api/material/jobs/{job_id}").json["job"]
        if job["status"] in ("done", "failed"):
            break
        time.sleep(0.02)
    assert job["status"] == "done", json.dumps(job, ensure_ascii=False)
    assert written and written[0].is_file()


def test_describe_capabilities_mentions_all_platforms():
    table = describe_capabilities(build_router())
    assert set(table["platforms"]) >= {"douyin", "bilibili", "doubao", "wechat", "xiaohongshu", "channels"}
    assert "router" in table
