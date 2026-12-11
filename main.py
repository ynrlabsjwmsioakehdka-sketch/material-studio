"""Local desktop shell for the modular multi-platform downloader."""

from __future__ import annotations

import os
import shutil
import socket
import string
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from pathlib import Path
from typing import Any

if __name__ == '__main__' and len(sys.argv) == 4 and sys.argv[1] == '--capture-watchdog':
    from core.capture_windows import watchdog
    watchdog(sys.argv[2], int(sys.argv[3]))
    raise SystemExit(0)

from flask import Flask, Response, jsonify, request, send_from_directory, send_file

from core.tasks import TaskManager
from core.channels_capture import capture_service
from platform_adapters import AdapterRegistry, build_default_registry


APP_HOST = "127.0.0.1"
DEFAULT_PORT = 7868
PARSE_CACHE_TTL_SECONDS = 2 * 60 * 60
PARSE_CACHE_LIMIT = 120


def resource_path(relative_path: str) -> Path:
    base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base_path / relative_path


WEB_DIR = resource_path("web")
app = Flask(__name__, static_folder=str(WEB_DIR), static_url_path="")
registry: AdapterRegistry = build_default_registry()
task_manager = TaskManager()
parse_cache: dict[str, dict[str, Any]] = {}
parse_cache_lock = threading.Lock()
_collection_service = None
_collection_service_lock = threading.Lock()

# --- 万象素材台接入层 ------------------------------------------------------
# 语义路由（/api/material/hooks）+ 统一契约下载 + 批量采集 + 去水印后处理。
# 用 try 包住：接入层出错只让新入口降级，绝不影响原有的六大平台主流程。
try:
    from app.material_studio.integrations import install as install_material_studio

    material_router = install_material_studio(app, registry=registry)
    material_studio_error = ""
except Exception as _exc:  # pragma: no cover - 只在打包/缺依赖时触发
    material_router = None
    material_studio_error = f"{type(_exc).__name__}: {_exc}"


def _is_writable_directory(path: Path) -> bool:
    """Check a folder without leaving a marker file behind."""

    try:
        path.mkdir(parents=True, exist_ok=True)
        marker = path / f".write-test-{uuid.uuid4().hex}"
        marker.write_bytes(b"ok")
        marker.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def requested_output_dir() -> Path:
    return Path.home() / "Downloads" / "素材采集器"


def default_output_dir() -> str:
    """Choose a writable default while preserving Downloads when possible.

    Managed/portable Windows deployments can expose the user's Downloads
    folder as read-only.  Falling back here prevents a valid parse from
    becoming a task-level ``WinError 5``.
    """

    requested = requested_output_dir()
    runtime_root = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent
    )
    candidates = [
        requested,
        Path.home() / "素材采集器",
        runtime_root / "downloads" / "material-downloader",
        Path(tempfile.gettempdir()) / "material-downloader",
    ]
    for candidate in candidates:
        if _is_writable_directory(candidate):
            return str(candidate)
    return str(requested)


def resolve_download_dir(raw_path: str | None) -> Path:
    requested_default = requested_output_dir()
    requested = Path(raw_path or default_output_dir()).expanduser()
    if _is_writable_directory(requested):
        return requested

    # The old UI can keep the pre-fallback Downloads value in its input
    # field.  Redirect only that implicit default; never silently redirect a
    # user-selected custom directory.
    if requested == requested_default:
        fallback = Path(default_output_dir())
        if _is_writable_directory(fallback):
            return fallback
    raise OSError(
        f"保存目录不可写：{requested}。请更换目录或选择一个有写入权限的文件夹"
    )


