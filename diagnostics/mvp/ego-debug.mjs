
const task = await taskSpace(4);
const page = task.page('p1');
const mode = "search";
await page.cdp('Network.enable');
await page.goto("https://www.douyin.com/search/%E9%9C%B2%E8%90%A5?type=video");

try { await page.waitForFunction((currentMode) => {
  const text=document.body?.innerText||'';
  return /登录后即可搜索|登录后搜索|请先登录|完成安全验证|拖动滑块|暂无搜索结果|未找到相关/.test(text)
    || (currentMode === 'search' ? [...document.querySelectorAll('a[href]')].some(a=>/\/(video|note)\/\d{10,25}/.test(a.href)) : !!document.querySelector('video')?.currentSrc);
}, mode, {timeout:18000}); } catch {}

const captured = [];
const events = await page.events();
for (const event of events) {
  if (event.method !== 'Network.responseReceived') continue;
  const response = event.params.response;
  let u; try { u = new URL(response.url); } catch { continue; }
  if (!['www.douyin.com','douyin.com','www.iesdouyin.com'].includes(u.hostname)) continue;
  if (!/json/i.test(response.mimeType || '')) continue;
  if (mode === 'search' ? !u.pathname.includes('search') : !u.pathname.includes('/aweme/detail/')) continue;
  try {
    const raw = await page.cdp('Network.getResponseBody', {requestId:event.params.requestId});
    const value = raw.base64Encoded ? Buffer.from(raw.body,'base64').toString('utf8') : raw.body;
    if (value.length < 10000000) captured.push(JSON.parse(value));
  } catch {}
  if (captured.length >= 20) break;
}

const state = await page.evaluate(() => {
  const values = [];
  for (const name of ['_ROUTER_DATA', '__INITIAL_STATE__', '__NEXT_DATA__']) {
    const value = window[name];
    if (value && typeof value === 'object') {
      try { values.push(JSON.parse(JSON.stringify(value))); } catch (_) {}
    }
  }
  for (const node of document.querySelectorAll('script#RENDER_DATA,script#__NEXT_DATA__')) {
    try { values.push(JSON.parse(decodeURIComponent(node.textContent))); }
    catch (_) { try { values.push(JSON.parse(node.textContent)); } catch (_) {} }
  }
  return values;
});
const links = await page.evaluate(() => Array.from(document.querySelectorAll('a[href]')).flatMap(a => {
  const href = a.href;
  if (!/\/(video|note)\/\d{10,25}|[?&]modal_id=\d{10,25}/.test(href)) return [];
  const card = a.closest('li') || a.closest('[data-e2e*="search"]') || a;
  const image = card.querySelector('img');
  return [{url: href, title: a.getAttribute('title') || a.getAttribute('aria-label') ||
    image?.getAttribute('alt') || card.innerText?.trim() || '',
    cover: image?.currentSrc || image?.src || ''}];
}));
const pageState = await page.evaluate(() => {
  const text=document.body?.innerText||'';
  return {url:location.href,title:document.title,userAgent:navigator.userAgent,
    gate:/完成安全验证|拖动滑块|请完成验证|验证后继续/.test(text)?'verification':/登录后即可搜索|登录后搜索|请先登录/.test(text)?'login':null,
    empty:/暂无搜索结果|未找到相关|没有找到相关/.test(text)};
});
const cookieData = await page.cdp('Network.getCookies',{urls:['https://www.douyin.com','https://www.iesdouyin.com']});
console.log("__MATERIAL_RESULT__" + JSON.stringify({spaceId:task.spaceId, ...pageState, links, data:[...captured,...state], cookies:cookieData.cookies||[]}));
