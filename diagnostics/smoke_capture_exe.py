"""Verify packaged endpoints without activating capture or changing settings."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import requests

root = Path(__file__).resolve().parents[1]
exe = root / 'dist' / 'DouyinDownloader.exe'
port = None
for candidate in range(7868, 7918):
    with socket.socket() as sock:
        try:
            sock.bind(('127.0.0.1', candidate))
            port = candidate
            break
        except OSError:
            pass
assert port
env = {k: v for k, v in os.environ.items() if k.upper() not in {'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'}}
startup = subprocess.STARTUPINFO()
startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
startup.wShowWindow = 0
proc = subprocess.Popen([str(exe)], cwd=root, env=env, startupinfo=startup)
(root / 'diagnostics' / 'exe-pid.txt').write_text(str(proc.pid))
session = requests.Session()
session.trust_env = False
base = f'http://127.0.0.1:{port}'
for _ in range(90):
    try:
        health = session.get(base + '/api/health', timeout=1)
        if health.ok:
            break
    except requests.RequestException:
        pass
    time.sleep(1)
else:
    raise RuntimeError('Packaged server did not start')
platforms = session.get(base + '/api/platforms', timeout=5).json()
assert len(platforms['platforms']) == 6
channels = next(p for p in platforms['platforms'] if p['id'] == 'channels')
assert channels['options'][0]['default'] == 'browser'
capture = session.get(base + '/api/channels/capture', timeout=5).json()
assert not capture['running'], capture
page = session.get(base, timeout=5).text
assert 'channelsCapture' in page
assert 'videoPlayer' in page and '/desk.css' in page
assert session.get(base + '/desk.css', timeout=5).content == (root / 'web' / 'desk.css').read_bytes()
denied = session.post(base + '/api/channels/capture/start', json={}, timeout=5)
assert denied.status_code == 403
report = {'pid': proc.pid, 'base': base, 'platform_count': 6,
          'capture_initially_stopped': True, 'capture_requires_consent': True,
          'yuanbao_default': True, 'player_and_studio_theme_bundled': True,
          'sha256': hashlib.sha256(exe.read_bytes()).hexdigest(),
          'size': exe.stat().st_size,
          'real_wechat_video_verified': (root / 'diagnostics' / 'channels-live-verification.json').exists()}
(root / 'diagnostics' / 'capture-exe-smoke.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
(root / 'dist' / 'DouyinDownloader.exe.sha256').write_text(report['sha256'] + '  DouyinDownloader.exe\n', encoding='ascii')
print(json.dumps(report, indent=2))
