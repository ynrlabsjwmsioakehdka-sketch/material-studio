import json
import time
from pathlib import Path
import requests

root = Path(__file__).resolve().parents[1]
s = requests.Session()
s.trust_env = False
base = 'http://127.0.0.1:7868'
for _ in range(60):
    status = s.get(base + '/api/channels/capture', timeout=5).json()
    matches = [x for x in status['items'] if '藏在山林' in x['title'] and '民宿' in x['title']]
    if matches:
        item = matches[-1]
        parsed = s.post(base + '/api/parse', json={'platform':'channels', 'share_text':'capture://' + item['id']}, timeout=15).json()
        assert parsed.get('success'), parsed.get('error')
        task = s.post(base + '/api/download', json={'parse_id':parsed['parse_id'], 'output_dir':str(root/'downloads'/'channels-live-acceptance')}, timeout=15).json()
        assert task.get('success'), task.get('error')
        report = {'source_url':'https://weixin.qq.com/sph/AIkw4Pt4J8', 'title':item['title'], 'capture_id':item['id'], 'task_id':task['task_id']}
        (root/'diagnostics'/'channels-live-task.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print('TARGET_MATCHED_DOWNLOAD_STARTED', task['task_id'], flush=True)
        break
    time.sleep(1)
else:
    print('TARGET_NOT_YET_CAPTURED', 'script_hits', status['script_hits'], 'items', len(status['items']), flush=True)
