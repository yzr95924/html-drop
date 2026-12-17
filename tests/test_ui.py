"""Static contracts and HTTP serving checks for the management page."""
import http.client
import re
import threading

import pytest

from html_drop_server import server as srv
from html_drop_server import ui as ui_mod


@pytest.fixture
def ui_server():
    srv.routes.clear()
    ui_mod.register_routes()
    http = srv.make_server("127.0.0.1", 0, quiet=True)
    t = threading.Thread(target=http.serve_forever, daemon=True)
    t.start()
    try:
        yield http
    finally:
        http.shutdown()
        http.server_close()
        srv.routes.clear()


def _get(srv_, path):
    host, port = srv_.server_address
    conn = http.client.HTTPConnection(host, port, timeout=2)
    try:
        conn.request("GET", path, headers={})
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read()
    finally:
        conn.close()


def test_ui_assets_are_served(ui_server):
    # goal: all browser assets are reachable without authentication
    # case: every management/public UI path
    # checks: status, content type and a stable marker per asset
    expected = [
        ("/", "text/html", b"html-drop"),
        ("/style.css", "text/css", b"--bg"),
        ("/app.js", "javascript", b"function preview"),
        ("/anno-viewer.js", "javascript", b"buildTextMap"),
        ("/anno-marks.css", "text/css", b"mark[data-anno-id]"),
        ("/preview-backdrop.js", "javascript", b"chooseBackdrop"),
    ]
    for path, content_type, marker in expected:
        status, headers, body = _get(ui_server, path)
        assert status == 200
        assert content_type in headers.get("Content-Type", "")
        assert marker in body


def test_index_does_not_persist_credentials(ui_server):
    # goal: the browser never stores the management password
    # case: page storage access
    # checks: only layout keys; no sessionStorage
    text = _get(ui_server, "/")[2].decode("utf-8")
    assert 'id="file-list"' in text

    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert "sessionStorage" not in js
    direct_calls = re.findall(r"localStorage\.(?:getItem|setItem)", js)
    assert len(direct_calls) == 6
    allowed = {
        "html-drop:annoCollapsed",
        "html-drop:filesCollapsed",
        "html-drop:lastFile",
        "html-drop:lastScroll",
        "html-drop:theme",
    }
    used = set(re.findall(r'"(html-drop:[\w-]+)"', js))
    assert used <= allowed
    assert "r.status === 401" in js
    assert "版本" in js


def test_file_list_contract(ui_server):
    # goal: files are keyboard-selectable and expose useful metadata
    # case: file list markup and rendering code
    # checks: item activation, visible upload time, tooltip and annotation badges
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert 'id="file-list"' in _get(ui_server, "/")[2].decode("utf-8")
    assert '.file-item[data-name]' in js
    assert 'item.setAttribute("tabindex"' in js
    assert '"Enter"' in js and '" "' in js
    assert "annotation_count" in js
    assert "anno-count" in js
    assert "fmtTimeAbs" in js
    assert 'time.className = "file-time"' in js
    assert "time.textContent = fmtTimeAbs(file.mtime)" in js
    assert 'item.title = "最后更新 " + fmtTimeAbs(file.mtime)' in js
    css = _get(ui_server, "/style.css")[2].decode("utf-8")
    assert ".file-time {" in css


def test_version_label_contract(ui_server):
    # goal: the management page shows which server version it talks to
    # case: top-left panel header markup and script
    # checks: version slot sits next to the title and is filled from /api/health
    html = _get(ui_server, "/")[2].decode("utf-8")
    panel = html.split('class="panel-head"', 1)[1].split("</div>", 1)[0]
    assert 'id="version"' in panel
    assert html.index("<h1>html-drop</h1>") < html.index('id="version"')
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert 'fetch("/api/health")' in js
    assert '$version.textContent = "v" + data.version' in js
    css = _get(ui_server, "/style.css")[2].decode("utf-8")
    assert ".version {" in css


def test_file_list_failure_is_retryable(ui_server):
    # goal: a failed list load is persistent and retryable
    # case: GET /api/files fails
    # checks: inline error text and retry button exist
    text = _get(ui_server, "/")[2].decode("utf-8")
    assert 'id="load-error"' in text
    assert 'id="load-error-text"' in text
    assert 'id="load-retry"' in text
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert "$loadRetry.onclick = loadFiles" in js
    assert '$fileList.setAttribute("aria-busy", "true")' in js


