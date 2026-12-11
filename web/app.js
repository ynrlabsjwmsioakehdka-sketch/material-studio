const state = {
  currentPlatform: "douyin",
  platforms: new Map(),
  sessions: new Map(),
  autoDetect: true,
  clipboardTimer: null,
  lastClipboardText: "",
  outputDir: "",
  folderPickerPath: "",
};

const $ = (id) => document.getElementById(id);
const shareText = $("shareText");
const parseBtn = $("parseBtn");
const pasteBtn = $("pasteBtn");
const autoParseBtn = $("autoParseBtn");
const downloadBtn = $("downloadBtn");
const openFolderBtn = $("openFolderBtn");
const selectFolderBtn = $("selectFolderBtn");
const outputDir = $("outputDir");
const folderStatus = $("folderStatus");
const folderPickerDialog = $("folderPickerDialog");
const folderPickerClose = $("folderPickerClose");
const folderPickerCancel = $("folderPickerCancel");
const folderPickerUp = $("folderPickerUp");
const folderPickerPath = $("folderPickerPath");
const folderPickerList = $("folderPickerList");
const folderPickerStatus = $("folderPickerStatus");
const folderPickerChoose = $("folderPickerChoose");
const parseMessage = $("parseMessage");
const platformNav = $("platformNav");
const platformTitle = $("platformTitle");
const platformKicker = $("platformKicker");
const platformDescription = $("platformDescription");
const platformOptions = $("platformOptions");
const batchBadge = $("batchBadge");
const parseButtonText = $("parseButtonText");
const downloadButtonText = $("downloadButtonText");
const openFolderButtonText = $("openFolderButtonText");
const resultStatus = $("resultStatus");
const emptyState = $("emptyState");
const workInfo = $("workInfo");
const coverWrap = document.querySelector(".cover-wrap");
const coverImage = $("coverImage");
const typeBadge = $("typeBadge");
const countBadge = $("countBadge");
const workTitle = $("workTitle");
const workAuthor = $("workAuthor");
const workId = $("workId");
const qualityText = $("qualityText");
const previewGrid = $("previewGrid");
const previewHint = $("previewHint");
const progressBar = $("progressBar");
const progressPercent = $("progressPercent");
const progressCurrent = $("progressCurrent");
const progressCount = $("progressCount");
const fileList = $("fileList");
const errorList = $("errorList");
const taskEmpty = $("taskEmpty");

const typeLabels = {
  video: "视频",
  note: "图文",
  image: "图片",
  mixed: "混合素材",
  article: "文章",
};

function ensureSession(platformId) {
  if (!state.sessions.has(platformId)) {
    state.sessions.set(platformId, {
      input: "",
      parseId: null,
      parsed: null,
      parsing: false,
      taskId: null,
      task: null,
      lastOpenPath: "",
      message: "",
      messageError: false,
      optionValues: {},
      lastAutoParsedText: "",
    });
  }
  return state.sessions.get(platformId);
}

function currentSession() {
  return ensureSession(state.currentPlatform);
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
  } catch (_networkError) {
    // fetch only throws at the network layer: the local server exited,
    // is restarting, or the page outlived it.
    throw new Error(
      "无法连接本地服务：程序可能已退出或正在重启。请重新打开程序窗口，或刷新页面后重试。",
    );
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.success === false) {
    throw new Error(data.error || `请求失败：${response.status}`);
  }
  return data;
}

function hexToRgb(hex) {
  const normalized = String(hex || "").replace("#", "");
  if (!/^[0-9a-f]{6}$/i.test(normalized)) {
    return "255, 44, 85";
  }
  return [
    parseInt(normalized.slice(0, 2), 16),
    parseInt(normalized.slice(2, 4), 16),
    parseInt(normalized.slice(4, 6), 16),
  ].join(", ");
}

function setPlatformTheme(platform) {
  document.body.dataset.platform = platform.id;
  document.documentElement.style.setProperty("--platform", platform.accent || "#ff2c55");
  document.documentElement.style.setProperty(
    "--platform-rgb",
    hexToRgb(platform.accent),
  );
}

function setMessage(message, isError = false) {
  parseMessage.textContent = message || "";
  parseMessage.classList.toggle("error", isError);
}

function setSessionMessage(message, isError = false) {
  const session = currentSession();
  session.message = message || "";
  session.messageError = isError;
  setMessage(session.message, session.messageError);
}

