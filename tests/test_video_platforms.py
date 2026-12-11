import json
import shutil
from contextlib import contextmanager
from uuid import uuid4
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.isaac64 import decrypt_prefix
from core.video_download import download_video
from platform_adapters import build_default_registry
from platform_adapters.channels import ChannelsAdapter
from platform_adapters.xiaohongshu import XiaohongshuAdapter


@contextmanager
def test_directory():
    # Python 3.13's Windows mkdtemp ACL (0700) conflicts with managed test users.
    root = Path(__file__).resolve().parent / ('video-test-' + uuid4().hex)
    root.mkdir()
    try:
        yield root
    finally:
        assert root.parent == Path(__file__).resolve().parent
        shutil.rmtree(root)


class VideoPlatformTests(unittest.TestCase):
    def test_share_text_preserves_security_token(self):
        adapter = XiaohongshuAdapter()
        url = adapter.extract_url('21 【标题】 https://www.xiaohongshu.com/discovery/item/abc?xsec\\_token=a_b=&xsec_source=pc_share)。')
        self.assertEqual(url, 'https://www.xiaohongshu.com/discovery/item/abc?xsec_token=a_b=&xsec_source=pc_share')
        self.assertEqual(build_default_registry().detect('https://xhslink.com/a/abc').platform_id, 'xiaohongshu')
        self.assertEqual(build_default_registry().detect('https://weixin.qq.com/sph/ApY8h3x7Vx').platform_id, 'channels')
        self.assertIsNone(build_default_registry().detect('https://weixin.qq.com.evil.test/sph/abc'))

    def test_xhs_state_undefined_does_not_change_title(self):
        note = {'noteId': 'abc', 'title': 'undefined test', 'video': {'media': {'stream': {
            'h264': [{'masterUrl': 'https://cdn.test/720.mp4', 'height': 720}],
            'h265': [{'masterUrl': 'https://cdn.test/1080.mp4', 'height': 1080}]}}}}
        state = {'note': {'noteDetailMap': {'other': {'note': {'title': 'wrong'}}, 'abc': {'note': note}}}}
        raw = json.dumps(state)[:-1] + ', "unused":undefined}'
        result = XiaohongshuAdapter().parse_html('<script>window.__INITIAL_STATE__=' + raw + '</script>', 'https://www.xiaohongshu.com/explore/abc')
        self.assertEqual(result['title'], 'undefined test')
        self.assertEqual(result['assets'][0]['url'], 'https://cdn.test/1080.mp4')
        self.assertEqual(len(result['assets'][0]['backup_urls']), 1)

    def test_xhs_missing_note_is_not_replaced_by_recommendation(self):
        with self.assertRaises(ValueError):
            XiaohongshuAdapter().parse_html('<script>window.__INITIAL_STATE__={"note":{"noteDetailMap":{}}}</script>', 'https://www.xiaohongshu.com/explore/abc')

    def test_xhs_trailing_script_statements_do_not_break_parse(self):
        # XHS pages embed statements after the JSON blob; json.loads used to
        # crash on the extra data and every parse failed with "未找到视频数据".
        note = {'noteId': 'abc', 'title': '尾随脚本', 'video': {'media': {'stream': {
            'h264': [{'masterUrl': 'https://cdn.test/720.mp4', 'height': 720}]}}}}
        state = {'note': {'noteDetailMap': {'abc': {'note': note}}}}
        raw = json.dumps(state)
        html = ('<script>window.__INITIAL_STATE__=' + raw + ';window.__SENSOR__=1;'
                '</script><body>more</body>')
        result = XiaohongshuAdapter().parse_html(html, 'https://www.xiaohongshu.com/explore/abc')
        self.assertEqual(result['title'], '尾随脚本')
        self.assertEqual(result['assets'][0]['url'], 'https://cdn.test/720.mp4')

    def test_xhs_image_note_becomes_album_assets(self):
        host = 'http://sns-webpic-qc.xhscdn.com/202609071817/ff'
        secure_host = 'https://sns-webpic-qc.xhscdn.com/202609071817/ff'
        note = {
            'noteId': 'abc', 'title': '图文笔记', 'type': 'normal',
            'user': {'nickname': '作者'},
            'imageList': [
                {'urlDefault': f'{host}/a098kc5b8!nd_prv_wlt',
                 'urlPre': f'{host}/a098kc5b8!nd_prv_wlt',
                 'width': 1920, 'height': 2560,
                 'infoList': [{'imageScene': 'WB_DFT',
                               'url': f'{host}/a098kc5b8!nd_dft'}]},
                {'urlDefault': f'{host}/b098kc5b8!nd_prv_wlt',
                 'width': 1920, 'height': 2560, 'infoList': []},
            ],
        }
        signed = (
            f'<meta property="og:image" content="{host}/a098kc5b8!nd_dft_wlteh_jpg_3">'
            f'<link rel="preload" as="image" href="{host}/b098kc5b8!nd_dft_wlteh_jpg_3">'
        )
        adapter = XiaohongshuAdapter()
        result = adapter.parse_note(note, 'https://www.xiaohongshu.com/explore/abc', page_html=signed)
        self.assertEqual(result['content_type'], 'note')
        self.assertEqual(result['asset_count'], 2)
        first = result['assets'][0]
        # The freshly signed !nd_dft URL outranks the preview-grade urlDefault.
        self.assertEqual(first['url'], f'{secure_host}/a098kc5b8!nd_dft_wlteh_jpg_3')
        self.assertIn(f'{secure_host}/a098kc5b8!nd_prv_wlt', first['fallback_urls'])
        self.assertEqual(result['assets'][1]['url'], f'{secure_host}/b098kc5b8!nd_dft_wlteh_jpg_3')
        self.assertTrue(all(url.startswith('https://') for a in result['assets']
                            for url in [a['url']] + a['fallback_urls']))

    def test_xhs_image_download_uses_fallback_and_skips_bad_payload(self):
        from unittest.mock import MagicMock

        def fake_response(data):
            response = MagicMock()
            response.status_code = 200
            response.content = data
            response.headers = {'Content-Type': 'image/jpeg'}
            response.raise_for_status.return_value = None
            return response

        jpeg = b'\xff\xd8\xff' + b'x' * 2048
        parsed = {
            'platform': 'xiaohongshu', 'content_type': 'note',
            'title': '图文', 'work_id': 'abc', 'source_url': 'https://a/',
            'assets': [
                {'type': 'image', 'index': 1, 'url': 'https://a/1.jpg',
                 'fallback_urls': ['https://a/1-b.jpg'], 'filename': '01.jpg'},
            ],
        }
        adapter = XiaohongshuAdapter()
        with test_directory() as root, patch.object(
            adapter.session, 'get',
            side_effect=[fake_response(b'<html>blocked</html>'), fake_response(jpeg)],
        ):
            task = MagicMock()
            result = adapter.download(parsed, root, {}, task)
            saved = sorted(p for p in result.glob('01*') if p.suffix != '.json')
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].read_bytes()[:3], b'\xff\xd8\xff')
            task.add_file.assert_called()

    def test_xhs_share_links_of_both_short_domains_are_recognised(self):
        registry = build_default_registry()
        self.assertEqual(registry.detect('https://xhslink.cn/o/92gs1bIqIq7').platform_id, 'xiaohongshu')
        self.assertEqual(registry.detect('https://xhslink.com/a/abc').platform_id, 'xiaohongshu')
        self.assertEqual(registry.detect('http://m.xiaohongshu.com/explore/abc?xsec_token=x').platform_id, 'xiaohongshu')
        self.assertEqual(registry.detect('https://xhslink.cn.evil.test/o/abc'), None)
        self.assertEqual(XiaohongshuAdapter().extract_url('先复制再进入【小红书】 https://xhslink.cn/o/92gs1bIqIq7 笔记内容马上出现'),
                         'https://xhslink.cn/o/92gs1bIqIq7')

    def test_xhs_short_link_keeps_note_id_from_redirect(self):
        # The short link id is not the note id; the redirect target decides it.
        note = {'noteId': '6b127270000000000e002ca1', 'title': '重定向', 'video': {'media': {'stream': {
            'h264': [{'masterUrl': 'https://cdn.test/720.mp4', 'height': 720}]}}}}
        state = {'note': {'noteDetailMap': {'6b127270000000000e002ca1': {'note': note}}}}
        result = XiaohongshuAdapter().parse_html(
            '<script>window.__INITIAL_STATE__=' + json.dumps(state) + '</script>',
            'https://xhslink.cn/o/92gs1bIqIq7',
            'https://www.xiaohongshu.com/discovery/item/6b127270000000000e002ca1?xsec_token=x')
        self.assertEqual(result['work_id'], '6b127270000000000e002ca1')
        self.assertEqual(result['assets'][0]['url'], 'https://cdn.test/720.mp4')

    def test_xhs_single_note_entry_rescues_unknown_short_id(self):
        note = {'noteId': 'abc', 'title': '短链', 'video': {'media': {'stream': {
            'h264': [{'masterUrl': 'https://cdn.test/720.mp4', 'height': 720}]}}}}
        state = {'note': {'noteDetailMap': {'abc': {'note': note}}}}
        result = XiaohongshuAdapter().parse_html(
            '<script>window.__INITIAL_STATE__=' + json.dumps(state) + '</script>',
            'https://xhslink.cn/o/unknown')
        self.assertEqual(result['title'], '短链')

    def test_xhs_meta_video_rescues_page_without_state(self):
        html = ('<html><head><title>兜底标题</title>'
                '<meta property="og:video" content="https://cdn.test/fallback.mp4">'
                '</head><body>验证中</body></html>')
        result = XiaohongshuAdapter().parse_html(html, 'https://xhslink.cn/o/abc')
        self.assertEqual(result['assets'][0]['url'], 'https://cdn.test/fallback.mp4')
        self.assertEqual(result['title'], '兜底标题')

    def test_xhs_media_v2_rendition_is_downloadable(self):
        media_v2 = {'video': {'stream': {'h264': [{
            'master_url': 'https://cdn.test/1080.mp4', 'backup_urls': ['https://cdn.test/1080-b.mp4'],
            'height': 1080, 'avg_bitrate': 2000000}]},
            'opaque1': {'default_screencast_stream': 'https://cdn.test/screencast.mp4'}}}
        note = {'noteId': 'abc', 'title': 'v2', 'video': {
            'media': {'stream': {}},
            'mediaV2': json.dumps(media_v2)}}
        result = XiaohongshuAdapter().parse_note(note, 'https://www.xiaohongshu.com/explore/abc')
        self.assertEqual(result['assets'][0]['url'], 'https://cdn.test/screencast.mp4')
        self.assertIn('https://cdn.test/1080.mp4', result['assets'][0]['backup_urls'])
        self.assertEqual(result['quality'], '1080p')

    def test_xhs_media_v2_top_level_stream_is_downloadable(self):
        # The page now ships the renditions at mediaV2.stream and leaves
        # video.media.stream empty, which used to end in "没有提供可下载视频".
        media_v2 = {'stream': {'h264': [{
            'master_url': 'https://cdn.test/720.mp4', 'backup_urls': ['https://cdn.test/720-b.mp4'],
            'height': 720, 'avg_bitrate': 694180, 'quality_type': 'HD'}], 'h265': [], 'av1': []},
            'video': {'stream': None}}
        note = {'noteId': 'abc', 'title': '顶层 v2', 'video': {
            'media': {'stream': {}}, 'mediaV2': json.dumps(media_v2),
            'image': {'firstFrame': 'https://cdn.test/first.jpg'}}}
        result = XiaohongshuAdapter().parse_note(note, 'https://www.xiaohongshu.com/explore/abc')
        self.assertEqual(result['assets'][0]['url'], 'https://cdn.test/720.mp4')
        self.assertEqual(result['assets'][0]['backup_urls'], ['https://cdn.test/720-b.mp4'])
        self.assertEqual(result['quality'], '720p')
        self.assertEqual(result['cover'], 'https://cdn.test/first.jpg')

    def test_xhs_parse_retries_alternate_url_when_first_is_blocked(self):
        note = {'noteId': '6b1976dc00000000130063de', 'title': '重试', 'video': {
            'media': {'stream': {'h264': [{'masterUrl': 'https://cdn.test/720.mp4', 'height': 720}]}}}}
        state = {'note': {'noteDetailMap': {'6b1976dc00000000130063de': {'note': note}}}}
        html = '<script>window.__INITIAL_STATE__=' + json.dumps(state) + '</script>'
        blocked = ('<html><body>验证中，请稍后再试</body></html>',
                   'https://www.xiaohongshu.com/discovery/item/6b1976dc00000000130063de'
                   '?xsec_token=abc&xsec_source=pc_share')
        adapter = XiaohongshuAdapter()
        seen = []

        def fake_fetch(url, hops=0):
            seen.append(url)
            if len(seen) == 1:
                return blocked
            return html, url

        with patch.object(adapter, '_fetch_page', side_effect=fake_fetch):
            result = adapter.parse('https://xhslink.com/o/9UFINGCVIiH', {})
        self.assertEqual(result['assets'][0]['url'], 'https://cdn.test/720.mp4')
        self.assertEqual(len(seen), 2)
        # The retry keeps the note id and the security token from the redirect.
        self.assertIn('6b1976dc00000000130063de', seen[1])
        self.assertIn('xsec_token=abc', seen[1])
        self.assertNotIn('discovery/item', seen[1])

    def test_channels_cover_only_is_not_downloadable(self):
        with self.assertRaisesRegex(ValueError, '封面'):
            ChannelsAdapter().parse_profile({'errCode': 0, 'data': {'feedInfo': {'coverUrl': 'https://a/cover'}}}, 'https://weixin.qq.com/sph/abc')

    def test_channels_server_unplayable_notice_mentions_alternatives(self):
        payload = {'errCode': 0, 'data': {'errMsg': {'type': 2, 'title': '此内容暂时无法播放'},
                                          'feedInfo': {'coverUrl': 'https://a/cover'}}}
        with self.assertRaisesRegex(ValueError, '元宝登录解析'):
            ChannelsAdapter().parse_profile(payload, 'https://weixin.qq.com/sph/abc')

    def test_channels_share_uses_preview_referer(self):
        with patch('platform_adapters.channels.requests.post') as post:
            post.return_value.__enter__.return_value.json.return_value = {'errCode': 0, 'data': {}}
            with self.assertRaises(ValueError):
                ChannelsAdapter().parse('https://weixin.qq.com/sph/abc', {'source_mode': 'http'})
            self.assertEqual(post.call_args.kwargs['headers']['Referer'],
                             'https://channels.weixin.qq.com/finder-preview/pages/sph?id=abc')

    def test_channels_keeps_64bit_decode_key(self):
        result = ChannelsAdapter().parse_profile({'errCode': 0, 'data': {'feedInfo': {
            'h264VideoInfo': {'videoUrl': 'https://a/video.mp4'}, 'decodeKey': '18446744073709551615'}}}, 'https://weixin.qq.com/sph/abc')
        self.assertEqual(result['assets'][0]['decode_key'], '18446744073709551615')

    def test_decrypt_only_first_128k(self):
        data = b'\x00\x00\x00\x20ftypisom' + b'A' * 140000
        encrypted = decrypt_prefix(data, 123456789)
        self.assertNotEqual(encrypted[:128], data[:128])
        self.assertEqual(encrypted[131072:], data[131072:])
        self.assertEqual(decrypt_prefix(encrypted, 123456789), data)

    def _response(self, data, total=None):
        r = MagicMock()
        r.__enter__.return_value = r
        r.headers = {'Content-Length': str(total if total is not None else len(data)), 'Content-Type': 'video/mp4'}
        r.iter_content.return_value = iter([data])
        return r

    def test_invalid_video_cleans_partial_and_falls_back(self):
        with test_directory() as root, patch('core.video_download.requests.Session') as session:
            session.return_value.__enter__.return_value.get.side_effect = [
                self._response(b'<html>error</html>'), self._response(b'\x00\x00\x00\x20ftypisom' + b'A' * 100)]
            task = MagicMock()
            result = download_video({'title': 'sample', 'source_url': 'https://a/', 'assets': [
                {'url': 'https://a/1', 'backup_urls': ['https://a/2']}]}, root, 'videos', task)
            self.assertEqual(len(list(result.glob('*.mp4'))), 1)
            self.assertEqual(list(result.glob('*.part')), [])
            task.add_file.assert_called_once()

    def test_truncated_download_is_not_saved(self):
        with test_directory() as root, patch('core.video_download.requests.Session') as session:
            session.return_value.__enter__.return_value.get.return_value = self._response(b'\x00\x00\x00\x20ftyp', 100)
            with self.assertRaisesRegex(ValueError, '不完整'):
                download_video({'source_url': 'https://a/', 'assets': [{'url': 'https://a/1'}]}, root, 'videos', MagicMock())
            self.assertEqual(list(Path(root).rglob('*.part')), [])
            self.assertEqual(list(Path(root).rglob('*.mp4')), [])


if __name__ == '__main__':
    unittest.main()
