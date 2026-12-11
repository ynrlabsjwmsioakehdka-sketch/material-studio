from unittest import TestCase
from unittest.mock import Mock, patch

import main


class CollectionApiTests(TestCase):
    def setUp(self):
        self.client = main.app.test_client()
        self.service = Mock()
        self.service.get.return_value = None
        self.patcher = patch.object(main, 'get_collection_service', return_value=self.service)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_cross_origin_cannot_start_browser_or_download(self):
        response = self.client.post('/api/collect/jobs', json={'plan': {}}, headers={'Origin': 'https://example.com'})
        self.assertEqual(response.status_code, 403)
        self.service.create.assert_not_called()

    def test_json_required_and_scalar_rejected(self):
        self.assertEqual(self.client.post('/api/collect/plan', data='text=hello').status_code, 415)
        self.assertEqual(self.client.post('/api/collect/plan', json=['hello']).status_code, 400)
        self.service.plan.assert_not_called()

    def test_plan_is_read_only_and_create_requires_plan(self):
        self.service.plan.return_value = {'query': '露营', 'limit': 3}
        response = self.client.post('/api/collect/plan', json={'text': '找3条抖音露营视频'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['plan']['query'], '露营')
        self.service.create.assert_not_called()
        self.assertEqual(self.client.post('/api/collect/jobs', json={}).status_code, 400)

    def test_missing_job_and_invalid_selection(self):
        self.assertEqual(self.client.get('/api/collect/jobs/missing').status_code, 404)
        response = self.client.post('/api/collect/jobs/abc/download', json={'candidate_ids': 'abc'})
        self.assertEqual(response.status_code, 400)
        self.service.download.assert_not_called()

    def test_history_and_actions(self):
        self.service.list_jobs.return_value = [{'id': 'abc', 'status': 'interrupted'}]
        self.service.resume.return_value = {'id': 'abc', 'status': 'queued'}
        self.assertEqual(self.client.get('/api/collect/jobs').json['jobs'][0]['id'], 'abc')
        response = self.client.post('/api/collect/jobs/abc/resume', json={})
        self.assertEqual(response.json['job']['status'], 'queued')
        self.service.resume.assert_called_once_with('abc')

    def test_capabilities_never_leak_api_key(self):
        with patch.dict('os.environ', {'DEEPSEEK_API_KEY': 'test-only-secret'}):
            response = self.client.get('/api/collect/capabilities')
        self.assertNotIn('test-only-secret', response.get_data(as_text=True))
        providers = {item['id']: item for item in response.json['providers']}
        self.assertTrue(providers['deepseek']['available'])