function setFolderStatus(message, isError = false) {
  folderStatus.textContent = message || "";
  folderStatus.classList.toggle("error", isError);
}

function setBusy(button, busy, busyLabel, labelElement, idleLabel) {
  button.disabled = Boolean(busy);
  button.classList.toggle("is-busy", Boolean(busy));
  button.setAttribute("aria-busy", String(Boolean(busy)));
  if (labelElement) {
    labelElement.textContent = busy ? busyLabel : idleLabel;
  }
}

function updatePlatformButtons() {
  platformNav.querySelectorAll("[data-platform-id]").forEach((button) => {
    const isActive = button.dataset.platformId === state.currentPlatform;
    button.classList.toggle("active", isActive);
    button.setAttribute("aria-pressed", String(isActive));
  });
}

function renderOptions(platform, session) {
  platformOptions.innerHTML = "";
  (platform.options || []).forEach((option) => {
    const current =
      session.optionValues[option.id] ??
      option.default ??
      (option.type === "toggle" ? false : "");
    session.optionValues[option.id] = current;

    if (option.type === "toggle") {
      const label = document.createElement("label");
      label.className = "toggle-option";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.checked = Boolean(current);
      input.dataset.optionId = option.id;
      input.addEventListener("change", () => {
        session.optionValues[option.id] = input.checked;
      });
      const text = document.createElement("span");
      text.textContent = option.label;
      label.append(input, text);
      platformOptions.appendChild(label);
      return;
    }

    const row = document.createElement("label");
    row.className = "option-row";
    row.htmlFor = `option-${option.id}`;
    const labelText = document.createElement("span");
    labelText.className = "option-label";
    labelText.textContent = option.label;
    const select = document.createElement("select");
    select.id = `option-${option.id}`;
    select.dataset.optionId = option.id;
    (option.choices || []).forEach((choice) => {
      const item = document.createElement("option");
      item.value = choice.value;
      item.textContent = choice.label;
      item.selected = choice.value === current;
      select.appendChild(item);
    });
    select.addEventListener("change", () => {
      session.optionValues[option.id] = select.value;
    });
    row.append(labelText, select);
    platformOptions.appendChild(row);
  });
}

function renderPlatform(platformId) {
  const platform = state.platforms.get(platformId);
  if (!platform) return;
  const session = ensureSession(platformId);
  state.currentPlatform = platformId;
  setPlatformTheme(platform);
  updatePlatformButtons();
  platformTitle.textContent = `${platform.name}素材采集`;
  platformKicker.textContent = `${platform.id.toUpperCase()} / ${String(
    [...state.platforms.keys()].indexOf(platform.id) + 1,
  ).padStart(2, "0")}`;
  platformDescription.textContent = platform.description;
  shareText.placeholder = platform.placeholder;
  batchBadge.classList.toggle("hidden", !platform.supports_batch);
  downloadButtonText.textContent = platform.download_label;
  renderOptions(platform, session);
  $("channelsCapture").classList.toggle("hidden", platformId !== "channels");
  $("channelsLoginHint").classList.toggle("hidden", platformId !== "channels");
  setBusy(parseBtn, session.parsing, "正在解析…", parseButtonText, "解析内容");
  shareText.value = session.input;
  renderSession(session);
}

function renderSession(session) {
  setMessage(session.message, session.messageError);
  if (session.parsed) {
    renderWork(session.parsed);
  } else {
    renderEmpty();
  }
  renderTask(session.task);
  downloadBtn.disabled =
    !session.parseId || Boolean(session.task && ["queued", "running"].includes(session.task.status));
}

function renderEmpty() {
  emptyState.classList.remove("hidden");
  workInfo.classList.add("hidden");
  resultStatus.textContent = "等待解析";
  resultStatus.classList.remove("ready");
  previewGrid.innerHTML = "";
  const placeholder = document.createElement("div");
  placeholder.className = "preview-placeholder";
  const label = document.createElement("span");
  label.textContent = "素材将在这里有序呈现";
  placeholder.appendChild(label);
  previewGrid.appendChild(placeholder);
  previewHint.textContent = "解析后的图片、视频封面或文章素材会显示在这里。";
}

