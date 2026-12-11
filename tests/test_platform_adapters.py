from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

from core.browser import RenderedPage
from platform_adapters import build_default_registry
from platform_adapters.bilibili import BilibiliAdapter
from platform_adapters.doubao import DoubaoAdapter
from platform_adapters.wechat import WechatAdapter


class FakeResponse:
    def __init__(self, html_text: str, url: str) -> None:
        self.content = html_text.encode("utf-8")
        self.url = url

    def raise_for_status(self) -> None:
        return None


class FakeSession:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response

    def get(self, *_args, **_kwargs):
        return self.response


class FakeWechatSession:
    def __init__(self, html_text: str) -> None:
        self.article = FakeResponse(html_text, "https://mp.weixin.qq.com/s/demo")

    def get(self, url, *_args, **_kwargs):
        if "example.com/cover.png" in url:
            response = FakeResponse("image-bytes", "https://example.com/cover.png")
            response.content = b"fake-image"
            response.headers = {"Content-Type": "image/png"}
            return response
        response = self.article
        response.headers = {"Content-Type": "text/html; charset=utf-8"}
        return response


class DummyTask:
    def __init__(self) -> None:
        self.files: list[str] = []
        self.warnings: list[str] = []

    def update(self, **_updates) -> None:
        return None

    def add_file(self, path) -> None:
        self.files.append(str(path))

    def add_warning(self, message: str) -> None:
        self.warnings.append(message)


