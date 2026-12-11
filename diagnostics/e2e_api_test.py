"""E2E: drive the running app's parse+download API for bilibili & xiaohongshu."""
import json
import sys
import time

import requests

BASE = 'http://127.0.0.1:7868'

BILI_TEXT = (
    'https://www.bilibili.com/video/BV1VwbW6cEwY?spm_id_from=333.788.player.switch'
    '&vd_source=6f49a7dd77aefad9b04da58d14b7caae'
    '&trackid=web_related_0.router-related-2479604-pxdwc.1788774809745.465'
)
XHS_TEXT = (
    '【GPT Astra 杀死比赛了，给建筑学一条活路吧。 - Z的记世本 | 小红书 - 你的生活兴趣社区】 '
    '😆 aXkDcBgjLgKqJYE 😆 '
    'https://www.xiaohongshu.com/discovery/item/6a9c2a5f000000002b01f62a'
    '?source=webshare&xhsshare=pc_web'
    '&xsec_token=AB5aapK99wsdxxTxRoUvREUhyYVQ9kb4uqqPlyP_e2P70=&xsec_source=pc_share'
)


def wait_task(task_id: str, label: str) -> dict:
    for _ in range(240):
        task = requests.get(f'{BASE}/api/tasks/{task_id}', timeout=10).json()
        if task.get('status') in ('done', 'failed'):
            return task
        time.sleep(1)
    return {'status': 'timeout'}


def run(platform: str, text: str, options: dict, label: str) -> None:
    print(f'--- {label} ---')
    response = requests.post(f'{BASE}/api/parse', json={
        'platform': platform, 'share_text': text, 'options': options}, timeout=120)
    body = response.json()
    if not body.get('success'):
        print('PARSE FAILED:', body.get('error'))
        sys.exit(1)
    print('parsed:', body.get('platform'), body.get('content_type'),
          '|', (body.get('title') or '')[:36], '| assets:', body.get('asset_count'),
          '| quality:', body.get('quality'))
    if body.get('warnings'):
        print('warnings:', body['warnings'][:2])

    dl = requests.post(f'{BASE}/api/download', json={
        'parse_id': body['parse_id'],
        'output_dir': r'C:\Users\Administrator\Downloads\素材采集器',
        'options': options,
    }, timeout=30).json()
    if not dl.get('success'):
        print('DOWNLOAD CREATE FAILED:', dl.get('error'))
        sys.exit(1)
    task = wait_task(dl['task_id'], label)
    print('task status:', task.get('status'), '| files:', len(task.get('files') or []))
    for path in task.get('files') or []:
        print('  ', path.split('\\')[-1])
    if task.get('errors'):
        print('errors:', task.get('errors')[:3])
    if task.get('status') != 'done':
        sys.exit(1)
    return


if __name__ == '__main__':
    which = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if which in ('all', 'bili'):
        run('bilibili', BILI_TEXT,
            {'quality': 'best', 'cookie_browser': 'none'}, 'bilibili')
    if which in ('all', 'xhs'):
        run('xiaohongshu', XHS_TEXT, {'source_mode': 'http'}, 'xiaohongshu')
    print('E2E OK')