function renderWork(data) {
  emptyState.classList.add("hidden");
  workInfo.classList.remove("hidden");
  resultStatus.textContent = "解析完成";
  resultStatus.classList.add("ready");

  coverWrap.classList.remove("no-image");
  coverImage.removeAttribute("src");
  coverImage.alt = data.title || "内容封面";
  if (data.cover) {
    coverImage.src = data.cover;
    coverImage.onerror = () => coverWrap.classList.add("no-image");
  } else {
    coverWrap.classList.add("no-image");
  }

  typeBadge.textContent = typeLabels[data.content_type] || "素材";
  countBadge.textContent =
    data.content_type === "article"
      ? `${data.asset_count || 0} 张图片`
      : `${data.asset_count || 0} 个资源`;
  workTitle.textContent = data.title || "未命名内容";
  workAuthor.textContent = `作者：${data.author || "未知作者"}`;
  workId.textContent = `ID ${data.work_id || "-"}`;
  qualityText.textContent = data.quality || "";
  previewHint.textContent =
    data.content_type === "article"
      ? "Markdown 会保留正文结构，并把图片保存为文章同目录的相对路径。"
      : data.content_type === "mixed"
        ? "豆包原始图片与视频会按顺序批量保存。"
        : "点击下载后，素材会按平台与作品自动归档。";

  previewGrid.innerHTML = "";
  const assets = data.assets || [];
  if (data.content_type === "article" && !assets.length) {
    const articleCard = document.createElement("article");
    articleCard.className = "article-preview";
    const page = document.createElement("div");
    page.className = "article-page";
    page.textContent = "MD";
    const copy = document.createElement("div");
    const title = document.createElement("h3");
    title.textContent = data.title || "微信公众号文章";
    const info = document.createElement("p");
    info.textContent = "正文将导出为 Markdown 文件";
    copy.append(title, info);
    articleCard.append(page, copy);
    previewGrid.appendChild(articleCard);
    return;
  }

  assets.forEach((asset, index) => {
    const card = document.createElement("article");
    card.className = "preview-card";
    card.style.animationDelay = `${Math.min(index, 12) * 28}ms`;
    const image = document.createElement("img");
    image.loading = "lazy";
    image.alt = `${typeLabels[asset.type] || "素材"} ${asset.index || index + 1}`;
    image.src = asset.preview_url || data.cover || "";
    image.onerror = () => {
      image.removeAttribute("src");
      image.alt = "预览暂不可用";
    };
    card.appendChild(image);
    if (asset.type === "video") {
      const videoMark = document.createElement("span");
      videoMark.className = "video-mark";
      videoMark.textContent = "视频 · 下载后可播放";
      card.appendChild(videoMark);
    }
    const footer = document.createElement("div");
    footer.className = "preview-card-info";
    const number = document.createElement("b");
    number.textContent = String(asset.index || index + 1).padStart(2, "0");
    const detail = document.createElement("span");
    const size = asset.width && asset.height ? `${asset.width} × ${asset.height}` : "";
    detail.textContent =
      asset.definition || size || (asset.is_original ? "原始素材" : "预览");
    footer.append(number, detail);
    card.appendChild(footer);
    previewGrid.appendChild(card);
  });
}

function renderTask(task) {
  const safePercent = Math.max(0, Math.min(100, Number(task?.percent) || 0));
  progressBar.style.width = `${safePercent}%`;
  progressPercent.textContent = `${safePercent}%`;
  progressCurrent.textContent = task?.current || "尚未开始";
  progressCount.textContent = task
    ? `${task.current_index || 0} / ${task.total_items || 0}`
    : "0 / 0";

  fileList.innerHTML = "";
  (task?.files || []).forEach((file, index) => {
    const item = document.createElement("li");
    const name = String(file).split(/[\\/]/).pop();
    const label = document.createElement('span');
    label.textContent = name;
    item.append(label);
    item.title = file;
    if (/\.(mp4|webm|mov|m4v)$/i.test(file)) {
      const play = document.createElement('button');
      play.type = 'button'; play.className = 'play-file'; play.textContent = '▶ 播放';
      play.addEventListener('click', () => openVideo(`/api/tasks/${task.task_id}/media/${index}`, name));
      item.append(play);
    }
    fileList.appendChild(item);
  });
  errorList.innerHTML = "";
  (task?.errors || []).forEach((error) => {
    const item = document.createElement("li");
    item.textContent = error;
    errorList.appendChild(item);
  });
  taskEmpty.classList.toggle(
    "hidden",
    Boolean((task?.files || []).length || (task?.errors || []).length),
  );
}