class PlatformAdapterTests(unittest.TestCase):
    def test_registry_and_platform_detection(self) -> None:
        registry = build_default_registry()
        self.assertEqual(
            [item["id"] for item in registry.public_platforms()],
            ["douyin", "bilibili", "doubao", "wechat", "xiaohongshu", "channels"],
        )
        self.assertEqual(
            registry.detect("https://www.bilibili.com/video/BV1xx411c7mD").platform_id,
            "bilibili",
        )
        self.assertEqual(
            registry.detect("https://www.doubao.com/thread/demo").platform_id,
            "doubao",
        )
        self.assertEqual(
            registry.detect("https://doubao.com/s/AbC123_x").platform_id,
            "doubao",
        )
        self.assertEqual(
            registry.detect("https://mp.weixin.qq.com/s/demo").platform_id,
            "wechat",
        )

    def test_wechat_article_conversion_keeps_structure(self) -> None:
        html = """
        <html>
          <head><meta property="og:title" content="一篇测试文章" /></head>
          <body>
            <div id="js_content">
              <h2>章节</h2>
              <p>正文 <strong>重点</strong></p>
              <p><img data-src="https://example.com/cover.png" alt="封面" /></p>
              <pre><code>print("hello")</code></pre>
              <table><tr><th>字段</th><th>值</th></tr><tr><td>A</td><td>1</td></tr></table>
            </div>
          </body>
        </html>
        """
        adapter = WechatAdapter()
        adapter.session = FakeSession(
            FakeResponse(html, "https://mp.weixin.qq.com/s/demo")
        )

        result = adapter.parse("https://mp.weixin.qq.com/s/demo")
        markdown = result["_article"]["markdown"]
        self.assertEqual(result["title"], "一篇测试文章")
        self.assertEqual(result["asset_count"], 1)
        self.assertIn("## 章节", markdown)
        self.assertIn("**重点**", markdown)
        self.assertIn("```", markdown)
        self.assertIn("| 字段 | 值 |", markdown)
        self.assertIn("__WX_IMG_001__", markdown)
        self.assertEqual(
            WechatAdapter._remove_empty_tables("|  |  |\n| --- | --- |\n|  |  |\n"),
            "",
        )
        markdown, missing = WechatAdapter._ensure_image_references(
            "正文\n![图片](assets/img-003.png)\n",
            ["assets/img-001.png", "assets/img-003.png"],
        )
        self.assertEqual(missing, ["assets/img-001.png"])
        self.assertIn("## 图片资源", markdown)
        self.assertIn("![图片](assets/img-001.png)", markdown)

    def test_wechat_download_writes_markdown_and_assets(self) -> None:
        html = """
        <html><head><meta property="og:title" content="保存测试" /></head>
        <body><div id="js_content"><p>正文</p>
        <img data-src="https://example.com/cover.png" /></div></body></html>
        """
        adapter = WechatAdapter()
        adapter.session = FakeWechatSession(html)
        parsed = adapter.parse("https://mp.weixin.qq.com/s/demo")
        task = DummyTask()

        directory = Path(__file__).resolve().parent / f"test-output-{uuid4().hex}"
        directory.mkdir()
        try:
            output = adapter.download(parsed, directory, {}, task)
            markdown_files = list(output.glob("*.md"))
            asset_files = list(output.glob("*-assets/*"))
            self.assertEqual(len(markdown_files), 1)
            self.assertEqual(len(asset_files), 1)
            markdown = markdown_files[0].read_text(encoding="utf-8")
            self.assertTrue(markdown.startswith("# 保存测试\n"))
            self.assertIn("> 公众号：微信公众号", markdown)
            self.assertIn("> 原文：[https://mp.weixin.qq.com/s/demo]", markdown)
            self.assertIn("![", markdown)
            self.assertNotIn("__WX_IMG_", markdown)
        finally:
            shutil.rmtree(directory, ignore_errors=True)

    def test_wechat_browser_mode_uses_rendered_dom_and_cookies(self) -> None:
        html = """
        <html><head><meta property="og:title" content="浏览器文章" /></head>
        <body><div id="js_content"><p>浏览器正文</p></div></body></html>
        """
        adapter = WechatAdapter()
        rendered = RenderedPage(
            html=html,
            final_url="https://mp.weixin.qq.com/s/browser-demo",
            cookies=(
                {
                    "name": "wx_test",
                    "value": "ok",
                    "domain": ".weixin.qq.com",
                    "path": "/",
                },
            ),
        )
        with patch("platform_adapters.wechat.render_page_html", return_value=rendered):
            result = adapter.parse(
                "https://mp.weixin.qq.com/s/browser-demo",
                {"source_mode": "browser"},
            )
        self.assertEqual(result["title"], "浏览器文章")
        self.assertIn("浏览器正文", result["_article"]["markdown"])
        self.assertTrue(result["warnings"])
        self.assertEqual(adapter.session.cookies.get("wx_test"), "ok")

    def test_wechat_ignores_decomposed_descendant_tags(self) -> None:
        html = """
        <html><body><div id="js_content">
          <div style="display:none"><span>tracking node</span></div>
          <p>可见正文</p>
        </div></body></html>
        """
        adapter = WechatAdapter()
        adapter.session = FakeSession(
            FakeResponse(html, "https://mp.weixin.qq.com/s/hidden-demo")
        )
        result = adapter.parse("https://mp.weixin.qq.com/s/hidden-demo")
        self.assertIn("可见正文", result["_article"]["markdown"])

    def test_wechat_keeps_lazy_placeholder_images_with_real_data_src(self) -> None:
        html = """
        <html><body><div id="js_content">
          <p>正文</p>
          <img class="js_img_placeholder" data-src="https://example.com/lazy.png" />
        </div></body></html>
        """
        adapter = WechatAdapter()
        adapter.session = FakeSession(
            FakeResponse(html, "https://mp.weixin.qq.com/s/lazy-demo")
        )
        result = adapter.parse("https://mp.weixin.qq.com/s/lazy-demo")
        self.assertEqual(result["asset_count"], 1)

    def test_doubao_page_data_image_extraction(self) -> None:
        encoded = json.dumps(
            [
                {
                    "data": {
                        "message_snapshot": {
                            "message_list": [
                                {
                                    "content_block": [
                                        {
                                            "content_v2": json.dumps(
                                                {
                                                    "creation_block": {
                                                        "creations": [
                                                            {
                                                                "image": {
                                                                    "image_ori_raw": {
                                                                        "url": "https://example.com/a.png",
                                                                        "width": 1024,
                                                                        "height": 768,
                                                                    }
                                                                }
                                                            }
                                                        ]
                                                    }
                                                }
                                            )
                                        }
                                    ]
                                }
                            ]
                        }
                    }
                }
            ]
        )
        page = (
            'data-script-src="modern-run-router-data-fn" '
            f'data-fn-args="{encoded.replace(chr(34), "&quot;")}" nonce="x"'
        )
        images = DoubaoAdapter()._extract_images(page)
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["url"], "https://example.com/a.png")

    def test_doubao_thread_uses_prefix_specific_share_api(self) -> None:
        payload = {
            "code": 0,
            "data": {
                "share_info": {
                    "share_name": "真实标题",
                    "user": {"nick_name": "创作者"},
                },
                "message_snapshot": {
                    "message_list": [
                        {
                            "content_block": [
                                {
                                    "content_v2": json.dumps(
                                        {
                                            "creation_block": {
                                                "creations": [
                                                    {
                                                        "image": {
                                                            "image_ori_raw": {
                                                                "url": "https://example.com/raw.png",
                                                                "width": 2048,
                                                                "height": 2048,
                                                            }
                                                        }
                                                    }
                                                ]
                                            }
                                        }
                                    )
                                }
                            ]
                        }
                    ]
                },
            },
        }

        class ApiResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return payload

        class ApiSession:
            def __init__(self):
                self.calls = []

            def post(self, url, **kwargs):
                self.calls.append((url, kwargs))
                return ApiResponse()

            def get(self, *_args, **_kwargs):
                raise AssertionError("API success must not fetch the landing page")

        adapter = DoubaoAdapter()
        adapter.session = ApiSession()
        result = adapter.parse("https://www.doubao.com/thread/a123456")
        self.assertEqual(result["asset_count"], 1)
        self.assertEqual(result["title"], "真实标题")
        self.assertEqual(result["author"], "创作者")
        self.assertIn("/alice/message/share/get", adapter.session.calls[0][0])
        self.assertEqual(result["assets"][0]["url"], "https://example.com/raw.png")

    def test_bilibili_parse_normalizes_metadata(self) -> None:
        class FakeYDL:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def extract_info(self, _url, download=False):
                if download:
                    raise AssertionError("parse must not download")
                return {
                    "id": "BVTEST",
                    "title": "测试视频",
                    "uploader": "UP",
                    "thumbnail": "https://example.com/cover.jpg",
                    "height": 720,
                    "formats": [{"height": 720, "vcodec": "avc", "acodec": "none"}],
                    "webpage_url": "https://www.bilibili.com/video/BVTEST",
                }

        class FakeModule:
            YoutubeDL = lambda _options: FakeYDL()

        adapter = BilibiliAdapter()
        original = adapter._yt_dlp
        adapter._yt_dlp = lambda: FakeModule
        try:
            result = adapter.parse("https://www.bilibili.com/video/BVTEST")
        finally:
            adapter._yt_dlp = original

        self.assertEqual(result["work_id"], "BVTEST")
        self.assertEqual(result["author"], "UP")
        self.assertEqual(result["assets"][0]["height"], 720)

    def test_bilibili_uses_browser_headers_and_cookie_retry(self) -> None:
        captured: list[dict] = []

        class FakeYDL:
            def __init__(self, options):
                captured.append(options)

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def extract_info(self, _url, download=False):
                if "cookiesfrombrowser" in captured[-1]:
                    raise RuntimeError("cookie db locked")
                return {
                    "id": "BVRETRY",
                    "title": "回退视频",
                    "uploader": "UP",
                    "formats": [{"height": 480, "vcodec": "avc", "acodec": "none"}],
                    "webpage_url": "https://www.bilibili.com/video/BVRETRY",
                }

        class FakeModule:
            YoutubeDL = FakeYDL

        adapter = BilibiliAdapter()
        original = adapter._yt_dlp
        adapter._yt_dlp = lambda: FakeModule
        try:
            result = adapter.parse(
                "https://www.bilibili.com/video/BVRETRY",
                {"cookie_browser": "edge"},
            )
        finally:
            adapter._yt_dlp = original

        self.assertEqual(len(captured), 2)
        self.assertIn("cookiesfrombrowser", captured[0])
        self.assertNotIn("cookiesfrombrowser", captured[1])
        self.assertEqual(
            captured[0]["http_headers"]["Referer"],
            "https://www.bilibili.com/",
        )
        self.assertEqual(
            captured[0]["http_headers"]["Origin"],
            "https://www.bilibili.com",
        )
        self.assertTrue(result["warnings"])

    def test_bilibili_download_finds_bracketed_bv_filename(self) -> None:
        captured: list[dict] = []

        class FakeYDL:
            def __init__(self, options):
                self.options = options
                captured.append(options)

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def download(self, _urls):
                target = Path(self.options["outtmpl"].replace("%(ext)s", "mp4"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"fake-mp4")

        class FakeModule:
            YoutubeDL = FakeYDL

        class DummyTask:
            def __init__(self):
                self.files = []
                self.warnings = []

            def update(self, **_updates):
                return None

            def add_file(self, path):
                self.files.append(str(path))

            def add_warning(self, message):
                self.warnings.append(message)

        adapter = BilibiliAdapter()
        original = adapter._yt_dlp
        adapter._yt_dlp = lambda: FakeModule
        directory = Path(__file__).resolve().parent / f"test-output-{uuid4().hex}"
        try:
            parsed = {
                "title": "标题",
                "work_id": "BV1TEST",
                "source_url": "https://www.bilibili.com/video/BV1TEST",
            }
            output = adapter.download(parsed, directory, {}, DummyTask())
            self.assertTrue(output.exists())
            self.assertTrue(list(output.glob("*.mp4")))
        finally:
            adapter._yt_dlp = original
            shutil.rmtree(directory, ignore_errors=True)

    def test_bilibili_public_stream_selection_respects_quality(self) -> None:
        selected = BilibiliAdapter._select_public_streams(
            {
                "dash": {
                    "video": [
                        {
                            "id": 80,
                            "height": 1080,
                            "width": 1920,
                            "bandwidth": 2_000,
                            "baseUrl": "https://example.com/1080.m4s",
                        },
                        {
                            "id": 32,
                            "height": 480,
                            "width": 854,
                            "bandwidth": 900,
                            "baseUrl": "https://example.com/480.m4s",
                        },
                    ],
                    "audio": [
                        {
                            "bandwidth": 128,
                            "baseUrl": "https://example.com/audio.m4s",
                        }
                    ],
                }
            },
            "480",
        )
        self.assertEqual(selected["height"], 480)
        self.assertTrue(selected["video_url"].endswith("480.m4s"))
        self.assertTrue(selected["audio_url"].endswith("audio.m4s"))

    def test_bilibili_download_falls_back_after_media_error(self) -> None:
        class FakeYDL:
            def __init__(self, _options):
                return None

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def download(self, _urls):
                raise RuntimeError("HTTP Error 412: Precondition Failed")

        class FakeModule:
            YoutubeDL = FakeYDL

        class DummyTask:
            def __init__(self):
                self.warnings = []

            def update(self, **_updates):
                return None

            def add_warning(self, message):
                self.warnings.append(message)

        adapter = BilibiliAdapter()
        original_yt_dlp = adapter._yt_dlp
        original_parse_fallback = adapter._parse_public_fallback
        original_download_fallback = adapter._download_public_streams
        directory = Path(__file__).resolve().parent / f"test-output-{uuid4().hex}"
        expected = directory / "fallback"
        try:
            adapter._yt_dlp = lambda: FakeModule
            adapter._parse_public_fallback = (
                lambda _url, _options, _errors: {"_public_streams": {"video_url": "ok"}}
            )
            adapter._download_public_streams = (
                lambda _parsed, _output_dir, _task: expected
            )
            result = adapter.download(
                {
                    "title": "fallback",
                    "work_id": "BVFALLBACK",
                    "source_url": "https://www.bilibili.com/video/BVFALLBACK",
                },
                directory,
                {},
                DummyTask(),
            )
            self.assertEqual(result, expected)
        finally:
            adapter._yt_dlp = original_yt_dlp
            adapter._parse_public_fallback = original_parse_fallback
            adapter._download_public_streams = original_download_fallback
            shutil.rmtree(directory, ignore_errors=True)

    def test_bilibili_public_fallback_uses_anonymous_apis(self) -> None:
        """The 412 safety net must avoid the TLS-blocked webpage host."""

        class FakeApiResponse:
            def __init__(self, payload: dict):
                self.payload = payload

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return self.payload

        view_payload = {
            "code": 0,
            "data": {
                "bvid": "BVTEST",
                "aid": 42,
                "cid": 555,
                "title": "接口标题",
                "duration": 61,
                "pic": "https://example.com/cover.jpg",
                "owner": {"name": "接口UP"},
                "pages": [{"page": 1, "cid": 555, "duration": 61}],
            },
        }
        play_payload = {
            "code": 0,
            "data": {
                "quality": 64,
                "accept_quality": [80, 64, 32],
                "dash": {
                    "video": [
                        {
                            "id": 64,
                            "height": 720,
                            "width": 1280,
                            "bandwidth": 1_500_000,
                            "baseUrl": "https://up.m4s/720",
                        }
                    ],
                    "audio": [{"bandwidth": 128_000, "baseUrl": "https://up.m4s/a"}],
                },
            },
        }
        responses = [
            FakeApiResponse({"code": 0, "data": {"b_3": "buvid-3", "b_4": "buvid-4"}}),
            FakeApiResponse(view_payload),
            FakeApiResponse(play_payload),
        ]
        requested_urls: list[str] = []

        def fake_get(url, **_kwargs):
            requested_urls.append(url)
            return responses.pop(0)

        adapter = BilibiliAdapter()
        with patch.object(adapter.session, "get", side_effect=fake_get):
            result = adapter._parse_public_fallback(
                "https://www.bilibili.com/video/BVAPI?p=1",
                {"quality": "best"},
                ["HTTP Error 412: Precondition Failed"],
            )

        self.assertTrue(
            all("www.bilibili.com/video" not in url for url in requested_urls),
            f"fallback must not scrape the webpage host: {requested_urls}",
        )
        self.assertEqual(requested_urls[0], "https://api.bilibili.com/x/frontend/finger/spi")
        self.assertIn("/x/web-interface/view", requested_urls[1])
        self.assertIn("/x/player/playurl", requested_urls[2])
        self.assertEqual(adapter.session.cookies.get("buvid3", domain=".bilibili.com"), "buvid-3")
        self.assertEqual(result["title"], "接口标题")
        self.assertEqual(result["author"], "接口UP")
        self.assertEqual(result["assets"][0]["height"], 720)
        self.assertEqual(result["_public_streams"]["video_url"], "https://up.m4s/720")
        self.assertEqual(result["assets"][0]["duration"], 61)
        self.assertTrue(any("720P" in item or "1080P" in item for item in result["warnings"]))


if __name__ == "__main__":
    unittest.main()
