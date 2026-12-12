"""Static contracts and HTTP serving checks for the management page."""
import http.client
import re
import threading

import pytest

from agent_html_drop import server as srv
from agent_html_drop import ui as ui_mod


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
        ("/", "text/html", b"agent-html-drop"),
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


def test_index_does_not_accept_or_persist_credentials(ui_server):
    # goal: the browser never stores a management credential
    # case: page markup, storage access and a 401 response
    # checks: no token controls; only layout keys; no sessionStorage
    text = _get(ui_server, "/")[2].decode("utf-8")
    assert 'id="token-input"' not in text
    assert 'id="token-bar"' not in text
    assert 'id="token-save"' not in text
    assert 'id="file-list"' in text

    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert "sessionStorage" not in js
    direct_calls = re.findall(r"localStorage\.(?:getItem|setItem)", js)
    assert len(direct_calls) == 6
    allowed = {
        "agent-html-drop:annoCollapsed",
        "agent-html-drop:filesCollapsed",
        "agent-html-drop:tocHidden",
        "agent-html-drop:lastFile",
        "agent-html-drop:lastScroll",
        "agent-html-drop:theme",
    }
    used = set(re.findall(r'"(agent-html-drop:[\w-]+)"', js))
    assert used <= allowed
    assert "lsSetBool(token" not in js
    assert "lsSetStr(token" not in js
    assert "lsSetNumber(token" not in js
    assert "r.status === 401" in js
    assert "版本" in js


def test_file_list_contract(ui_server):
    # goal: files are keyboard-selectable and expose useful metadata
    # case: file list markup and rendering code
    # checks: item activation, absolute-time tooltip and annotation badges
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert 'id="file-list"' in _get(ui_server, "/")[2].decode("utf-8")
    assert '.file-item[data-name]' in js
    assert 'item.setAttribute("tabindex"' in js
    assert '"Enter"' in js and '" "' in js
    assert "annotation_count" in js
    assert "anno-count" in js
    assert "fmtTimeAbs" in js
    assert 'item.title = "最后更新 " + fmtTimeAbs(file.mtime)' in js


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
    # goal: the toolbar exposes one sharing action plus secondary controls
    # case: preview toolbar and menu markup
    # checks: copy is direct; annotation/theme are in More; no legacy open
    html = _get(ui_server, "/")[2].decode("utf-8")
    assert 'id="preview-copy"' in html
    assert 'id="preview-open"' not in html
    menu_start = html.index('id="preview-menu"')
    menu_end = html.index("</div>", menu_start)
    menu = html[menu_start:menu_end]
    assert 'id="anno-toggle"' in menu
    assert 'id="theme-toggle"' in menu
    assert 'id="toc-toggle"' not in menu
    assert html.index('id="toc-toggle"') > html.index('class="preview-actions"')
    assert 'id="anno-popover-prev"' in html
    assert 'id="anno-popover-next"' in html
    assert 'id="anno-popover-counter"' in html
    assert "window.open" not in _get(ui_server, "/app.js")[2].decode("utf-8")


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
    assert "agent-html-drop:filesCollapsed" in js
    assert 'classList.toggle("files-collapsed", collapsed)' in js
    assert 'setAttribute("data-view", "preview")' in js
    assert 'setAttribute("data-view", "files")' in js


def test_outline_toggle_contract(ui_server):
    # goal: documents with an outline expose it without opening a menu
    # case: preview toolbar and outline state
    # checks: button is hidden without an outline and reflects visibility
    html = _get(ui_server, "/")[2].decode("utf-8")
    assert 'id="toc-toggle"' in html
    assert ">大纲</button>" in html
    js = _get(ui_server, "/app.js")[2].decode("utf-8")
    assert "$tocToggle.hidden = !sidebar" in js
    assert '$tocToggle.setAttribute("aria-pressed", tocHidden ? "false" : "true")' in js
    assert '$tocToggle.title = tocHidden ? "显示大纲" : "隐藏大纲"' in js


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
    assert "ahd-preview-style" in js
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
    assert "agent-html-drop:lastFile" in js
    assert "agent-html-drop:lastScroll" in js
    assert "preview(hasLast ? last : files[0].name)" in js