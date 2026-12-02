"""Bundled static web assets: the pinned OpenFOAM Research Masterclass export.

The desktop app serves ``openfoam_gui/web/masterclass`` from ``127.0.0.1`` on an
ephemeral port so the embedded **Case Generator** section works fully offline.

Security notes:
* The HTTP server binds ``127.0.0.1`` only (never a routable interface) and serves
  only the bundled directory — no uploads, no API, nothing writable.
* Paths are resolved by the stdlib handler; ``..`` segments cannot escape the root.
* The server is stateless and read-only; generated cases are exported by the
  browser as ZIP downloads (client-side packer), never by this server.
"""

from __future__ import annotations

import contextlib
import json
import threading
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def web_root() -> Path:
    """Locate the bundled web assets in-repo, as an installed package, or frozen."""
    import sys

    if getattr(sys, "frozen", False):  # PyInstaller: data lands at <_MEIPASS>/web
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        candidate = base / "web"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent.parent / "web"


def masterclass_dir() -> Path:
    return web_root() / "masterclass"


def build_info() -> dict | None:
    try:
        raw = json.loads((masterclass_dir() / "BUILD.json").read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def masterclass_available() -> bool:
    return (masterclass_dir() / "index.html").is_file()


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        pass


def start_local_server(directory: str | Path | None = None):
    """Serve the directory on 127.0.0.1:<ephemeral> in a daemon thread.

    Returns ``(httpd, base_url)``. The caller keeps ``httpd``; ``httpd.shutdown()``
    stops the server. Serving the bundle is idempotent — call once per app run.
    """
    root = Path(directory) if directory is not None else masterclass_dir()
    root = root.resolve()
    if not (root / "index.html").is_file():
        raise RuntimeError(
            f"Bundled web app not found at {root}. "
            "Rebuild it with scripts/build_masterclass_web.sh."
        )
    handler = partial(_QuietHandler, directory=str(root))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True, name="masterclass-web")
    thread.start()
    return httpd, f"http://127.0.0.1:{port}/"


def stop_local_server(httpd) -> None:
    with contextlib.suppress(Exception):
        httpd.shutdown()
    with contextlib.suppress(Exception):
        httpd.server_close()


def health_check(base_url: str, timeout_s: float = 3.0) -> tuple[bool, str]:
    """GET / and /generator/ and confirm they answer 200 with content."""
    details: list[str] = []
    ok = True
    for path in ("", "generator/"):
        try:
            with urllib.request.urlopen(  # noqa: S310 — health check against our own 127.0.0.1 server
                base_url.rstrip("/") + "/" + path, timeout=timeout_s
            ) as resp:
                body = resp.read()
                status = resp.status
            if status == 200 and body:
                details.append(f"/{path or ''} → 200 ({len(body)} B)")
            else:
                ok = False
                details.append(f"/{path} → {status}")
        except Exception as exc:  # noqa: BLE001 — report, never raise
            ok = False
            details.append(f"/{path} → unreachable ({exc})")
    return ok, "; ".join(details)