async function parseWork() {
  const platformId = state.currentPlatform;
  const session = ensureSession(platformId);
  const text = shareText.value.trim();
  if (session.parsing) return;
  session.input = text;
  if (!text) {
    setSessionMessage("请先粘贴分享文本或链接。", true);
    return;
  }

  session.parsing = true;
  setBusy(parseBtn, true, "正在解析…", parseButtonText, "解析内容");
  downloadBtn.disabled = true;
  session.parseId = null;
  session.parsed = null;
  session.task = null;
  renderEmpty();
  renderTask(null);
  const parseOptions = readOptions(state.platforms.get(platformId), session);
  setSessionMessage(
    platformId === "channels" && parseOptions.source_mode !== "http"
      ? "正在通过腾讯元宝解析视频号；未登录时会自动打开登录页，完成登录后自动继续（只需一次）……"
      : platformId === "bilibili" && parseOptions.cookie_browser === "app"
      ? "正在打开应用内浏览器；如未登录 B 站，请在窗口中完成登录，登录后将自动解析……"
      : ["wechat", "xiaohongshu"].includes(platformId) && parseOptions.source_mode === "browser"
      ? "正在打开 Edge 真实页面；如出现验证请在窗口中完成……"
      : "正在解析内容……",
  );

  try {
    const data = await api("/api/parse", {
      method: "POST",
      body: JSON.stringify({
        platform: platformId,
        share_text: text,
        options: parseOptions,
      }),
    });
    session.parseId = data.parse_id;
    session.parsed = data;
    session.lastAutoParsedText = text;
    const warningText = data.warnings?.length ? `；${data.warnings[0]}` : "";
    session.message = `解析成功：${typeLabels[data.content_type] || "素材"}，共 ${data.asset_count || 0} 项${warningText}`;
    session.messageError = false;
    if (state.currentPlatform === platformId) {
      renderWork(data);
      setMessage(session.message);
      downloadBtn.disabled = false;
    }
  } catch (error) {
    session.message = error.message || "解析失败。";
    session.messageError = true;
    if (state.currentPlatform === platformId) setMessage(session.message, true);
  } finally {
    session.parsing = false;
    if (state.currentPlatform === platformId) {
      setBusy(parseBtn, false, "正在解析…", parseButtonText, "解析内容");
    }
  }
}

function readOptions(platform, session) {
  (platform.options || []).forEach((option) => {
    const input = platformOptions.querySelector(`[data-option-id="${option.id}"]`);
    if (!input) return;
    session.optionValues[option.id] =
      option.type === "toggle" ? input.checked : input.value;
  });
  return { ...session.optionValues };
}

async function startDownload() {
  const platform = state.platforms.get(state.currentPlatform);
  const session = currentSession();
  if (!session.parseId) {
    setSessionMessage("请先解析内容。", true);
    return;
  }

  const requestedDirectory = outputDir.value.trim();
  try {
    const validation = await api("/api/validate-output-dir", {
      method: "POST",
      body: JSON.stringify({ path: requestedDirectory }),
    });
    if (!validation.writable) {
      throw new Error(validation.error || "保存目录不可写，请重新选择。");
    }
    state.outputDir = validation.path || requestedDirectory;
    outputDir.value = state.outputDir;
    localStorage.setItem("materialDeskOutputDir", state.outputDir);
    setFolderStatus("目录可写，下载会保存到这里。");
  } catch (error) {
    setFolderStatus(error.message || "保存目录校验失败。", true);
    setSessionMessage(error.message || "保存目录校验失败。", true);
    outputDir.focus();
    return;
  }

  downloadBtn.disabled = true;
  downloadBtn.classList.add("is-busy");
  downloadBtn.setAttribute("aria-busy", "true");
  downloadButtonText.textContent = "正在创建任务…";
  session.task = {
    status: "queued",
    percent: 0,
    current: "创建下载任务",
    current_index: 0,
    total_items: session.parsed?.asset_count || 0,
    files: [],
    errors: [],
  };
  renderTask(session.task);
  setSessionMessage("下载任务已开始。");

  try {
    const data = await api("/api/download", {
      method: "POST",
      body: JSON.stringify({
        parse_id: session.parseId,
        output_dir: state.outputDir,
        options: readOptions(platform, session),
      }),
    });
    session.taskId = data.task_id;
    pollTask(state.currentPlatform, data.task_id);
  } catch (error) {
    session.task = null;
    downloadBtn.disabled = false;
    downloadBtn.classList.remove("is-busy");
    downloadBtn.setAttribute("aria-busy", "false");
    downloadButtonText.textContent = platform.download_label;
    setSessionMessage(error.message || "无法创建下载任务。", true);
  }
}

