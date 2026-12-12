"""Static contracts for the annotation UI and public viewer."""
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent.parent / "src" / "html_drop_server" / "ui"


def _html():
    return (UI_DIR / "index.html").read_text(encoding="utf-8")


def _css():
    return (UI_DIR / "style.css").read_text(encoding="utf-8")


def _js():
    return (UI_DIR / "app.js").read_text(encoding="utf-8")


def _viewer():
    return (UI_DIR / "anno-viewer.js").read_text(encoding="utf-8")


def test_annotation_controls_exist():
    # goal: login, sidebar, creation and popover controls are all present
    # case: management page markup
    # checks: stable element ids and user-facing password labels
    html = _html()
    assert 'id="login-toggle"' in html
    assert '<dialog id="login-dialog"' in html
    assert 'id="login-password"' in html
    assert 'id="login-submit"' in html
    assert "管理密码" in html
    assert "HTML_DROP_PASSWORD" in html
    assert 'id="anno-sidebar"' in html
    assert 'id="anno-list"' in html
    assert '<dialog id="anno-add-dialog"' in html
    assert 'id="anno-add-quote"' in html
    assert 'id="anno-add-comment"' in html
    assert 'id="anno-add-submit"' in html
    assert 'id="anno-add-fab"' in html
    assert 'id="anno-popover"' in html
    assert 'id="anno-popover-close"' in html
    assert 'id="anno-popover-prev"' in html
    assert 'id="anno-popover-next"' in html
    assert 'id="anno-popover-counter"' in html


def test_annotation_styles_exist():
    # goal: annotation surfaces keep their required layout primitives
    # case: management page stylesheet
    # checks: shared buttons, sidebar, dialogs, FAB and bounded popover
    css = _css()
    assert ".btn" in css
    assert "#anno-sidebar" in css
    assert "dialog {" in css
    assert "#anno-add-fab" in css
    assert "#anno-popover" in css
    assert "max-height: calc(100vh - 16px)" in css
    assert "overflow-wrap: anywhere" in css


def test_iframe_is_same_origin_and_scriptless():
    # goal: DOM-walk the preview without executing untrusted document scripts
    # case: iframe sandbox attribute
    # checks: allow-same-origin present, allow-scripts absent
    js = _js()
    assert "allow-same-origin" in js
    assert "allow-scripts" not in js


def test_session_probe_avoids_redundant_password_prompt():
    # goal: a valid HttpOnly session restores login without a prompt
    # case: management page startup
    # checks: /api/auth is probed and success flips the login state
    js = _js()
    assert "probeSession" in js
    assert "/api/auth" in js
    assert "setLoggedIn(true)" in js


def test_new_annotation_flow_contract():
    # goal: selection becomes a quoted, CSRF-protected annotation
    # case: iframe selection and POST handler
    # checks: selection tracking, quote cap, POST and CSRF header
    js = _js()
    assert "selectionchange" in js
    assert "getSelection" in js
    assert "MAX_QUOTE_LEN = 200" in js
    assert 'method: "POST"' in js
    assert "quote" in js and "comment" in js
    assert "csrfHeaders()" in js


def test_highlight_core_contract():
    # goal: annotations highlight across text and element boundaries
    # case: flattened text map plus repeated refreshes
    # checks: tree walk, block separators, splitText and unwrap before redraw
    js = _js()
    assert "createTreeWalker" in js
    assert "data-anno-id" in js
    assert "BLOCK_RE" in js
    assert "nearestBlock" in js
    assert "splitText" in js
    assert "buildTextMap" in js
    assert "unwrapMarks" in js
    assert ".normalize()" in js
    assert "invalid" in js


def test_highlight_skips_svg_mathml_and_nav():
    # goal: <mark> wrapping never breaks SVG / MathML rendering or TOC chrome
    # case: management page and public viewer highlight cores
    # checks: both walkers skip non-HTML text and nav / aside; the viewer
    # also skips its own panel, which would otherwise highlight its quotes
    for js in (_js(), _viewer()):
        assert "http://www.w3.org/2000/svg" in js
        assert "http://www.w3.org/1998/Math/MathML" in js
        assert 'closest("nav, aside")' in js
    assert 'closest("#ahda-panel, #ahda-chip, #ahda-popover")' in _viewer()