def test_search_contract(ui_server):
    # goal: filename search stays compact and reversible
    # case: search row, typing and Escape
    # checks: case-insensitive filtering, match count and full reset
    html = _get(ui_server, "/")[2].decode("utf-8")
    assert 'id="files-title"' in html
    assert 'id="files-search"' in html
    assert 'id="file-search-open"' in html
    assert 'id="file-search-close"' in html
    assert html.index('id="files-title"') < html.index('id="files-search"')
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert 'getAttribute("data-name").toLowerCase()' in js
    assert 'name.indexOf(searchQuery) >= 0' in js
    assert "item.hidden = !visible" in js
    assert 'getElementById("search-empty")' in js
    assert 'searchQuery = ""' in js
    assert '$searchInput.value = ""' in js
    assert '$filesSearch.hidden = true' in js
    assert 'e.key === "Escape" && !$filesSearch.hidden' in js
    assert 'e.key === "/" && !isEditable' in js


def test_preview_toolbar_contract(ui_server):
    # goal: the toolbar exposes sharing plus a direct theme switch
    # case: preview toolbar markup
    # checks: copy and theme are direct buttons; no menu layer remains
    html = _get(ui_server, "/")[2].decode("utf-8")
    assert 'id="preview-copy"' in html
    assert 'id="theme-toggle"' in html
    assert 'id="preview-more"' not in html
    assert 'id="preview-menu"' not in html
    assert 'id="anno-toggle"' not in html
    assert 'id="preview-open"' not in html
    assert 'id="anno-popover-prev"' in html
    assert 'id="anno-popover-next"' in html
    assert 'id="anno-popover-counter"' in html
    assert "window.open" not in _get(ui_server, "/app.js")[2].decode("utf-8")


def test_login_control_contract(ui_server):
    # goal: login is an explicit page-level control in the file panel
    # case: management page markup and app script
    # checks: stable ids, password dialog and a real logout call
    html = _get(ui_server, "/")[2].decode("utf-8")
    panel = html.split('class="panel-head"', 1)[1].split("</div>", 1)[0]
    assert 'id="login-toggle"' in panel
    assert 'id="login-toggle-preview"' in html
    assert '<dialog id="login-dialog"' in html
    assert 'id="login-password"' in html
    assert 'id="login-submit"' in html
    css = _get(ui_server, "/style.css")[2].decode("utf-8")
    assert "#login-toggle-preview { display: none; }" in css
    assert "#login-toggle-preview { display: inline-block; }" in css
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert "setLoggedIn" in js
    assert 'method: "DELETE"' in js


def test_layout_and_mobile_contract(ui_server):
    # goal: desktop keeps list + reader; mobile switches one view at a time
    # case: workspace, collapse and data-view rules
    # checks: fixed file column, persisted fold, mobile switches and back
    css = _get(ui_server, "/style.css")[2].decode("utf-8")
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    workspace = re.search(r"\.workspace\s*\{([^}]*)\}", css)
    assert workspace is not None
    assert "grid-template-columns: var(--files-w) minmax(0, 1fr)" in workspace.group(1)
    assert 'body[data-view="preview"] .files-panel { display: none; }' in css
    assert 'body[data-view="preview"] .reader { display: flex; }' in css
    assert 'body[data-view="files"] #anno-opener { display: none; }' in css
    assert "#files-expand { display: none !important; }" in css
    assert "body.files-collapsed .files-panel { display: none; }" in css
    assert "body.files-collapsed #files-expand { display: inline-block; }" in css
    assert "html-drop:filesCollapsed" in js
    assert 'classList.toggle("files-collapsed", collapsed)' in js
    assert 'setAttribute("data-view", "preview")' in js
    assert 'setAttribute("data-view", "files")' in js


def test_preview_theme_contract(ui_server):
    # goal: preview follows light/dark without a user-facing mode switch
    # case: canvas painting, theme variables and recolor script
    # checks: canvas stays inside document; both themes exist; no mode toggle
    html = _get(ui_server, "/")[2].decode("utf-8")
    assert 'id="preview-mode-toggle"' not in html
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert "html{background:" in js
    assert "body{filter:invert(1) hue-rotate(180deg);}" in js
    assert "choosePreviewStyle" in js
    assert "html-drop-preview-style" in js
    css = _get(ui_server, "/style.css")[2].decode("utf-8")
    assert "data-backdrop" not in css
    frame_rule = re.search(r"#preview-frame\s*\{([^}]*)\}", css)
    assert frame_rule is not None
    assert "background" not in frame_rule.group(1)
    assert ':root[data-theme="light"]' in css
    assert "--row-head" in css


def test_keyboard_and_reading_progress_contract(ui_server):
    # goal: keyboard reading and reload position keep working
    # case: PgUp/PgDn forwarding and last document/scroll persistence
    # checks: explicit scroll forwarding plus non-credential LS keys
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert '"PageDown"' in js or "'PageDown'" in js
    assert "scrollBy" in js
    assert "html-drop:lastFile" in js
    assert "html-drop:lastScroll" in js
    assert "preview(hasLast ? last : files[0].name)" in js