async function pollTask(platformId, taskId) {
  const session = ensureSession(platformId);
  try {
    const task = await api(`/api/tasks/${taskId}`);
    if (session.taskId !== taskId) return;
    session.task = task;
    if (state.currentPlatform === platformId) {
      renderTask(task);
      const isDownloading = ["queued", "running"].includes(task.status);
      downloadBtn.disabled = isDownloading;
      downloadBtn.classList.toggle("is-busy", isDownloading);
      downloadBtn.setAttribute("aria-busy", String(isDownloading));
      downloadButtonText.textContent = isDownloading
        ? `正在下载 ${Math.max(0, Math.min(100, Number(task.percent) || 0))}%`
        : state.platforms.get(platformId)?.download_label || "下载全部素材";
      if (task.status === "done") {
        session.lastOpenPath = task.open_path || task.output_dir || "";
        setSessionMessage("下载完成，已按平台归档。");
      } else if (task.status === "failed") {
        setSessionMessage(task.error || "下载失败。", true);
      }
    }
    if (task.status === "queued" || task.status === "running") {
      window.setTimeout(() => pollTask(platformId, taskId), 700);
    }
  } catch (error) {
    if (state.currentPlatform === platformId) {
      setSessionMessage(error.message || "读取任务进度失败。", true);
      downloadBtn.disabled = false;
      downloadBtn.classList.remove("is-busy");
      downloadBtn.setAttribute("aria-busy", "false");
      downloadButtonText.textContent =
        state.platforms.get(platformId)?.download_label || "下载全部素材";
    }
  }
}

function renderFolderItems(items) {
  folderPickerList.innerHTML = "";
  if (!items.length) {
    const empty = document.createElement("p");
    empty.className = "folder-picker-empty";
    empty.textContent = "当前目录没有子文件夹。";
    folderPickerList.appendChild(empty);
    return;
  }
  items.forEach((item) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "folder-picker-item";
    button.setAttribute("role", "option");
    button.dataset.path = item.path;
    button.title = item.path;
    const icon = document.createElement("span");
    icon.className = "folder-picker-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = "▰";
    const name = document.createElement("span");
    name.textContent = item.name || item.path;
    const arrow = document.createElement("span");
    arrow.className = "folder-picker-arrow";
    arrow.setAttribute("aria-hidden", "true");
    arrow.textContent = "›";
    button.append(icon, name, arrow);
    folderPickerList.appendChild(button);
  });
}

async function loadFolderPicker(path) {
  folderPickerStatus.textContent = "正在读取文件夹…";
  folderPickerStatus.classList.remove("error");
  folderPickerList.setAttribute("aria-busy", "true");
  folderPickerChoose.disabled = true;
  folderPickerUp.disabled = true;
  try {
    const data = await api("/api/browse-folders", {
      method: "POST",
      body: JSON.stringify({ path }),
    });
    state.folderPickerPath = data.path || "";
    folderPickerPath.value = data.path || "此电脑";
    folderPickerUp.dataset.path = data.path ? data.parent || "" : "";
    folderPickerUp.disabled = !data.path;
    folderPickerChoose.disabled = !data.path;
    renderFolderItems(data.path ? data.directories || [] : data.roots || []);
    folderPickerStatus.textContent = data.truncated
      ? "子文件夹较多，目前显示前 800 项。"
      : `${(data.path ? data.directories : data.roots)?.length || 0} 个可进入位置`;
  } catch (error) {
    folderPickerStatus.textContent = error.message || "无法读取该目录。";
    folderPickerStatus.classList.add("error");
  } finally {
    folderPickerList.setAttribute("aria-busy", "false");
  }
}

async function selectFolder() {
  setBusy(selectFolderBtn, true, "", null, "");
  if (!folderPickerDialog.open) {
    folderPickerDialog.showModal();
  }
  await loadFolderPicker(state.outputDir || outputDir.value.trim() || "");
}