def test_public_viewer_is_read_only_and_derives_filename():
    # goal: public viewers can read highlights but never mutate annotations
    # case: public page script
    # checks: public GET/omit credentials, no write verbs, filename from URL
    js = _viewer()
    assert "/annotations" in js
    assert "buildTextMap" in js
    assert 'method: "POST"' not in js
    assert '"DELETE"' not in js
    assert "PATCH" not in js
    assert 'credentials' in js and '"omit"' in js
    assert "location.pathname" in js
    assert "/files/" in js
    assert "decodeURIComponent" in js


def test_mark_color_and_author_label_are_shared():
    # goal: preview and public page render the same highlight and owner label
    # case: shared stylesheet and author formatter
    # checks: canonical selector loaded by both scripts; "owner" shown in Chinese
    marks = (UI_DIR / "anno-marks.css").read_text(encoding="utf-8")
    app = _js()
    viewer = _viewer()
    assert "mark[data-anno-id]" in marks
    assert "/anno-marks.css" in app
    assert "/anno-marks.css" in viewer
    assert 'author === "owner" ? "管理员" : author' in app
    assert 'author === "owner" ? "管理员" : author' in viewer


def test_panels_fold_and_popovers_render_text():
    # goal: comments are readable without permanently covering the document
    # case: default fold, mark click and popover rendering
    # checks: folded defaults, click wiring and textContent-only data
    app = _js()
    viewer = _viewer()
    assert "lsBool(LS_ANNO_COLLAPSED, true)" in app
    assert "lsBool(LS_COLLAPSED, true)" in viewer
    assert "wireIframeMarks" in app and "showPreviewPopover" in app
    assert "showPopover" in viewer and "wireMarks" in viewer
    assert "$popQuote.textContent" in app and "$popComment.textContent" in app
    assert "$popQuote.textContent" in viewer and "$popComment.textContent" in viewer


def test_sidebar_layout_and_keyboard_fold_contract():
    # goal: an open sidebar pushes content and a folded one leaves tab order
    # case: annotation panel visibility and focus handling
    # checks: push layout, foldability, inert/aria-hidden and focus relocation
    css = _css()
    app = _js()
    sidebar = _html().split('id="anno-sidebar"', 1)[1].split(">", 1)[0]
    assert "body.anno-sidebar-open" in css
    assert "margin-right: var(--sidebar-w)" in css
    assert "width: var(--sidebar-w)" in css
    assert 'class="collapsed"' in sidebar
    assert 'aria-hidden="true"' in sidebar
    assert "inert" in sidebar
    assert "annoCollapse.hidden" not in app
    assert "wantVisible = relevant && !annoCollapsed" in app
    assert '$annoSidebar.setAttribute("inert", "")' in app
    assert "(relevant ? $annoOpener : $filesCollapse).focus()" in app
    assert "if (!c) $annoSidebarRefresh.focus();" in app


def test_browser_delete_is_confirmed_and_login_gated():
    # goal: only a logged-in session exposes destructive document deletion
    # case: per-row delete button and its click handler
    # checks: confirmation, DELETE call and CSS login gating
    app = _js()
    css = _css()
    assert "deleteFile" in app
    assert "window.confirm" in app
    assert 'method: "DELETE"' in app
    assert "row-delete" in app
    assert '"logged-in"' in app
    assert "row-delete" in css
    assert "logged-in" in css


def test_annotation_errors_do_not_clear_existing_data():
    # goal: a failed refresh must not look like all annotations were deleted
    # case: annotations GET returns a non-2xx status
    # checks: entries are not cleared and the user sees an error
    app = _js()
    assert 'if (!r.ok) throw new Error("http_" + r.status);' in app
    assert "批注加载失败，稍后重试" in app
    refresh_body = app.split("function refreshAnnoList", 1)[1].split(
        "function renderAnnoList", 1
    )[0]
    assert "annoEntries = []" not in refresh_body


def test_annotation_submit_is_single_flight():
    # goal: double click or repeated Enter cannot create duplicate annotations
    # case: a submit is already in flight
    # checks: guard plus disabled submit/cancel controls
    app = _js()
    assert "annoSubmitting" in app
    assert "$annoAddSubmit.disabled = submitting" in app
    assert 'id="anno-add-submit"' in _html()


def test_annotation_fab_stays_inside_viewport():
    # goal: selections near a viewport edge keep the add button reachable
    # case: FAB placement after selecting text
    # checks: horizontal and vertical clamping
    app = _js()
    assert "if (left + width > window.innerWidth - 8)" in app
    assert "if (top + height > window.innerHeight - 8)" in app