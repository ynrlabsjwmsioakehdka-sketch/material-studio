"""Real API-to-browser-to-file smoke test; no fixtures and no secret logging."""
import json
import sys
import time
from pathlib import Path
import requests

BASE = 'http://127.0.0.1:7870'
DEST = Path(__file__).resolve().parent / 'mvp'
DEST.mkdir(exist_ok=True)

def post(route, payload):
    response = requests.post(BASE+route, json=payload, timeout=15)
    response.raise_for_status()
    data = response.json()
    if not data.get('success'):
        raise RuntimeError(data.get('error'))
    return data

def wait_job(job_id, timeout):
    deadline = time.monotonic()+timeout
    last = None
    while time.monotonic() < deadline:
        response = requests.get(BASE+'/api/collect/jobs/'+job_id, timeout=15)
        response.raise_for_status()
        job = response.json()['job']
        state = (job['status'],job['message'])
        if state != last:
            print(json.dumps({'status':state[0],'message':state[1]},ensure_ascii=False),flush=True)
            last = state
        if job['status'] in {'ready','completed','partial','failed','cancelled','interrupted'}:
            return job
        time.sleep(1)
    raise TimeoutError('Live task is still running; inspect the app task history.')

if __name__ == '__main__':
    plan = post('/api/collect/plan',{'text':'找3条抖音露营视频','provider':'ego'})['plan']
    job = post('/api/collect/jobs',{'plan':plan,'output_dir':str(DEST.parents[1]/'downloads'/'collection-mvp')})['job']
    (DEST/'live-job.json').write_text(json.dumps({'job':job},ensure_ascii=False,indent=2),encoding='utf-8')
    job = wait_job(job['id'],120)
    if job['status'] != 'ready' or not job['candidates']:
        raise RuntimeError(job.get('error') or job['message'])
    # One bounded download proves the real transfer without fetching every result.
    chosen = job['candidates'][-1]
    print(json.dumps({'candidate_count':len(job['candidates']),'selected_id':chosen['id'],'source_url':chosen['url']},ensure_ascii=False),flush=True)
    post('/api/collect/jobs/'+job['id']+'/download',{'candidate_ids':[chosen['id']]})
    job = wait_job(job['id'],300)
    (DEST/'live-evidence.json').write_text(json.dumps(job,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'job_id':job['id'],'status':job['status'],'files':[file for row in job['candidates'] for file in row['files']]},ensure_ascii=False),flush=True)
    if job['status'] != 'completed':
        sys.exit(1)