def _cache_parse_result(result: dict[str, Any]) -> str:
    parse_id = uuid.uuid4().hex
    now = time.time()
    with parse_cache_lock:
        expired = [
            key
            for key, item in parse_cache.items()
            if now - float(item.get("created_at") or now) > PARSE_CACHE_TTL_SECONDS
        ]
        for key in expired:
            parse_cache.pop(key, None)

        while len(parse_cache) >= PARSE_CACHE_LIMIT:
            oldest_key = min(
                parse_cache,
                key=lambda key: float(parse_cache[key].get("created_at") or 0),
            )
            parse_cache.pop(oldest_key, None)
        parse_cache[parse_id] = {"created_at": now, "result": result}
    return parse_id


def _get_parse_result(parse_id: str) -> dict[str, Any] | None:
    with parse_cache_lock:
        cached = parse_cache.get(parse_id)
        if not cached:
            return None
        if time.time() - float(cached.get("created_at") or 0) > PARSE_CACHE_TTL_SECONDS:
            parse_cache.pop(parse_id, None)
            return None
        return cached.get("result")


def public_parse_result(parse_id: str, result: dict[str, Any]) -> dict[str, Any]:
    is_wechat = result.get("platform") == "wechat"
    safe_assets = []
    for asset in result.get("assets") or []:
        preview_url = asset.get("preview_url")
        if not preview_url and asset.get("type") == "image":
            preview_url = asset.get("url")
        if not preview_url and asset.get("type") == "video":
            preview_url = result.get("cover")
        if is_wechat and asset.get("type") == "image":
            preview_url = f"/api/preview-image/{parse_id}/{asset.get('index')}"
        safe_assets.append(
            {
                "type": asset.get("type"),
                "index": asset.get("index"),
                "preview_url": preview_url,
                "filename": asset.get("filename"),
                "width": asset.get("width"),
                "height": asset.get("height"),
                "duration": asset.get("duration"),
                "definition": asset.get("definition"),
                "source": asset.get("source"),
                "is_original": asset.get("is_original", False),
            }
        )

    public_cover = result.get("cover")
    if is_wechat and safe_assets:
        public_cover = safe_assets[0].get("preview_url") or public_cover

    return {
        "success": True,
        "parse_id": parse_id,
        "platform": result.get("platform"),
        "content_type": result.get("content_type"),
        "work_id": result.get("work_id") or result.get("aweme_id"),
        "title": result.get("title"),
        "author": result.get("author"),
        "cover": public_cover,
        "asset_count": result.get("asset_count", len(safe_assets)),
        "assets": safe_assets,
        "source_url": result.get("source_url"),
        "final_url": result.get("final_url"),
        "quality": result.get("quality"),
        "warnings": result.get("warnings") or [],
    }


@app.get("/api/preview-image/<parse_id>/<int:asset_index>")
def preview_image(parse_id: str, asset_index: int):
    """Proxy a WeChat image with the article's Referer and local session."""

    result = _get_parse_result(parse_id)
    if not result or result.get("platform") != "wechat":
        return jsonify({"success": False, "error": "预览资源已失效"}), 404

    asset = next(
        (
            item
            for item in result.get("assets") or []
            if int(item.get("index") or 0) == asset_index
            and item.get("type") == "image"
        ),
        None,
    )
    source_url = str((asset or {}).get("url") or "")
    if not source_url:
        return jsonify({"success": False, "error": "图片地址已失效"}), 404

    adapter = registry.get("wechat")
    referer = str(result.get("final_url") or result.get("source_url") or "")
    try:
        response = adapter.session.get(
            source_url,
            headers={"Referer": referer},
            timeout=(10, 40),
        )
        response.raise_for_status()
    except Exception as exc:
        return jsonify({"success": False, "error": f"图片预览失败：{exc}"}), 502

    content_type = str(response.headers.get("Content-Type") or "image/jpeg")
    if ";" in content_type:
        content_type = content_type.split(";", 1)[0].strip()
    return Response(
        response.content,
        mimetype=content_type if content_type.startswith("image/") else "image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


def bring_explorer_to_front(target: Path) -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        time.sleep(0.7)
        user32 = ctypes.windll.user32
        title_hint = (target.name or str(target)).lower()
        windows: list[int] = []
        enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        @enum_proc_type
        def enum_proc(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            if title_hint and title_hint in buffer.value.lower():
                windows.append(hwnd)
            return True

        user32.EnumWindows(enum_proc, 0)
        if windows:
            hwnd = windows[-1]
            user32.ShowWindow(hwnd, 9)
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            user32.SetForegroundWindow(hwnd)
    except Exception:
        return


def open_path_in_explorer(target: Path, select_file: Path | None = None) -> None:
    if os.name != "nt":
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, str(target)])
        return

    if select_file and select_file.exists():
        subprocess.Popen(["explorer.exe", f'/select,"{select_file}"'])
        focus_target = select_file.parent
    else:
        subprocess.Popen(["explorer.exe", "/n,", str(target)])
        focus_target = target
    threading.Thread(
        target=bring_explorer_to_front,
        args=(focus_target,),
        daemon=True,
    ).start()


