"""Read-only live search probe; no credentials or response bodies are logged."""
import json
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.video_browser import video_browser

dest = Path(__file__).resolve().parent / 'mvp'
dest.mkdir(exist_ok=True)
seen = []

with video_browser() as (context, page):
    def on_response(response):
        if '/search/' not in response.url or 'douyin.com' not in response.url:
            return
        record = {'path': urlsplit(response.url).path, 'status': response.status}
        try:
            payload = response.json()
            record['keys'] = list(payload)[:15] if isinstance(payload, dict) else []
            if isinstance(payload, dict) and isinstance(payload.get('data'), list):
                record['count'] = len(payload['data'])
                record['item_keys'] = list(payload['data'][0])[:15] if payload['data'] else []
        except Exception:
            pass
        seen.append(record)
    page.on('response', on_response)
    response = page.goto('https://www.douyin.com/search/' + quote('露营') + '?type=video', wait_until='domcontentloaded', timeout=45000)
    print(json.dumps({'navigation_status': response.status if response else None, 'url': page.url}), flush=True)
    try:
        page.wait_for_function("() => document.querySelector('a[href*=\"/video/\"]') || /扫码登录|安全验证|验证码|搜索结果/.test(document.body?.innerText || '')", timeout=30000)
    except Exception:
        pass
    result = page.evaluate('''() => ({title:document.title, url:location.href,
      text:(document.body?.innerText || '').slice(0,12000), html:document.documentElement?.outerHTML.slice(0,2500),
      anchors:[...document.querySelectorAll('a[href]')].filter(a=>/\\/(video|note)\\//.test(a.href)).slice(0,20).map(a=>({url:a.href,text:a.innerText.slice(0,150)})),
      scripts:[...document.scripts].filter(s=>s.id).map(s=>({id:s.id,size:s.textContent.length}))})''')
    result['responses'] = seen
    page.screenshot(path=str(dest / 'search-probe.png'), full_page=False)
    (dest / 'search-probe.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False), flush=True)