async function chooseCurrentFolder() {
  const selectedPath = state.folderPickerPath;
  if (!selectedPath) return;
  folderPickerChoose.disabled = true;
  folderPickerStatus.textContent = "正在检查写入权限…";
  folderPickerStatus.classList.remove("error");
  try {
    const validation = await api("/api/validate-output-dir", {
      method: "POST",
      body: JSON.stringify({ path: selectedPath }),
    });
    if (!validation.writable) {
      throw new Error(validation.error || "所选文件夹不可写入。");
    }
    state.outputDir = validation.path || selectedPath;
    outputDir.value = state.outputDir;
    localStorage.setItem("materialDeskOutputDir", state.outputDir);
    setFolderStatus("目录可写，下载会保存到这里。");
    setSessionMessage("已更新统一素材目录。");
    folderPickerDialog.close("selected");
  } catch (error) {
    folderPickerStatus.textContent = error.message || "所选文件夹不可写入。";
    folderPickerStatus.classList.add("error");
    folderPickerChoose.disabled = false;
  }
}

function cancelFolderPicker() {
  folderPickerDialog.close("cancel");
  setSessionMessage("已取消文件夹选择。");
}

async function openFolder() {
  setBusy(openFolderBtn, true, "正在打开…", openFolderButtonText, "打开结果目录");
  try {
    const session = currentSession();
    const targetPath = session.lastOpenPath || outputDir.value.trim();
    if (!session.lastOpenPath) {
      const validation = await api("/api/validate-output-dir", {
        method: "POST",
        body: JSON.stringify({ path: targetPath }),
      });
      if (!validation.writable) {
        throw new Error(validation.error || "目录不可用，请重新选择。");
      }
      state.outputDir = validation.path || targetPath;
      outputDir.value = state.outputDir;
      localStorage.setItem("materialDeskOutputDir", state.outputDir);
    }
    await api("/api/open-folder", {
      method: "POST",
      body: JSON.stringify({
        path: session.lastOpenPath || state.outputDir,
      }),
    });
    setSessionMessage(session.lastOpenPath ? "已打开最近下载结果目录。" : "已打开统一素材目录。");
  } catch (error) {
    setSessionMessage(error.message || "无法打开目录。", true);
  } finally {
    setBusy(openFolderBtn, false, "正在打开…", openFolderButtonText, "打开结果目录");
  }
}

async function readSystemClipboard() {
  try {
    if (navigator.clipboard?.readText) {
      const text = await navigator.clipboard.readText();
      if (text) return text;
    }
  } catch (_error) {
    // The local API is the fallback when browser clipboard permission is denied.
  }
  const data = await api("/api/clipboard-text");
  return data.text || "";
}

async function pasteClipboard() {
  try {
    const text = (await readSystemClipboard()).trim();
    if (!text) {
      setSessionMessage("剪贴板里没有可粘贴的文本。", true);
      return;
    }
    await usePastedText(text, true);
  } catch (error) {
    setSessionMessage(error.message || "读取剪贴板失败。", true);
  }
}

async function usePastedText(text, shouldParse) {
  const detected = await api("/api/detect-platform", {
    method: "POST",
    body: JSON.stringify({ share_text: text }),
  });
  if (detected.platform && detected.platform !== state.currentPlatform) {
    switchPlatform(detected.platform);
  }
  const session = currentSession();
  shareText.value = text;
  session.input = text;
  if (shouldParse) {
    setSessionMessage(
      detected.platform
        ? `识别为${state.platforms.get(detected.platform)?.name || "对应平台"}，正在解析……`
        : "没有识别到已支持的平台链接。",
      !detected.platform,
    );
    if (detected.platform) await parseWork();
  }
}

async function checkClipboard() {
  if (!state.autoDetect) return;
  try {
    const text = (await readSystemClipboard()).trim();
    if (!text || text === state.lastClipboardText) return;
    state.lastClipboardText = text;
    const detected = await api("/api/detect-platform", {
      method: "POST",
      body: JSON.stringify({ share_text: text }),
    });
    if (!detected.platform) return;
    const session = ensureSession(detected.platform);
    if (text === session.lastAutoParsedText) return;
    await usePastedText(text, true);
  } catch (_error) {
    // Clipboard polling should not interrupt an active download.
  }
}

function setAutoDetect(enabled, announce = false) {
  state.autoDetect = enabled;
  autoParseBtn.classList.toggle("active", enabled);
  autoParseBtn.innerHTML = `<span></span>${enabled ? "自动识别开启" : "自动识别关闭"}`;
  window.clearInterval(state.clipboardTimer);
  if (enabled) {
    checkClipboard();
    state.clipboardTimer = window.setInterval(checkClipboard, 1800);
    if (announce) setSessionMessage("自动识别已开启，复制链接后会自动解析。");
  } else if (announce) {
    setSessionMessage("自动识别已关闭。");
  }
}