def _folder_roots() -> list[Path]:
    """Return useful local roots without invoking a native dialog."""

    candidates = [Path.home()]
    if os.name == "nt":
        candidates.extend(
            Path(f"{letter}:\\")
            for letter in string.ascii_uppercase
            if Path(f"{letter}:\\").exists()
        )
    else:
        candidates.append(Path("/"))

    roots: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.normcase(str(candidate))
        if key not in seen:
            seen.add(key)
            roots.append(candidate)
    return roots


def browse_directories(raw_path: str | None) -> dict[str, Any]:
    """List one folder level for the in-app directory chooser."""

    if not str(raw_path or "").strip():
        roots = _folder_roots()
        return {
            "path": "",
            "parent": "",
            "roots": [{"name": path.name or str(path), "path": str(path)} for path in roots],
            "directories": [],
        }

    target = Path(str(raw_path).strip().strip('"')).expanduser()
    if not target.exists():
        raise FileNotFoundError(f"目录不存在：{target}")
    if not target.is_dir():
        raise NotADirectoryError(f"这不是文件夹：{target}")

    directories: list[dict[str, str]] = []
    try:
        for child in target.iterdir():
            try:
                if child.is_dir():
                    directories.append({"name": child.name, "path": str(child)})
            except OSError:
                continue
    except OSError as exc:
        raise PermissionError(f"无法读取目录：{target}（{exc}）") from exc
    directories.sort(key=lambda item: item["name"].casefold())

    parent = target.parent
    return {
        "path": str(target),
        "parent": "" if parent == target else str(parent),
        "roots": [],
        "directories": directories[:800],
        "truncated": len(directories) > 800,
    }


@app.get("/")
def index():
    return send_from_directory(WEB_DIR, "index.html")


@app.get("/api/health")
def health():
    payload = {"success": True, "platforms": len(registry.public_platforms())}
    payload["material_studio"] = bool(material_router is not None)
    if material_studio_error:
        payload["material_studio_error"] = material_studio_error
    return jsonify(payload)


@app.get("/api/platforms")
def list_platforms():
    return jsonify({"success": True, "platforms": registry.public_platforms()})


def get_collection_service():
    """Create the durable coordinator lazily, without starting a browser."""
    global _collection_service
    with _collection_service_lock:
        if _collection_service is None:
            from core.collection import CollectionService
            _collection_service = CollectionService(
                registry, task_manager, resolve_download_dir
            )
    return _collection_service


@app.before_request
def protect_collection_mutations():
    if not request.path.startswith("/api/collect/") or request.method != "POST":
        return None
    origin = request.headers.get("Origin")
    if (origin and origin != request.host_url.rstrip("/")) or request.headers.get("Sec-Fetch-Site") == "cross-site":
        return jsonify(success=False, error="请从本机素材台发起采集操作"), 403
    if not request.is_json:
        return jsonify(success=False, error="采集请求必须使用 JSON"), 415
    return None


def collection_payload() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValueError("请求内容必须是 JSON 对象")
    return payload


