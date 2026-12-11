import hashlib
import json
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path

import main
from core.channels_capture import CaptureService, inject_getter, normalize_media
from core.isaac64 import keystream
from core.capture_windows import restore_state


class CaptureTests(unittest.TestCase):
    def test_certificate_cleanup_is_exact_and_idempotent(self):
        from core.capture_windows import remove_capture_certificate
        with patch('winreg.DeleteKey') as delete:
            remove_capture_certificate('A' * 40)
            self.assertEqual(delete.call_args.args[1], r'Software\Microsoft\SystemCertificates\Root\Certificates' + chr(92) + 'A' * 40)
        with patch('winreg.DeleteKey', side_effect=FileNotFoundError):
            remove_capture_certificate('A' * 40)
        with patch('winreg.DeleteKey') as delete:
            with self.assertRaises(ValueError):
                remove_capture_certificate('../Root')
            delete.assert_not_called()

    def test_official_wasm_reference_vectors(self):
        # Obtained from Tencent's public decrypt-video-core/1.3.0 WASM.
        vectors = {
            0: 'e1662af3b7e59867c919ad19055fc8cecea2b154d37e1459b2f96d1da14cef1f',
            123456789: '1f972db9d304b9c779a59f9830f1b03c98e247a4e1102d926996dd61b60d8e67',
            18446744073709551615: '5afbffd76305e81467f97c6370fa07916e9b197611bf5c357a854eb92a6354a1',
        }
        for key, expected in vectors.items():
            self.assertEqual(hashlib.sha256(keystream(key)).hexdigest(), expected)

    def test_capture_preserves_media_token_and_key_without_other_data(self):
        item = normalize_media({'description': 'example', 'cookie': 'DO NOT RETAIN', 'media': [{
            'url': 'https://finder.video.qq.com/video?encfilekey=abc', 'urlToken': '&token=xyz',
            'decodeKey': '18446744073709551615', 'coverUrl': 'https://example.test/cover'}]})
        self.assertEqual(item['url'], 'https://finder.video.qq.com/video?encfilekey=abc&token=xyz')
        self.assertEqual(item['decode_key'], '18446744073709551615')
        self.assertNotIn('DO NOT RETAIN', json.dumps(item))

    def test_capture_rejects_non_wechat_media(self):
        for url in ['file:///a.mp4', 'https://finder.video.qq.com.evil.test/a.mp4', 'http://127.0.0.1/private']:
            self.assertIsNone(normalize_media({'media': [{'url': url}]}))

    def test_capture_status_redacts_signed_url_and_key(self):
        service = CaptureService()
        service.accept({'media': [{'url': 'https://finder.video.qq.com/video', 'decodeKey': '123'}]})
        public = service.status()['items'][0]
        self.assertNotIn('url', public)
        self.assertNotIn('decode_key', public)
        self.assertEqual(service.get(public['id'])['decode_key'], '123')

    def test_getter_hook_preserves_original_return(self):
        original = 'class Video {get media(){return this.objectDesc.media[0]}}'
        updated = inject_getter(original, 'token')
        self.assertIn('/material-downloader/capture?token=token', updated)
        self.assertIn('return this.objectDesc.media[0]', updated)
        self.assertEqual(inject_getter('const x = 1;', 'token'), 'const x = 1;')

    def test_start_requires_origin_and_explicit_consent(self):
        client = main.app.test_client()
        with patch.object(main.capture_service, 'start') as start:
            response = client.post('/api/channels/capture/start', json={'consent': 'temporary-wechat-proxy-and-certificate'})
            self.assertEqual(response.status_code, 403)
            response = client.post('/api/channels/capture/start', headers={'Origin': 'http://localhost'}, json={})
            self.assertEqual(response.status_code, 400)
            start.assert_not_called()

    def test_old_timer_does_not_stop_new_capture(self):
        service = CaptureService()
        service.token = 'new'
        with patch.object(service, 'stop') as stop:
            service.stop_if_current('old')
            stop.assert_not_called()

    def test_proxy_restore_preserves_original_values(self):
        state = {'ours': '127.0.0.1:12345', 'thumbprint': 'A' * 40,
                 'previous': {'ProxyEnable': [1, 4], 'ProxyServer': ['http://127.0.0.1:12450', 1]}}
        with patch.object(Path, 'exists', return_value=True), patch.object(Path, 'read_text', return_value=json.dumps(state)), \
             patch.object(Path, 'unlink'), patch('winreg.OpenKey') as open_key, \
             patch('winreg.QueryValueEx', return_value=(state['ours'], 1)), \
             patch('winreg.SetValueEx') as set_value, patch('core.capture_windows.remove_capture_certificate') as run, \
             patch('core.capture_windows._notify'):
            restore_state('unused')
            self.assertEqual(set_value.call_count, 2)
            self.assertEqual(set_value.call_args.args[-1], 'http://127.0.0.1:12450')
            run.assert_called_once_with('A' * 40)

    def test_proxy_restore_does_not_overwrite_new_user_proxy(self):
        state = {'ours': '127.0.0.1:12345', 'thumbprint': 'A' * 40,
                 'previous': {'ProxyEnable': [0, 4], 'ProxyServer': None}}
        with patch.object(Path, 'exists', return_value=True), patch.object(Path, 'read_text', return_value=json.dumps(state)), \
             patch.object(Path, 'unlink'), patch('winreg.OpenKey'), \
             patch('winreg.QueryValueEx', return_value=('127.0.0.1:9999', 1)), \
             patch('winreg.SetValueEx') as set_value, patch('winreg.DeleteValue') as delete, \
             patch('core.capture_windows.remove_capture_certificate'), patch('core.capture_windows._notify'):
            restore_state('unused')
            set_value.assert_not_called()
            delete.assert_not_called()
