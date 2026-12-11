import unittest
from pathlib import Path
from unittest.mock import patch

import main
from platform_adapters.channels import ChannelsAdapter


class PlayerTests(unittest.TestCase):
    def test_yuanbao_is_default_and_skips_anonymous_request(self):
        adapter = ChannelsAdapter()
        self.assertEqual(adapter.options[0]['default'], 'yuanbao')
        profile = {'data': {'feedInfo': {'videoUrl': 'https://finder.video.qq.com/a.mp4'}}}
        with patch('core.video_browser.read_channels_profile', return_value=profile) as browser, \
             patch('platform_adapters.channels.requests.post') as http:
            adapter.parse('https://weixin.qq.com/sph/Example')
            browser.assert_called_once()
            http.assert_not_called()

    def test_video_supports_range_and_rejects_unregistered_files(self):
        from uuid import uuid4
        path = Path(__file__).parent / ('player-' + uuid4().hex + '.mp4')
        path.write_bytes(b'0000ftyp' + bytes(range(256)))
        try:
            client = main.app.test_client()
            with patch.object(main.task_manager, 'get', return_value={'files': [str(path)]}):
                response = client.get('/api/tasks/example/media/0', headers={'Range': 'bytes=8-17'})
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.data, bytes(range(10)))
                response.close()
                self.assertEqual(client.get('/api/tasks/example/media/1').status_code, 404)
            with patch.object(main.task_manager, 'get', return_value=None):
                self.assertEqual(client.get('/api/tasks/unknown/media/0').status_code, 404)
            with patch.object(main.task_manager, 'get', return_value={'files': [str(Path(__file__))]}):
                self.assertEqual(client.get('/api/tasks/example/media/0').status_code, 404)
        finally:
            path.unlink(missing_ok=True)
