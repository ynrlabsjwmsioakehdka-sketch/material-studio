"""Android 端本地服务（Chaquopy 里运行）。

与桌面端共用同一套 ``/api/material/*`` 契约：这里只做三件事：

1. 组装 Flask app，把 ``install()`` 的蓝图挂上（解析/下载/任务轮询都由它提供）；
2. 提供手机专用页面 ``/``（``mobile_ui.INDEX_HTML``）；
3. 报告输出目录与已落盘文件，供 WebView 侧展示/导出。

之所以不复用 ``main.py``：桌面入口在模块级 import 了 cv2 / yt_dlp / playwright，
Android 上没有这些重型依赖，硬复用会在启动阶段就崩。
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

_LOCK = threading.Lock()
_STATE: dict[str, str] = {"output_dir": ""}


def _resolve_output_dir(explicit: str = "") -> str:
    candidate = (explicit or os.environ.get("MS_OUTPUT_DIR") or _STATE.get("output_dir") or "").strip()
    if not candidate:
        candidate = str(Path.home() / "MaterialStudio")
    path = Path(candidate)
    path.mkdir(parents=True, exist_ok=True)
    _STATE["output_dir"] = str(path)
    return str(path)


def create_app(output_dir: str = ""):
    from flask import Flask, jsonify, request

    from app.material_studio.integrations import install
    from platform_adapters import build_default_registry

    root = _resolve_output_dir(output_dir)
    flask_app = Flask(__name__)
    registry = build_default_registry()
    router = install(flask_app, registry=registry)

    @flask_app.get("/")
    def index():
        from mobile_ui import INDEX_HTML

        return INDEX_HTML, 200, {"Content-Type": "text/html; charset=utf-8"}

    @flask_app.get("/api/mobile/info")
    def info():
        return jsonify(
            {
                "success": True,
                "output_dir": root,
                "engines": sorted(router.engines),
                "platforms": [
                    {"id": item.get("id"), "name": item.get("name")}
                    for item in registry.public_platforms()
                ],
            }
        )

    @flask_app.get("/api/mobile/files")
    def files():
        directory = Path(str(request.args.get("dir") or root))
        entries: list[dict] = []
        if directory.exists():
            for item in sorted(directory.rglob("*")):
                if not item.is_file():
                    continue
                try:
                    stat = item.stat()
                except OSError:
                    continue
                entries.append(
                    {
                        "path": str(item),
                        "rel": str(item.relative_to(directory)),
                        "bytes": stat.st_size,
                        "mtime": int(stat.st_mtime),
                    }
                )
        return jsonify({"success": True, "dir": str(directory), "count": len(entries), "files": entries})

    return flask_app


def run_server(port: int = 8731, output_dir: str = "") -> None:
    """阻塞运行；Kotlin 侧放在后台线程里调用。"""

    app = create_app(output_dir)
    app.run(host="127.0.0.1", port=int(port), debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":  # pragma: no cover - 仅本地调试
    run_server(int(os.environ.get("MS_PORT", "8731")))