function switchPlatform(platformId) {
  if (!state.platforms.has(platformId) || platformId === state.currentPlatform) return;
  const previous = currentSession();
  previous.input = shareText.value;
  renderPlatform(platformId);
}

async function loadPlatforms() {
  const data = await api("/api/platforms");
  (data.platforms || []).forEach((platform) => {
    state.platforms.set(platform.id, platform);
    ensureSession(platform.id);
    if (!platformNav.querySelector(`[data-platform-id="${platform.id}"]`)) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "platform-button";
      button.dataset.platformId = platform.id;
      const icon = document.createElement("span");
      icon.className = "platform-icon";
      icon.style.color = platform.accent;
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = platform.id === "xiaohongshu" ? "红" : "▶";
      const label = document.createElement("span");
      label.textContent = platform.short_name;
      button.append(icon, label);
      platformNav.appendChild(button);
    }
  });
  const current = state.platforms.has(state.currentPlatform)
    ? state.currentPlatform
    : [...state.platforms.keys()][0];
  renderPlatform(current);
}

async function loadDefaultDir() {
  const remembered = localStorage.getItem("materialDeskOutputDir");
  try {
    const defaultData = await api("/api/default-output-dir");
    let resolved = defaultData.output_dir || "";
    if (remembered) {
      const validation = await api("/api/validate-output-dir", {
        method: "POST",
        body: JSON.stringify({ path: remembered }),
      });
      if (validation.writable && validation.path) {
        resolved = validation.path;
        if (validation.path !== remembered) {
          localStorage.setItem("materialDeskOutputDir", validation.path);
        }
      } else {
        localStorage.removeItem("materialDeskOutputDir");
        setFolderStatus("上次目录不可写，已切换到可用目录。", true);
      }
    }
    state.outputDir = resolved;
    outputDir.value = state.outputDir;
    if (!folderStatus.textContent) {
      setFolderStatus("目录可写，下载会保存到这里。");
    }
  } catch (_error) {
    outputDir.value = "";
    setFolderStatus("暂时无法验证目录，请重新选择文件夹。", true);
  }
}

platformNav.addEventListener("click", (event) => {
  const button = event.target.closest("[data-platform-id]");
  if (button) switchPlatform(button.dataset.platformId);
});
parseBtn.addEventListener("click", parseWork);
pasteBtn.addEventListener("click", pasteClipboard);
autoParseBtn.addEventListener("click", () => setAutoDetect(!state.autoDetect, true));
downloadBtn.addEventListener("click", startDownload);
openFolderBtn.addEventListener("click", openFolder);
selectFolderBtn.addEventListener("click", selectFolder);
folderPickerClose.addEventListener("click", cancelFolderPicker);
folderPickerCancel.addEventListener("click", cancelFolderPicker);
folderPickerUp.addEventListener("click", () => {
  loadFolderPicker(folderPickerUp.dataset.path || "");
});
folderPickerChoose.addEventListener("click", chooseCurrentFolder);
folderPickerList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-path]");
  if (button) loadFolderPicker(button.dataset.path);
});
folderPickerDialog.addEventListener("close", () => {
  setBusy(selectFolderBtn, false, "", null, "");
  state.folderPickerPath = "";
});
shareText.addEventListener("input", () => {
  currentSession().input = shareText.value;
});
shareText.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    parseWork();
  }
});
shareText.addEventListener("paste", () => {
  window.setTimeout(() => {
    currentSession().input = shareText.value;
    if (state.autoDetect) usePastedText(shareText.value.trim(), true);
  }, 0);
});
outputDir.addEventListener("change", async () => {
  const requestedDirectory = outputDir.value.trim();
  try {
    const validation = await api("/api/validate-output-dir", {
      method: "POST",
      body: JSON.stringify({ path: requestedDirectory }),
    });
    if (!validation.writable) {
      setFolderStatus(validation.error || "目录不可写，请重新选择。", true);
      return;
    }
    state.outputDir = validation.path || requestedDirectory;
    outputDir.value = state.outputDir;
    localStorage.setItem("materialDeskOutputDir", state.outputDir);
    setFolderStatus("目录可写，下载会保存到这里。");
  } catch (error) {
    setFolderStatus(error.message || "目录校验失败。", true);
  }
});

