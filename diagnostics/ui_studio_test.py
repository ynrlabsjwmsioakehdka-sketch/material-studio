from pathlib import Path
from playwright.sync_api import sync_playwright
from core.browser import find_edge_executable

root = Path(__file__).resolve().parents[1]
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=find_edge_executable(), headless=True)
    page = browser.new_page(viewport={'width':1440,'height':1100}, device_scale_factor=1)
    errors=[]
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto('http://127.0.0.1:18868', wait_until='networkidle')
    page.locator('[data-platform-id="channels"]').click()
    assert page.locator('#option-source_mode').input_value()=='browser'
    assert not page.locator('#channelsCapture').evaluate('(el)=>el.open')
    page.screenshot(path=str(root/'diagnostics/studio-desktop.png'),full_page=True)
    video=next((root/'downloads/channels-live-acceptance').rglob('*.mp4'))
    page.locator('#localVideoInput').set_input_files(str(video))
    page.wait_for_function('document.getElementById("videoPlayer").readyState >= 2')
    page.evaluate('document.getElementById("videoPlayer").currentTime=30')
    page.wait_for_function('document.getElementById("videoPlayer").currentTime >= 30')
    page.locator('#videoPlayer').evaluate('(v)=>v.pause()')
    page.screenshot(path=str(root/'diagnostics/studio-player.png'), full_page=True)
    for platform in ['douyin','bilibili','doubao','wechat','xiaohongshu','channels']:
        page.locator(f'[data-platform-id="{platform}"]').click()
        assert page.locator('body').get_attribute('data-platform')==platform
    page.set_viewport_size({'width':390,'height':844})
    page.evaluate('window.scrollTo(0,0)')
    page.wait_for_timeout(350)
    page.screenshot(path=str(root/'diagnostics/studio-mobile.png'),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'mobile overflow'
    assert page.locator('#platformNav').bounding_box()['width'] > 340
    page.locator('#channelsCapture summary').click()
    assert page.locator('#captureStart').is_visible()
    assert not errors, errors
    print('STUDIO_UI_AND_LOCAL_VIDEO_SEEK_PASSED')
    browser.close()