def collection_error(exc: Exception):
    if isinstance(exc, KeyError):
        return jsonify(success=False, error="采集任务不存在"), 404
    if isinstance(exc, (ValueError, TypeError, OSError)):
        return jsonify(success=False, error=str(exc) or "请求参数不正确"), 400
    if isinstance(exc, RuntimeError):
        return jsonify(success=False, error=str(exc)), 409
    app.logger.exception("Collection operation failed")
    return jsonify(success=False, error="采集服务发生错误，请查看本机日志"), 500


@app.get("/api/collect/capabilities")
def collection_capabilities():
    return jsonify(
        success=True,
        platforms=["douyin"],
        providers=[
            {"id": "ego", "label": "Ego 已登录浏览器", "available": bool(shutil.which("ego-browser"))},
            {"id": "browser", "label": "应用浏览器（备用）", "available": True},
            {
                "id": "deepseek", "label": "DeepSeek 公开搜索",
                "available": bool(os.environ.get("DEEPSEEK_API_KEY", "").strip()),
            },
        ],
        max_results=20,
    )


@app.post("/api/collect/plan")
def collection_plan():
    try:
        payload = collection_payload()
        plan = get_collection_service().plan(
            payload.get("text", ""),
            limit=payload.get("limit", 5),
            provider=payload.get("provider", "ego"),
        )
        return jsonify(success=True, plan=plan)
    except Exception as exc:
        return collection_error(exc)


@app.route("/api/collect/jobs", methods=["GET", "POST"])
def collection_jobs():
    try:
        service = get_collection_service()
        if request.method == "GET":
            return jsonify(success=True, jobs=service.list_jobs())
        payload = collection_payload()
        if not isinstance(payload.get("plan"), dict):
            raise ValueError("请先确认搜索条件")
        job = service.create(payload["plan"], output_dir=payload.get("output_dir"))
        return jsonify(success=True, job=job), 202
    except Exception as exc:
        return collection_error(exc)


@app.get("/api/collect/jobs/<job_id>")
def collection_job(job_id: str):
    try:
        job = get_collection_service().get(job_id)
        if job is None:
            raise KeyError(job_id)
        return jsonify(success=True, job=job)
    except Exception as exc:
        return collection_error(exc)


@app.post("/api/collect/jobs/<job_id>/<action>")
def collection_action(job_id: str, action: str):
    try:
        payload = collection_payload()
        service = get_collection_service()
        if action == "download":
            selected = payload.get("candidate_ids")
            if not isinstance(selected, list) or not selected or any(not isinstance(item, str) for item in selected):
                raise ValueError("请选择要下载的素材")
            job = service.download(job_id, selected)
        elif action == "resume":
            job = service.resume(job_id)
        elif action == "cancel":
            job = service.cancel(job_id)
        else:
            return jsonify(success=False, error="未知采集操作"), 404
        return jsonify(success=True, job=job)
    except Exception as exc:
        return collection_error(exc)


@app.get("/api/collect/jobs/<job_id>/media/<candidate_id>/<int:file_index>")
def collection_media(job_id: str, candidate_id: str, file_index: int):
    job = get_collection_service().get(job_id)
    candidate = next((item for item in (job or {}).get("candidates", []) if item.get("id") == candidate_id), None)
    files = (candidate or {}).get("files") or []
    if file_index >= len(files):
        return jsonify(success=False, error="素材文件不存在"), 404
    path = Path(files[file_index]).resolve()
    allowed = {".mp4", ".webm", ".mov", ".m4v", ".jpg", ".jpeg", ".png", ".webp"}
    if path.suffix.lower() not in allowed or not path.is_file():
        return jsonify(success=False, error="该文件无法预览"), 404
    return send_file(path, conditional=True, as_attachment=False)


@app.get('/api/channels/capture')
def channels_capture_status():
    return jsonify({'success': True, **capture_service.status()})


