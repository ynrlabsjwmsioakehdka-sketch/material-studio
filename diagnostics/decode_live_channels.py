import hashlib
import json
from pathlib import Path
import subprocess
import time
import cv2
import imageio_ffmpeg
import requests

root = Path(__file__).resolve().parents[1]
report = json.loads((root/'diagnostics/channels-live-task.json').read_text(encoding='utf-8'))
s=requests.Session();s.trust_env=False
for _ in range(90):
    task=s.get('http://127.0.0.1:7868/api/tasks/'+report['task_id'],timeout=5).json()
    if task['status'] != 'running' and task['status'] != 'pending':
        break
    time.sleep(1)
assert task['status']=='done', task
video = next((root/'downloads/channels-live-acceptance').rglob('*.mp4'))
capture=cv2.VideoCapture(str(video))
report.update(width=int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),height=int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),fps=capture.get(cv2.CAP_PROP_FPS),frames=int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
ok, frame=capture.read();assert ok
cv2.imencode('.jpg',frame)[1].tofile(str(root/'diagnostics/channels-live-first-frame.jpg'))
capture.release()
report['duration_seconds']=report['frames']/report['fps']
print('FIRST_FRAME_OK',report['width'],report['height'],report['duration_seconds'],flush=True)
result=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-xerror','-i',str(video),'-f','null','-'],capture_output=True,timeout=600,creationflags=subprocess.CREATE_NO_WINDOW)
assert result.returncode==0,result.stderr.decode(errors='replace')[-2000:]
report.update(file=str(video),bytes=video.stat().st_size,sha256=hashlib.sha256(video.read_bytes()).hexdigest(),full_decode_passed=True)
(root/'diagnostics/channels-live-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print('FULL_DECODE_PASSED',report['bytes'],flush=True)
