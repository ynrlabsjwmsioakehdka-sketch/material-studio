"""手机端单页 UI（内联 HTML，避免额外打包静态资源）。"""

from __future__ import annotations

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
<title>万象素材台</title>
<style>
  :root {
    --bg: #f7f4ef; --card: #ffffff; --ink: #2b2620; --muted: #7b7266;
    --line: #e6dfd3; --accent: #b4593a; --accent-soft: #f6e7df;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body {
    margin: 0; background: var(--bg); color: var(--ink);
    font: 15px/1.55 -apple-system, "PingFang SC", "Noto Sans CJK SC", system-ui, sans-serif;
    padding: 16px 14px 96px;
  }
  header { display: flex; align-items: baseline; gap: 8px; margin: 6px 2px 14px; }
  header h1 { font-size: 19px; margin: 0; letter-spacing: .5px; }
  header .ver { font-size: 11px; color: var(--muted); border: 1px solid var(--line); border-radius: 999px; padding: 1px 7px; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 14px; margin-bottom: 12px; }
  textarea {
    width: 100%; min-height: 84px; resize: vertical; border: none; outline: none;
    font: inherit; color: var(--ink); background: transparent;
  }
  textarea::placeholder { color: #b3a898; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .row.space { justify-content: space-between; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; margin: 2px 0 10px; }
  .chip {
    font-size: 12px; padding: 5px 10px; border-radius: 999px; cursor: pointer;
    border: 1px solid var(--line); color: var(--muted); background: #fbf9f5; user-select: none;
  }
  .chip.on { border-color: var(--accent); color: var(--accent); background: var(--accent-soft); }
  button {
    font: inherit; border-radius: 12px; padding: 9px 14px; border: 1px solid var(--line);
    background: #fbf9f5; color: var(--ink);
  }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
  button:disabled { opacity: .45; }
  .status { font-size: 12px; color: var(--muted); margin: 2px 4px 0; min-height: 18px; }
  .badge { display: inline-block; font-size: 11px; padding: 2px 8px; border-radius: 6px; background: var(--accent-soft); color: var(--accent); }
  .title { font-size: 16px; font-weight: 600; margin: 8px 0 2px; word-break: break-word; }
  .sub { font-size: 12px; color: var(--muted); word-break: break-all; }
  .asset { display: flex; gap: 10px; padding: 9px 0; border-top: 1px dashed var(--line); align-items: center; }
  .asset:first-of-type { border-top: none; }
  .thumb { width: 52px; height: 52px; border-radius: 9px; background: #efe9df center/cover no-repeat; flex: 0 0 auto; display: grid; place-items: center; font-size: 11px; color: var(--muted); }
  .asset .meta { min-width: 0; }
  .asset .name { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .asset .kind { font-size: 11px; color: var(--muted); }
  .warn { font-size: 12px; color: #9a5b1e; background: #fdf3e3; border-radius: 8px; padding: 6px 9px; margin-top: 8px; }
  .err { color: #a3311c; }
  .files { font-size: 12px; color: var(--muted); max-height: 140px; overflow: auto; }
  .files div { padding: 2px 0; border-bottom: 1px dotted var(--line); word-break: break-all; }
  .hidden { display: none; }
  .spin::after { content: "…"; animation: dots 1.2s infinite; }
  @keyframes dots { 0%,100% { opacity: .2 } 50% { opacity: 1 } }
  footer a { color: var(--accent); text-decoration: none; font-size: 12px; }
</style>
</head>
<body>
<header>
  <h1>万象素材台</h1>
  <span class="ver">Android 1.0.0</span>
</header>

<div class="card">
  <textarea id="input" placeholder="粘贴分享口令或链接：抖音 / B站 / 豆包 / 公众号 / 小红书 / 视频号"></textarea>
  <div class="chips" id="chips">
    <span class="chip on" data-key="prefer_original">原图优先</span>
    <span class="chip on" data-key="remove_watermark">去水印兜底</span>
    <span class="chip on" data-key="save_article">保存公众号正文</span>
    <span class="chip" data-key="download_audio">下载音频</span>
  </div>
  <div class="row space">
    <div class="row">
      <button id="paste">粘贴</button>
      <button id="clear">清空</button>
    </div>
    <button id="parse" class="primary">解析</button>
  </div>
  <div class="status" id="status"></div>
</div>

<div class="card hidden" id="resultCard">
  <div class="row space">
    <span class="badge" id="badge">-</span>
    <span class="sub" id="engine"></span>
  </div>
  <div class="title" id="title"></div>
  <div class="sub" id="subtitle"></div>
  <div id="assets"></div>
  <div id="warnings"></div>
  <div class="row space" style="margin-top:12px">
    <span class="sub" id="pathHint"></span>
    <div class="row">
      <button id="export">导出到系统下载</button>
      <button id="download" class="primary">下载全部</button>
    </div>
  </div>
  <div class="status" id="dlStatus"></div>
</div>

<div class="card">
  <div class="row space">
    <strong style="font-size:14px">已下载素材</strong>
    <button id="refresh">刷新</button>
  </div>
  <div class="files" id="files">（空）</div>
</div>

<footer style="text-align:center;margin-top:8px">
  <a href="javascript:location.reload()">重新连接本地内核</a>
</footer>

<script>
const OPTIONS = { prefer_original: true, remove_watermark: true, save_article: true, download_audio: false };
const PLATFORM_LABEL = { douyin: "抖音", bilibili: "B站", doubao: "豆包", wechat: "公众号", xiaohongshu: "小红书", channels: "视频号", unknown: "直链" };
const KIND_LABEL = { video: "视频", image: "图片", audio: "音频", cover: "封面", subtitle: "字幕", danmaku: "弹幕", live_photo: "实况", document: "文档" };
let current = null;
let outputDir = "";

const $ = (id) => document.getElementById(id);
const bridge = () => (window.AndroidBridge || null);

function setStatus(text, cls) {
  const el = $("status");
  el.className = "status" + (cls ? " " + cls : "");
  el.innerHTML = text || "";
}

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    const key = chip.dataset.key;
    OPTIONS[key] = !OPTIONS[key];
    chip.classList.toggle("on", !!OPTIONS[key]);
  });
});

$("paste").onclick = () => {
  const b = bridge();
  const text = b ? b.clipboard() : "";
  if (text) { $("input").value = text; }
  else { setStatus("没有读到剪贴板，请手动粘贴"); }
};
$("clear").onclick = () => { $("input").value = ""; setStatus(""); };

async function api(path, payload) {
  const res = await fetch(path, {
    method: payload ? "POST" : "GET",
    headers: { "Content-Type": "application/json" },
    body: payload ? JSON.stringify(payload) : undefined,
  });
  return res.json();
}

async function poll(jobId, onTick) {
  const deadline = Date.now() + 180000;
  while (Date.now() < deadline) {
    const data = await api("/api/material/jobs/" + jobId);
    const job = data.job || {};
    if (onTick) onTick(job);
    if (job.status === "done" || job.status === "failed") return job;
    await new Promise((r) => setTimeout(r, 800));
  }
  return { status: "failed", error: "等待超时" };
}

$("parse").onclick = async () => {
  const text = $("input").value.trim();
  if (!text) { setStatus("先粘贴一个链接或分享口令"); return; }
  $("parse").disabled = true;
  $("resultCard").classList.add("hidden");
  setStatus('<span class="spin">正在解析</span>');
  try {
    const started = await api("/api/material/parse", { text, options: OPTIONS });
    if (!started.success) { setStatus(started.error || started.code || "解析失败", "err"); return; }
    const job = await poll(started.job_id, (j) => setStatus((j.current || "解析中") + "…"));
    const decision = job.result || {};
    if (job.status !== "done" || !decision.bundle) {
      setStatus((job.error || decision.code || "解析失败") + "（" + (decision.code || "") + "）", "err");
      return;
    }
    current = decision;
    render(decision);
    setStatus("解析完成 · " + (decision.elapsed_ms || 0) + "ms" + (decision.degraded ? " · 已降级" : ""));
  } catch (err) {
    setStatus("解析异常：" + err, "err");
  } finally {
    $("parse").disabled = false;
  }
};

function render(decision) {
  const bundle = decision.bundle || {};
  $("resultCard").classList.remove("hidden");
  $("badge").textContent = PLATFORM_LABEL[bundle.platform] || bundle.platform || "未知";
  $("engine").textContent = "引擎 " + (decision.chain || []).join(" → ");
  $("title").textContent = bundle.title || "（无标题）";
  $("subtitle").textContent = [bundle.author, bundle.content_kind, (bundle.assets || []).length + " 项"]
    .filter(Boolean).join(" · ");
  const assets = bundle.assets || [];
  $("assets").innerHTML = assets.map((a, i) => {
    const label = KIND_LABEL[a.kind] || a.kind || "素材";
    const isImg = a.kind === "image" || a.kind === "cover" || a.kind === "live_photo";
    const thumbStyle = isImg && a.url ? 'style="background-image:url(&quot;' + a.url + '&quot;)"' : "";
    return '<div class="asset"><div class="thumb" ' + thumbStyle + '>' + (isImg ? "" : label) + '</div>' +
      '<div class="meta"><div class="name">' + escapeHtml(a.filename || a.url || ("#" + (i + 1))) + '</div>' +
      '<div class="kind">' + label + (a.width && a.height ? (" · " + a.width + "×" + a.height) : "") +
      (a.watermark ? (" · " + a.watermark) : "") + '</div></div></div>';
  }).join("") || '<div class="sub">没有可下载的素材</div>';
  const warnings = bundle.warnings || [];
  $("warnings").innerHTML = warnings.length
    ? '<div class="warn">' + warnings.slice(0, 4).map(escapeHtml).join("<br>") + '</div>'
    : "";
  $("pathHint").textContent = "输出：" + (outputDir || "应用目录");
  $("dlStatus").textContent = "";
}

function escapeHtml(text) {
  return String(text == null ? "" : text).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

$("download").onclick = async () => {
  if (!current || !current.bundle) return;
  $("download").disabled = true;
  $("dlStatus").textContent = "正在下载…";
  try {
    const started = await api("/api/material/download", {
      bundle: current.bundle,
      output_dir: outputDir,
      options: OPTIONS,
    });
    if (!started.success) { $("dlStatus").textContent = started.error || "下载失败"; return; }
    const job = await poll(started.job_id, (j) => {
      $("dlStatus").textContent = (j.current || "下载中") + " " + (j.percent || 0) + "%";
    });
    if (job.status !== "done") { $("dlStatus").textContent = (job.error || "下载失败"); return; }
    const files = (job.result && job.result.files) || [];
    $("dlStatus").textContent = "已保存 " + files.length + " 个文件";
    await loadFiles();
  } catch (err) {
    $("dlStatus").textContent = "下载异常：" + err;
  } finally {
    $("download").disabled = false;
  }
};

$("export").onclick = () => {
  const b = bridge();
  if (!b) { $("dlStatus").textContent = "浏览器里没有导出能力（仅 App 内可用）"; return; }
  b.exportToDownloads();
  $("dlStatus").textContent = "正在导出到「下载/MaterialStudio」…";
};

$("refresh").onclick = () => loadFiles();

async function loadFiles() {
  try {
    const data = await api("/api/mobile/files");
    const files = data.files || [];
    $("files").innerHTML = files.length
      ? files.slice(-40).reverse().map((f) => "<div>" + escapeHtml(f.rel) + " · " + humanSize(f.bytes) + "</div>").join("")
      : "（空）";
    if (data.dir) { outputDir = data.dir; }
  } catch (_) { $("files").textContent = "读取失败"; }
}

function humanSize(n) {
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0; let v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return v.toFixed(v >= 10 || i === 0 ? 0 : 1) + " " + units[i];
}

window.__acceptShared = (text) => {
  $("input").value = text || "";
  setStatus("已接收分享内容，点「解析」开始");
};

(async function init() {
  try {
    const info = await api("/api/mobile/info");
    if (info && info.output_dir) outputDir = info.output_dir;
    setStatus("本地内核就绪 · " + (info.platforms || []).length + " 个平台");
  } catch (err) {
    setStatus("内核未就绪：" + err, "err");
  }
  await loadFiles();
})();
</script>
</body>
</html>
"""