@app.post('/api/channels/capture/<action>')
def channels_capture_action(action):
    # Network/certificate changes must originate in this app's explicit UI.
    if request.headers.get('Origin') != request.host_url.rstrip('/'):
        return jsonify({'success': False, 'error': '请在本机应用页面操作采集开关'}), 403
    if action == 'start':
        payload = request.get_json(silent=True) or {}
        if payload.get('consent') != 'temporary-wechat-proxy-and-certificate':
            return jsonify({'success': False, 'error': '需要确认临时代理和证书说明'}), 400
        try:
            return jsonify({'success': True, **capture_service.start()})
        except Exception as exc:
            return jsonify({'success': False, 'error': str(exc)}), 400
    if action == 'stop':
        capture_service.stop()
        return jsonify({'success': True, **capture_service.status()})
    return jsonify({'success': False, 'error': '未知操作'}), 404


@app.post("/api/detect-platform")
def detect_platform():
    payload = request.get_json(silent=True) or {}
    share_text = str(payload.get("share_text") or "").strip()
    adapter = registry.detect(share_text)
    return jsonify(
        {
            "success": True,
            "platform": adapter.platform_id if adapter else None,
        }
    )


@app.get("/api/default-output-dir")
def get_default_output_dir():
    output_dir = default_output_dir()
    requested = requested_output_dir()
    return jsonify(
        {
            "success": True,
            "output_dir": output_dir,
            "requested_output_dir": str(requested),
            "fallback": str(Path(output_dir)) != str(requested),
        }
    )


@app.post("/api/validate-output-dir")
def validate_output_dir():
    """Validate a directory remembered by the browser before using it."""

    payload = request.get_json(silent=True) or {}
    raw_path = str(payload.get("path") or "").strip().strip('"')
    if not raw_path:
        output_dir = Path(default_output_dir())
        return jsonify(
            {
                "success": True,
                "writable": True,
                "path": str(output_dir),
                "fallback": str(output_dir) != str(requested_output_dir()),
            }
        )

    try:
        resolved = resolve_download_dir(raw_path)
    except OSError as exc:
        return jsonify(
            {
                "success": True,
                "writable": False,
                "path": raw_path,
                "error": str(exc),
            }
        )
    return jsonify(
        {
            "success": True,
            "writable": True,
            "path": str(resolved),
            "fallback": str(resolved) != raw_path,
        }
    )


@app.post("/api/parse")
def parse_share():
    payload = request.get_json(silent=True) or {}
    share_text = str(payload.get("share_text") or "").strip()
    platform_id = str(payload.get("platform") or "").strip()
    if not share_text:
        return jsonify({"success": False, "error": "请先粘贴分享文本或链接"}), 400

    try:
        adapter = registry.get(platform_id) if platform_id else registry.detect(share_text)
    except KeyError as exc:
        return jsonify({"success": False, "error": str(exc).strip("'")}), 400
    if not adapter:
        return jsonify({"success": False, "error": "暂时无法识别该链接所属平台"}), 400
    if platform_id and not adapter.can_handle(share_text):
        return (
            jsonify(
                {
                    "success": False,
                    "error": f"当前是“{adapter.name}”模块，但没有识别到对应链接",
                }
            ),
            400,
        )

    try:
        parse_options = (
            payload.get("options")
            if isinstance(payload.get("options"), dict)
            else {}
        )
        result = adapter.parse(share_text, parse_options)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc) or "解析失败"}), 400

    result["platform"] = adapter.platform_id
    parse_id = _cache_parse_result(result)
    return jsonify(public_parse_result(parse_id, result))


@app.post("/api/download")
def download_work():
    payload = request.get_json(silent=True) or {}
    parse_id = str(payload.get("parse_id") or "")
    parsed = _get_parse_result(parse_id)
    if not parsed:
        return (
            jsonify({"success": False, "error": "解析结果已失效，请重新解析"}),
            404,
        )

    try:
        adapter = registry.get(str(parsed.get("platform") or ""))
    except KeyError as exc:
        return jsonify({"success": False, "error": str(exc).strip("'")}), 400

    try:
        output_dir = resolve_download_dir(payload.get("output_dir"))
    except OSError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    task_id = task_manager.create(adapter, parsed, output_dir, options)
    return jsonify({"success": True, "task_id": task_id})


