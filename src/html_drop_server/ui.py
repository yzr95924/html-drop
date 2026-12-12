"""Serve the bundled management page (HTML + CSS + JS).

The page itself is **not** password-protected: it contains no secrets,
just an empty shell and JS that fetches the public ``/api/files`` list.
All sensitive operations happen at the ``/api/*`` layer, which requires
the management password.

Routes:

  - ``GET /``               → ``ui/index.html``
  - ``GET /style.css``      → ``ui/style.css``
  - ``GET /app.js``         → ``ui/app.js``
  - ``GET /anno-viewer.js`` → ``ui/anno-viewer.js`` (public-page annotation viewer)
  - ``GET /anno-marks.css`` → ``ui/anno-marks.css`` (shared <mark> highlight)
  - ``GET /preview-backdrop.js`` → ``ui/preview-backdrop.js`` (preview canvas decision)
"""
import os

from html_drop_server import server as srv


_HERE = os.path.dirname(__file__)
_UI_DIR = os.path.join(_HERE, "ui")

_FILES = {
    "/": "index.html",
    "/style.css": "style.css",
    "/app.js": "app.js",
    "/preview-backdrop.js": "preview-backdrop.js",
    "/anno-viewer.js": "anno-viewer.js",
    "/anno-marks.css": "anno-marks.css",
}

_TEXT_HTML = {"Content-Type": "text/html; charset=utf-8"}
_TEXT_CSS = {"Content-Type": "text/css; charset=utf-8"}
_TEXT_JS = {"Content-Type": "application/javascript; charset=utf-8"}

_CONTENT_TYPE_FOR = {
    "index.html": _TEXT_HTML,
    "style.css": _TEXT_CSS,
    "app.js": _TEXT_JS,
    "preview-backdrop.js": _TEXT_JS,
    "anno-viewer.js": _TEXT_JS,
    "anno-marks.css": _TEXT_CSS,
}


def _serve(filename):
    def handler(req, params, body):
        path = os.path.join(_UI_DIR, filename)
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            return (404, b"not found", {"Content-Type": "text/plain"})
        return (200, text.encode("utf-8"), _CONTENT_TYPE_FOR[filename])
    return handler


def register_routes() -> None:
    """Register the UI static-file routes on the server registry."""
    for url_path, filename in _FILES.items():
        pattern = "^" + url_path.rstrip("/") + "/?$"
        # For "/", rstrip + "/" + $ would be "^/$" — perfect.
        # For "/style.css", rstrip + "/" + $ would be "^/style.css/?$" — fine.
        srv.register("GET", pattern, _serve(filename))