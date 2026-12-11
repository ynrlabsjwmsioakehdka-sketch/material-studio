import json
from pathlib import Path
from playwright.sync_api import sync_playwright
from core.browser import find_edge_executable

root=Path(__file__).resolve().parents[1]
parsed=json.loads((root/'diagnostics/yuanbao-default-verification.json').read_text(encoding='utf-8'))
task_id=json.loads((root/'diagnostics/yuanbao-task.json').read_text())['task_id']
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=find_edge_executable(),headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1100})
    page.goto('http://127.0.0.1:18868',wait_until='networkidle')
    page.locator('[data-platform-id="channels"]').click()
    page.evaluate('(data)=>renderWork(data)',parsed)
    page.evaluate('async (id)=>renderTask(await api(`/api/tasks/${id}`))',task_id)
    page.locator('.play-file').click()
    page.wait_for_function('document.getElementById("videoPlayer").readyState>=2')
    page.locator('#videoPlayer').evaluate('(v)=>{v.currentTime=75;v.pause()}')
    page.wait_for_function('document.getElementById("videoPlayer").currentTime>=75')
    assert page.locator('#videoPlayer').evaluate('(v)=>v.videoWidth')==576
    page.screenshot(path=str(root/'diagnostics/studio-downloaded-player.png'),full_page=True)
    print('DOWNLOADED_VIDEO_BUTTON_AND_RANGE_SEEK_PASSED')
    browser.close()