let capturePollTimer = null;
async function refreshCapture() {
  window.clearTimeout(capturePollTimer);
  try {
    const result = await api('/api/channels/capture');
    $('captureStart').disabled = result.running;
    $('captureStop').disabled = !result.running;
    const captureText = result.error || (result.running
      ? `采集中，已识别 ${result.items.length} 个视频。请在电脑微信重新打开并播放目标视频。`
      : '采集未启动。停止后仍可下载已识别的视频。');
    $('captureStatus').textContent = (result.running && !result.error && !result.script_hits)
      ? `${captureText}（尚未拦截到微信播放器脚本；若长时间为 0，说明当前微信版本可能不兼容采集方式，请改用元宝登录解析）`
      : captureText;
    $('captureItems').replaceChildren();
    for (const item of result.items || []) {
      const row = document.createElement('div');
      row.className = 'capture-item';
      const title = document.createElement('span');
      title.textContent = item.title;
      const select = document.createElement('button');
      select.type = 'button';
      select.textContent = '选择';
      select.addEventListener('click', () => {
        switchPlatform('channels');
        shareText.value = `capture://${item.id}`;
        parseWork();
      });
      row.append(title, select);
      $('captureItems').append(row);
    }
    if (result.running) capturePollTimer = window.setTimeout(refreshCapture, 1500);
  } catch (error) {
    $('captureStatus').textContent = error.message;
  }
}
$('captureStart').addEventListener('click', async () => {
  const agreed = window.confirm('启动采集将临时设置本机代理，并在当前 Windows 用户中安装一张仅用于微信相关域名的证书。只提取视频元数据，不记录登录信息；停止、程序退出或 15 分钟后恢复代理并移除证书。是否启动？');
  if (!agreed) return;
  $('captureStart').disabled = true;
  try {
    await api('/api/channels/capture/start', {method: 'POST',
      body: JSON.stringify({consent: 'temporary-wechat-proxy-and-certificate'})});
    await refreshCapture();
  } catch (error) {
    $('captureStart').disabled = false;
    $('captureStatus').textContent = error.message;
  }
});
$('captureStop').addEventListener('click', async () => {
  try {
    await api('/api/channels/capture/stop', {method: 'POST', body: '{}'});
    await refreshCapture();
  } catch (error) {
    $('captureStatus').textContent = error.message;
  }
});

let localVideoObjectUrl = null;
function openVideo(url, title) {
  const player = $('videoPlayer');
  player.pause();
  if (localVideoObjectUrl && localVideoObjectUrl !== url) {
    URL.revokeObjectURL(localVideoObjectUrl); localVideoObjectUrl = null;
  }
  player.src = url;
  player.classList.remove('hidden');
  $('playerEmpty').classList.add('hidden');
  $('playerTitle').textContent = title;
  $('playerStatus').textContent = '正在加载视频…';
  player.load();
  $('screeningRoom').scrollIntoView({behavior: 'smooth', block: 'center'});
  player.play().catch(() => { $('playerStatus').textContent = '点击播放器中的播放按钮开始。'; });
}
$('chooseVideoBtn').addEventListener('click', () => $('localVideoInput').click());
$('localVideoInput').addEventListener('change', (event) => {
  const file = event.target.files[0];
  if (!file) return;
  const url = URL.createObjectURL(file);
  openVideo(url, file.name);
  localVideoObjectUrl = url;
  event.target.value = '';
});
$('videoPlayer').addEventListener('loadedmetadata', () => {
  const p = $('videoPlayer');
  const seconds = Math.floor(p.duration || 0);
  $('playerStatus').textContent = `${p.videoWidth} × ${p.videoHeight} · ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')} · 可拖动进度条、调节音量或全屏播放`;
});
$('videoPlayer').addEventListener('error', () => {
  $('playerStatus').textContent = '浏览器无法播放此文件，可能是编码不兼容或文件已移动；可以在结果目录中用本地播放器打开。';
});
window.addEventListener('pagehide', () => { if (localVideoObjectUrl) URL.revokeObjectURL(localVideoObjectUrl); });

(async function init() {
  try {
    await Promise.all([loadPlatforms(), loadDefaultDir()]);
    setAutoDetect(true);
    await refreshCapture();
  } catch (error) {
    setMessage(error.message || "应用初始化失败，请刷新重试。", true);
  }
})();
