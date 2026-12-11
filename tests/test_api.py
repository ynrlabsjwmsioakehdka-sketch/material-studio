from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import main


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        main.app.config.update(TESTING=True)
        self.client = main.app.test_client()

    def test_health_and_platform_listing(self) -> None:
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["platforms"], 6)

        response = self.client.get("/api/platforms")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()["platforms"]), 6)

    def test_detect_platform(self) -> None:
        response = self.client.post(
            "/api/detect-platform",
            json={"share_text": "https://mp.weixin.qq.com/s/demo"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["platform"], "wechat")

    def test_missing_parse_is_not_accepted(self) -> None:
        response = self.client.post(
            "/api/download",
            json={"parse_id": "does-not-exist"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.get_json()["success"])

    def test_default_output_dir_is_writable_or_falls_back(self) -> None:
        response = self.client.get("/api/default-output-dir")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        output = Path(data["output_dir"])
        self.assertTrue(output.exists())
        self.assertEqual(main.resolve_download_dir(data["output_dir"]), output)

    def test_validate_output_dir_rejects_a_file_path(self) -> None:
        response = self.client.post(
            "/api/validate-output-dir",
            json={"path": str(Path(__file__).resolve())},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertFalse(data["writable"])

    def test_folder_browser_lists_real_directories(self) -> None:
        current = Path(__file__).resolve().parent.parent
        response = self.client.post(
            "/api/browse-folders",
            json={"path": str(current)},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(Path(data["path"]), current)
        names = {item["name"] for item in data["directories"]}
        self.assertIn("tests", names)
        self.assertIn("web", names)

    def test_folder_browser_rejects_file_paths(self) -> None:
        response = self.client.post(
            "/api/browse-folders",
            json={"path": str(Path(__file__).resolve())},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json()["success"])

    def test_wechat_preview_is_proxied_with_local_url(self) -> None:
        class FakeResponse:
            content = b"image-bytes"
            headers = {"Content-Type": "image/png"}

            def raise_for_status(self) -> None:
                return None

        class FakeSession:
            def get(self, url, **kwargs):
                self.url = url
                self.kwargs = kwargs
                return FakeResponse()

        class FakeAdapter:
            session = FakeSession()

        parse_id = main._cache_parse_result(
            {
                "platform": "wechat",
                "source_url": "https://mp.weixin.qq.com/s/demo",
                "final_url": "https://mp.weixin.qq.com/s/demo",
                "assets": [
                    {
                        "type": "image",
                        "index": 1,
                        "url": "https://example.com/image.png",
                    }
                ],
            }
        )
        with patch.object(main.registry, "get", return_value=FakeAdapter()):
            response = self.client.get(f"/api/preview-image/{parse_id}/1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"image-bytes")
        self.assertEqual(response.mimetype, "image/png")


if __name__ == "__main__":
    unittest.main()