@app.get("/api/tasks/<task_id>")
def get_task(task_id: str):
    task = task_manager.get(task_id)
    if not task:
        return jsonify({"success": False, "error": "下载任务不存在"}), 404
    return jsonify(task)


@app.get('/api/tasks/<task_id>/media/<int:file_index>')
def play_task_video(task_id, file_index):
    """Serve only completed files registered by a download task, with seeking."""
    task = task_manager.get(task_id)
    files = (task or {}).get('files') or []
    if file_index >= len(files):
        return jsonify(success=False, error='视频文件不存在'), 404
    path = Path(files[file_index]).resolve()
    if path.suffix.lower() not in {'.mp4', '.webm', '.mov', '.m4v'} or not path.is_file():
        return jsonify(success=False, error='该文件无法在视频播放器中打开'), 404
    return send_file(path, conditional=True, as_attachment=False)


@app.post("/api/open-folder")
def open_folder():
    payload = request.get_json(silent=True) or {}
    try:
        raw_path = str(payload.get("path") or default_output_dir()).strip().strip('"')
        # A non-UTF-8 client can turn the Chinese folder name into question
        # marks.  Treat that as a stale implicit path and use the known-good
        # application directory instead of passing an invalid Windows path to
        # Explorer.
        if "?" in raw_path or "*" in raw_path:
            path = Path(default_output_dir())
        else:
            path = Path(raw_path).expanduser()
        if path.is_file():
            target = path.parent
            select_file = path
        else:
            target = path
            select_file = None
        target.mkdir(parents=True, exist_ok=True)
        open_path_in_explorer(target, select_file)
        return jsonify({"success": True})
    except Exception as exc:
        return jsonify(
            {
                "success": False,
                "error": f"无法打开目录：{exc}。请重新刷新页面后重试",
            }
        ), 500


@app.get("/api/clipboard-text")
def clipboard_text():
    try:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        try:
            text = root.clipboard_get()
        except tk.TclError:
            text = ""
        finally:
            root.destroy()
        return jsonify({"success": True, "text": text})
    except Exception as exc:
        return jsonify({"success": False, "error": f"无法读取系统剪贴板：{exc}"}), 500


@app.post("/api/browse-folders")
def browse_folders():
    payload = request.get_json(silent=True) or {}
    try:
        result = browse_directories(str(payload.get("path") or ""))
        return jsonify({"success": True, **result})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400


def find_available_port(start: int = DEFAULT_PORT) -> int:
    for port in range(start, start + 50):
        # 先探活：Windows 上 SO_REUSEADDR 允许两个进程绑定同一端口，
        # 直接 bind 探测会把「已被占用」误判为「可用」，导致新旧实例抢答。
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.25)
            if probe.connect_ex((APP_HOST, port)) == 0:
                continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                sock.bind((APP_HOST, port))
            except OSError:
                continue
            return port
    raise RuntimeError("无法找到可用的本地端口")


def open_browser_later(url: str) -> None:
    def opener() -> None:
        time.sleep(0.8)
        webbrowser.open(url)

    threading.Thread(target=opener, daemon=True).start()


def main() -> None:
    if not WEB_DIR.exists():
        raise RuntimeError(f"Web UI 资源不存在：{WEB_DIR}")
    forced = str(os.environ.get("DOUYIN_DOWNLOADER_PORT") or "").strip()
    port = int(forced) if forced.isdigit() else find_available_port()
    headless = str(os.environ.get("DOUYIN_DOWNLOADER_NO_BROWSER") or "").strip() not in ("", "0", "false")
    url = f"http://{APP_HOST}:{port}"
    if not headless:
        open_browser_later(url)
    print(f"[material-studio] serving on {url}", flush=True)
    app.run(host=APP_HOST, port=port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
