import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from core import ego_douyin
from douyin_parser import DouyinParser


class DouyinCollectionMediaTests(TestCase):
    def test_item_identity_and_real_url_order(self):
        item = {'aweme_id': '7691997214097573587', 'video': {'play_addr': {
            'uri': 'a-video-id', 'url_list': ['https://cdn.example/a', 'https://cdn.example/b']}}}
        parser = DouyinParser()
        parsed = parser.result_from_item(item, 'https://www.douyin.com/video/7691997214097573587')
        self.assertEqual(parsed['assets'][0]['url'], 'https://cdn.example/a')
        self.assertIn('https://cdn.example/b', parsed['assets'][0]['backup_urls'])
        with self.assertRaises(ValueError):
            parser.result_from_item(item, 'https://www.douyin.com/video/7700911737710094186')

    def download(self, body, content_type='video/mp4', length=None):
        parser = DouyinParser()
        response = Mock()
        response.headers = {'content-type': content_type, 'content-length': str(length or len(body))}
        response.iter_content.return_value = [body]
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        parser.session.get = Mock(return_value=response)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        target = Path(temp.name)/'clip.mp4'
        return parser.download_url('https://cdn.example/clip', target), target

    def test_html_or_truncated_media_never_becomes_final_file(self):
        for body, mime, length in [(b'<html>login</html>', 'text/html', None),
                                   (b'not-media-at-all', 'video/mp4', None),
                                   (b'\x00\x00\x00\x18ftypisom', 'video/mp4', 50)]:
            result, target = self.download(body, mime, length)
            self.assertFalse(result['success'])
            self.assertFalse(target.exists())
            self.assertFalse(target.with_suffix('.mp4.part').exists())

    def test_valid_mp4_header_is_atomically_saved(self):
        result, target = self.download(b'\x00\x00\x00\x18ftypisom'+b'\0'*40)
        self.assertTrue(result['success'])
        self.assertTrue(target.is_file())
        self.assertFalse(target.with_suffix('.mp4.part').exists())

    def test_ego_reads_windows_stderr_and_removes_temporary_script(self):
        process = Mock(returncode=0)
        process.communicate.return_value = (b'', b'__MATERIAL_RESULT__{"ok":true}\n')
        with patch.object(ego_douyin.shutil, 'which', return_value='ego-browser.exe'), \
             patch.object(ego_douyin.subprocess, 'Popen', return_value=process) as popen:
            result = ego_douyin._run('console.log("test")')
        self.assertEqual(result, {'ok': True})
        self.assertNotIn('shell', popen.call_args.kwargs)

    def test_ego_does_not_echo_private_runtime_failure(self):
        process = Mock(returncode=1)
        process.communicate.return_value = (b'', b'private-cookie-secret')
        with patch.object(ego_douyin.shutil, 'which', return_value='ego-browser.exe'), \
             patch.object(ego_douyin.subprocess, 'Popen', return_value=process):
            with self.assertRaises(ego_douyin.DouyinBrowserError) as error:
                ego_douyin._run('console.log("test")')
        self.assertNotIn('private-cookie-secret', str(error.exception))
