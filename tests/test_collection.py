import json
import tempfile
import threading
import time
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from core.collection import CollectionService
from core.deepseek_search import douyin_identity


IDS = ['7691997214097573587', '7700911737710094186']


class CollectionTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manager = Mock()
        self.manager.create.return_value = 'task1'
        self.search = Mock(return_value=[{'url': f'https://www.douyin.com/video/{i}', 'title': '露营',
                                         '_browser_cookies': [{'value': 'private-cookie'}]} for i in IDS])
        self.resolver = Mock(side_effect=lambda url, **kwargs: {'success': True, 'work_id': douyin_identity(url),
                              'assets': [{'url': 'https://cdn.example/video?private-signature'}],
                              '_browser_cookies': [{'value': 'private-cookie'}]})
        self.service = self.make_service()

    def make_service(self):
        return CollectionService(Mock(), self.manager, lambda value: self.root,
                                 self.root/'jobs.sqlite3', search_fn=self.search,
                                 resolve_fn=self.resolver, poll_interval=.001)

    def settled(self, job_id):
        deadline = time.monotonic()+3
        while self.service._active(job_id) and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertFalse(self.service._active(job_id), 'worker did not finish')
        return self.service.get(job_id)

    def job(self):
        job = self.service.create(self.service.plan('找2条抖音露营视频', provider='browser'))
        return self.settled(job['id'])

    def test_plan_requires_review_of_unsupported_filters(self):
        plan = self.service.plan('找3条抖音露营视频')
        self.assertEqual((plan['query'], plan['limit'], plan['provider']), ('露营', 3, 'ego'))
        self.assertTrue(self.service.plan('找最近一周热门露营视频')['warnings'])
        with self.assertRaises(ValueError):
            self.service.plan('找21条露营视频')
        with self.assertRaises(ValueError):
            self.service.plan('https://www.douyin.com.evil.test/video/'+IDS[0])

    def test_dedup_preserves_query_and_does_not_persist_cookies(self):
        self.search.return_value.append(dict(self.search.return_value[0]))
        job = self.job()
        self.assertEqual(len(job['candidates']), 2)
        self.assertNotIn('private-cookie', json.dumps(job))
        self.assertNotIn(b'private-cookie', self.service.data_path.read_bytes())
        url = f'https://www.douyin.com/video/{IDS[0]}?from=search'
        self.assertEqual(self.service.plan(url)['links'], [url])

    def test_wrong_work_never_reaches_downloader(self):
        job = self.job()
        self.resolver.side_effect = None
        self.resolver.return_value = {'success': True, 'work_id': IDS[1], 'assets': [{'url': 'https://cdn.example'}]}
        self.service.download(job['id'], [IDS[0]])
        result = self.settled(job['id'])
        self.assertEqual(result['status'], 'failed')
        self.assertIn('不一致', result['candidates'][0]['error'])
        self.manager.create.assert_not_called()

    def test_missing_file_is_not_success(self):
        job = self.job()
        self.manager.get.return_value = {'status': 'done', 'files': [str(self.root/'absent.mp4')]}
        self.service.download(job['id'], [IDS[0]])
        self.assertEqual(self.settled(job['id'])['status'], 'failed')

    def test_completed_file_is_not_downloaded_twice_after_reload(self):
        job = self.job()
        video = self.root/'saved.mp4'
        video.write_bytes(b'nonempty-test-fixture')
        self.manager.create.return_value = 'task1'
        self.manager.get.return_value = {'status': 'done', 'files': [str(video)]}
        self.service.download(job['id'], [IDS[0]])
        self.assertEqual(self.settled(job['id'])['status'], 'completed')
        self.service = self.make_service()
        self.service.download(job['id'], [IDS[0]])
        self.assertEqual(self.manager.create.call_count, 1)
        self.assertNotIn('private-signature', json.dumps(self.service.list_jobs()))

    def test_restart_requires_explicit_resume(self):
        job = self.job()
        self.service._update(job['id'], status='downloading', action='download', selected_ids=[IDS[0]])
        self.service._candidate_update(job['id'], IDS[0], status='downloading')
        restarted = self.make_service()
        self.assertEqual(restarted.get(job['id'])['status'], 'interrupted')
        self.assertEqual(restarted.get(job['id'])['candidates'][0]['status'], 'interrupted')
        self.assertFalse(restarted._threads)

    def test_duplicate_submission_is_idempotent_and_cancel_stops_next_item(self):
        job = self.job()
        began, release = threading.Event(), threading.Event()
        video = self.root/'saved.mp4'
        video.write_bytes(b'nonempty-test-fixture')
        def receipt(_):
            began.set()
            release.wait(3)
            return {'status': 'done', 'files': [str(video)]}
        self.manager.create.return_value = 'task1'
        self.manager.get.side_effect = receipt
        self.service.download(job['id'], IDS)
        self.assertTrue(began.wait(2))
        try:
            self.service.download(job['id'], IDS)
            self.service.cancel(job['id'])
        finally:
            release.set()
        result = self.settled(job['id'])
        self.assertEqual(result['status'], 'cancelled')
        self.assertEqual(result['candidates'][0]['status'], 'done')
        self.assertEqual(result['candidates'][1]['status'], 'discovered')
        self.assertEqual(self.manager.create.call_count, 1)

    def test_unknown_candidate_is_rejected(self):
        job = self.job()
        with self.assertRaises(ValueError):
            self.service.download(job['id'], ['made-up'])
        self.manager.create.assert_not_called()
