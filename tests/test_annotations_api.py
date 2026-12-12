"""Tests for annotation auth + list_files annotation_count extension."""
import http.client
import json
import threading
from http.cookies import SimpleCookie
from pathlib import Path

import pytest

from html_drop_server.api import register_routes
from html_drop_server.config import Config
from html_drop_server.server import make_server, routes
from html_drop_server.storage import annotations as anno_store


@pytest.fixture
def cfg_factory(tmp_path):
    """Factory that builds a Config with tmp paths."""
    from html_drop_server import _legacy_storage as storage

    def _make(docroot_files=None, password="test-password-abc"):
        docroot = tmp_path / "docroot"
        docroot.mkdir(exist_ok=True)
        if docroot_files:
            for name, content in docroot_files:
                if isinstance(content, str):
                    storage.upload(
                        docroot, name, content, max_size=10_000_000, force=True
                    )
                else:
                    (docroot / name).write_bytes(content)
        cfg = Config(
            host="127.0.0.1",
            port=0,
            docroot=str(docroot),
            public_base_url="https://notes.example.com",
            max_file_size=50 * 1024 * 1024,
            password=password,
            extra_top={},
        )
        return cfg

    return _make


@pytest.fixture
def http_server(cfg_factory):
    routes.clear()
    cfg = cfg_factory(docroot_files=[("design.html", "<h1>Design</h1>")])
    srv = make_server("127.0.0.1", 0, quiet=True)
    register_routes(cfg)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv, cfg
    finally:
        srv.shutdown()
        srv.server_close()
        routes.clear()


@pytest.fixture
def http_server_insecure(cfg_factory):
    """Like http_server but with allow_insecure_annotations=True (plain-HTTP mode)."""
    routes.clear()
    cfg = cfg_factory(docroot_files=[("design.html", "<h1>Design</h1>")])
    cfg.allow_insecure_annotations = True
    srv = make_server("127.0.0.1", 0, quiet=True)
    register_routes(cfg)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv, cfg
    finally:
        srv.shutdown()
        srv.server_close()
        routes.clear()


def test_insecure_mode_auth_sets_cookie_without_secure(http_server_insecure):
    srv, cfg = http_server_insecure
    host, port = srv.server_address
    conn, response = _post(
        host, port, "/api/auth",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        assert response.status == 204
        sc = response.getheader("Set-Cookie")
        assert "anno_session=" in sc
        assert "Secure" not in sc
        assert "HttpOnly" in sc
    finally:
        response.read()
        conn.close()


def test_insecure_mode_post_annotation_with_http_origin_succeeds(http_server_insecure):
    """Insecure mode: http Origin + matching Host:port → annotation created."""
    from html_drop_server.auth_anno import ANNO_COOKIE_NAME
    srv, cfg = http_server_insecure
    host, port = srv.server_address
    conn, response = _post(
        host, port, "/api/auth",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        sc = response.getheader("Set-Cookie")
        cookie = SimpleCookie()
        cookie.load(sc)
        cookie_value = cookie[ANNO_COOKIE_NAME].value
    finally:
        response.read()
        conn.close()
    conn, response = _post(
        host, port, "/api/files/design.html/annotations",
        body=b'{"quote":"q","comment":"c"}',
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Content-Type": "application/json",
            "Origin": "http://{}:{}".format(host, port),
            "Host": "{}:{}".format(host, port),
        },
    )
    try:
        assert response.status == 201
        data = json.loads(response.read())
        assert data["quote"] == "q"
    finally:
        response.read()
        conn.close()


def _post(host, port, path, body=b"", headers=None):
    hdrs = {"Content-Length": str(len(body))}
    if headers:
        hdrs.update(headers)
    conn = http.client.HTTPConnection(host, port, timeout=2)
    conn.request("POST", path, body=body, headers=hdrs)
    return conn, conn.getresponse()


def _get(host, port, path, headers=None):
    conn = http.client.HTTPConnection(host, port, timeout=2)
    conn.request("GET", path, headers=headers or {})
    return conn, conn.getresponse()


def _delete(host, port, path, headers=None):
    conn = http.client.HTTPConnection(host, port, timeout=2)
    conn.request("DELETE", path, headers=headers or {})
    return conn, conn.getresponse()


def test_auth_correct_password_sets_cookie(http_server):
    # goal: the management password exchanges for a browser session
    # case: POST /api/auth carries the effective Bearer credential
    # checks: cookie attributes are correct and the password is not exposed
    srv, cfg = http_server
    host, port = srv.server_address
    conn, response = _post(
        host,
        port,
        "/api/auth",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        assert response.status == 204
        set_cookie = response.getheader("Set-Cookie")
        assert set_cookie is not None
        assert "anno_session=" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "Secure" in set_cookie
        assert "SameSite=Lax" in set_cookie
        assert "Max-Age=1800" in set_cookie
        assert cfg.password not in set_cookie
        assert response.getheader("Cache-Control") == "no-store"
    finally:
        response.read()
        conn.close()


def test_auth_wrong_password_returns_401(http_server):
    srv, _ = http_server
    host, port = srv.server_address
    conn, response = _post(
        host, port, "/api/auth", headers={"Authorization": "Bearer WRONG"}
    )
    try:
        assert response.status == 401
    finally:
        response.read()
        conn.close()


def test_auth_missing_header_returns_401(http_server):
    srv, _ = http_server
    host, port = srv.server_address
    conn, response = _post(host, port, "/api/auth")
    try:
        assert response.status == 401
    finally:
        response.read()
        conn.close()


def test_get_api_auth_reports_session_status(http_server):
    """GET /api/auth: 204 with a valid cookie, 401 without — lets the UI
    skip the password dialog after a refresh (the HttpOnly cookie is
    JS-unreadable, so it must ask the server)."""
    from html_drop_server.auth_anno import ANNO_COOKIE_NAME

    srv, cfg = http_server
    host, port = srv.server_address

    # No cookie → 401.
    conn, response = _get(host, port, "/api/auth")
    try:
        assert response.status == 401
        assert response.getheader("Cache-Control") == "no-store"
    finally:
        response.read()
        conn.close()

    # Obtain a cookie via POST /api/auth.
    conn, response = _post(
        host, port, "/api/auth", headers={"Authorization": "Bearer " + cfg.password}
    )
    try:
        cookie = SimpleCookie()
        cookie.load(response.getheader("Set-Cookie"))
        cookie_value = cookie[ANNO_COOKIE_NAME].value
    finally:
        response.read()
        conn.close()

    # Same cookie on GET → 204 (status read does NOT reissue the cookie).
    conn, response = _get(
        host,
        port,
        "/api/auth",
        headers={"Cookie": ANNO_COOKIE_NAME + "=" + cookie_value},
    )
    try:
        assert response.status == 204
        assert response.getheader("Set-Cookie") is None
        assert response.getheader("Cache-Control") == "no-store"
    finally:
        response.read()
        conn.close()


def test_delete_api_auth_clears_session_cookie(http_server):
    """DELETE /api/auth expires the cookie so the UI can really log out."""
    srv, _ = http_server
    host, port = srv.server_address

    conn, response = _delete(
        host,
        port,
        "/api/auth",
        headers={"Origin": "https://notes.example.com", "Host": "notes.example.com"},
    )
    try:
        assert response.status == 204
        set_cookie = response.getheader("Set-Cookie")
        assert set_cookie is not None
        assert "anno_session=" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "Secure" in set_cookie
        assert "Max-Age=0" in set_cookie
        assert response.getheader("Cache-Control") == "no-store"
    finally:
        response.read()
        conn.close()


def test_delete_api_auth_rejects_cross_origin(http_server):
    # goal: a third-party page must not be able to force a logout
    # case: DELETE /api/auth with a foreign Origin
    # checks: rejected with 403 and no Set-Cookie
    srv, _ = http_server
    host, port = srv.server_address
    conn, response = _delete(
        host,
        port,
        "/api/auth",
        headers={"Origin": "https://evil.example.com", "Host": "notes.example.com"},
    )
    try:
        assert response.status == 403
        assert response.getheader("Set-Cookie") is None
    finally:
        response.read()
        conn.close()


def test_list_files_includes_annotation_count_zero(http_server):
    srv, _ = http_server
    host, port = srv.server_address
    conn, response = _get(host, port, "/api/files")
    try:
        assert response.status == 200
        data = json.loads(response.read())
        assert data["files"][0]["annotation_count"] == 0
    finally:
        conn.close()


def test_list_files_includes_annotation_count_nonzero(http_server):
    """Mutate docroot after server start, then re-fetch /api/files."""
    from html_drop_server.storage import annotations as anno_store

    srv, cfg = http_server
    anno_store.add(
        Path(cfg.docroot), "design.html", "quote", "comment"
    )
    host, port = srv.server_address
    conn, response = _get(host, port, "/api/files")
    try:
        data = json.loads(response.read())
        assert data["files"][0]["annotation_count"] == 1
    finally:
        conn.close()


def _cookie_header(cookie_value):
    return {"Cookie": "anno_session=" + cookie_value}


def _patch(host, port, path, body=b"", headers=None):
    hdrs = {"Content-Length": str(len(body))}
    if headers:
        hdrs.update(headers)
    conn = http.client.HTTPConnection(host, port, timeout=2)
    try:
        conn.request("PATCH", path, body=body, headers=hdrs)
        return conn.getresponse()
    finally:
        conn.close()


def test_get_annotations_public_returns_list(http_server):
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    anno_store.add(docroot, "design.html", "q1", "c1")
    anno_store.add(docroot, "design.html", "q2", "c2")
    host, port = srv.server_address
    conn, response = _get(host, port, "/api/files/design.html/annotations")
    try:
        assert response.status == 200
        data = json.loads(response.read())
        assert data["name"] == "design.html"
        assert len(data["annotations"]) == 2
    finally:
        conn.close()


def test_post_annotation_without_cookie_returns_401(http_server):
    srv, _ = http_server
    host, port = srv.server_address
    conn, response = _post(
        host,
        port,
        "/api/files/design.html/annotations",
        body=b'{"quote":"q","comment":"c"}',
        headers={"Content-Type": "application/json"},
    )
    try:
        assert response.status == 401
    finally:
        response.read()
        conn.close()


def test_post_annotation_with_cookie_and_origin_creates(http_server):
    """End-to-end: get a cookie via /api/auth, then POST annotation."""
    from html_drop_server.auth_anno import ANNO_COOKIE_NAME
    srv, cfg = http_server
    host, port = srv.server_address
    # Step 1: get cookie.
    conn, response = _post(
        host,
        port,
        "/api/auth",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        assert response.status == 204
        sc = response.getheader("Set-Cookie")
        cookie = SimpleCookie()
        cookie.load(sc)
        cookie_value = cookie[ANNO_COOKIE_NAME].value
    finally:
        response.read()
        conn.close()

    # Step 2: POST annotation with cookie + matching Origin.
    conn, response = _post(
        host,
        port,
        "/api/files/design.html/annotations",
        body=b'{"quote":"sudo mkdir","comment":"change"}',
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Content-Type": "application/json",
            "Origin": "https://notes.example.com",
            "Host": "notes.example.com",
        },
    )
    try:
        assert response.status == 201
        data = json.loads(response.read())
        assert data["quote"] == "sudo mkdir"
        assert data["comment"] == "change"
        assert data["author"] == anno_store.ANNO_AUTHOR
    finally:
        conn.close()


def test_post_annotation_with_wrong_origin_returns_403(http_server):
    from html_drop_server.auth_anno import ANNO_COOKIE_NAME
    srv, cfg = http_server
    host, port = srv.server_address
    conn, response = _post(
        host,
        port,
        "/api/auth",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        sc = response.getheader("Set-Cookie")
        cookie = SimpleCookie()
        cookie.load(sc)
        cookie_value = cookie[ANNO_COOKIE_NAME].value
    finally:
        response.read()
        conn.close()

    conn, response = _post(
        host,
        port,
        "/api/files/design.html/annotations",
        body=b'{"quote":"q","comment":"c"}',
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Content-Type": "application/json",
            "Origin": "https://evil.com",
            "Host": "notes.example.com",
        },
    )
    try:
        assert response.status == 403
    finally:
        response.read()
        conn.close()


def test_patch_annotation_with_valid_cookie_updates_comment(http_server):
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    entry = anno_store.add(docroot, "design.html", "q", "old")

    from html_drop_server.auth_anno import ANNO_COOKIE_NAME, sign_cookie
    cookie_value = sign_cookie(cfg.password)

    host, port = srv.server_address
    response = _patch(
        host,
        port,
        "/api/files/design.html/annotations/" + entry["id"],
        body=b'{"comment":"new"}',
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Content-Type": "application/json",
            "Origin": "https://notes.example.com",
            "Host": "notes.example.com",
        },
    )
    try:
        assert response.status == 200
        data = json.loads(response.read())
        assert data["comment"] == "new"
    finally:
        response.read()


def test_patch_legacy_author_after_password_rotation(http_server):
    # goal: password rotation must not lock the owner out of old annotations
    # case: sidecar carries the legacy tk_<sha256> author
    # checks: a valid current cookie edits it and the author becomes stable
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    entry = anno_store.add(docroot, "design.html", "q", "old")
    meta = docroot / "design.html.meta"
    doc = json.loads(meta.read_text(encoding="utf-8"))
    doc["annotations"][0]["author"] = "tk_1234abcd"
    meta.write_text(json.dumps(doc), encoding="utf-8")

    from html_drop_server.auth_anno import ANNO_COOKIE_NAME, sign_cookie
    cookie_value = sign_cookie(cfg.password)

    host, port = srv.server_address
    response = _patch(
        host,
        port,
        "/api/files/design.html/annotations/" + entry["id"],
        body=b'{"comment":"new"}',
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Content-Type": "application/json",
            "Origin": "https://notes.example.com",
            "Host": "notes.example.com",
        },
    )
    try:
        assert response.status == 200
        data = json.loads(response.read())
        assert data["comment"] == "new"
        assert data["author"] == anno_store.ANNO_AUTHOR
    finally:
        response.read()


def test_delete_annotation_with_cookie_succeeds(http_server):
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    entry = anno_store.add(docroot, "design.html", "q", "c")

    from html_drop_server.auth_anno import ANNO_COOKIE_NAME, sign_cookie
    cookie_value = sign_cookie(cfg.password)

    host, port = srv.server_address
    conn = http.client.HTTPConnection(host, port, timeout=2)
    try:
        conn.request(
            "DELETE",
            "/api/files/design.html/annotations/" + entry["id"],
            headers={
                "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
                "Origin": "https://notes.example.com",
                "Host": "notes.example.com",
            },
        )
        response = conn.getresponse()
        try:
            assert response.status == 200
            assert json.loads(response.read()) == {"deleted": True}
            assert anno_store.count(docroot, "design.html") == 0
        finally:
            response.read()
    finally:
        conn.close()


def test_delete_annotation_with_bearer_succeeds(http_server):
    # goal: the agent Bearer path can delete annotations
    # case: DELETE carries the management Bearer
    # checks: 200 {"deleted": true}; entry gone
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    entry = anno_store.add(docroot, "design.html", "q", "c")
    host, port = srv.server_address
    conn, response = _delete(
        host, port,
        "/api/files/design.html/annotations/" + entry["id"],
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        assert response.status == 200
        assert json.loads(response.read()) == {"deleted": True}
        assert anno_store.count(docroot, "design.html") == 0
    finally:
        conn.close()


def test_delete_annotation_with_bearer_missing_id_returns_404(http_server):
    # goal: Bearer delete reports a missing annotation distinctly
    # case: DELETE a never-existing id with the master Bearer
    # checks: 404 not_found (not the cookie path's 403)
    srv, cfg = http_server
    host, port = srv.server_address
    conn, response = _delete(
        host, port,
        "/api/files/design.html/annotations/NOPE",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        assert response.status == 404
        assert json.loads(response.read())["error"] == "not_found"
    finally:
        conn.close()


def test_delete_annotation_without_auth_returns_401(http_server):
    # goal: keep annotation deletion gated when neither secret is presented
    # case: DELETE without Bearer and without session cookie
    # checks: 401 unauthorized
    srv, _ = http_server
    host, port = srv.server_address
    conn, response = _delete(
        host, port, "/api/files/design.html/annotations/NOPE",
    )
    try:
        assert response.status == 401
    finally:
        conn.close()


def test_post_annotation_with_json_null_returns_400(http_server):
    """POST with body `null` → 400 invalid_args (must be JSON object)."""
    from html_drop_server.auth_anno import ANNO_COOKIE_NAME
    srv, cfg = http_server
    host, port = srv.server_address
    # Step 1: get cookie.
    conn, response = _post(
        host,
        port,
        "/api/auth",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        assert response.status == 204
        sc = response.getheader("Set-Cookie")
        cookie = SimpleCookie()
        cookie.load(sc)
        cookie_value = cookie[ANNO_COOKIE_NAME].value
    finally:
        response.read()
        conn.close()

    # Step 2: POST null.
    conn, response = _post(
        host,
        port,
        "/api/files/design.html/annotations",
        body=b'null',
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Content-Type": "application/json",
            "Origin": "https://notes.example.com",
            "Host": "notes.example.com",
        },
    )
    try:
        assert response.status == 400
        data = json.loads(response.read())
        assert data["error"] == "invalid_args"
    finally:
        conn.close()


def test_post_annotation_with_json_array_returns_400(http_server):
    """POST with body `[1,2,3]` → 400 invalid_args (must be JSON object)."""
    from html_drop_server.auth_anno import ANNO_COOKIE_NAME
    srv, cfg = http_server
    host, port = srv.server_address
    # Step 1: get cookie.
    conn, response = _post(
        host,
        port,
        "/api/auth",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        assert response.status == 204
        sc = response.getheader("Set-Cookie")
        cookie = SimpleCookie()
        cookie.load(sc)
        cookie_value = cookie[ANNO_COOKIE_NAME].value
    finally:
        response.read()
        conn.close()

    # Step 2: POST array.
    conn, response = _post(
        host,
        port,
        "/api/files/design.html/annotations",
        body=b'[1,2,3]',
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Content-Type": "application/json",
            "Origin": "https://notes.example.com",
            "Host": "notes.example.com",
        },
    )
    try:
        assert response.status == 400
        data = json.loads(response.read())
        assert data["error"] == "invalid_args"
    finally:
        conn.close()


def test_patch_annotation_with_json_string_returns_400(http_server):
    """PATCH with body `"a string"` → 400 invalid_args (must be JSON object)."""
    from html_drop_server.auth_anno import ANNO_COOKIE_NAME, sign_cookie
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    entry = anno_store.add(docroot, "design.html", "q", "old")
    cookie_value = sign_cookie(cfg.password)

    host, port = srv.server_address
    response = _patch(
        host,
        port,
        "/api/files/design.html/annotations/" + entry["id"],
        body=b'"a string"',
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Content-Type": "application/json",
            "Origin": "https://notes.example.com",
            "Host": "notes.example.com",
        },
    )
    try:
        assert response.status == 400
        data = json.loads(response.read())
        assert data["error"] == "invalid_args"
    finally:
        response.read()


# --- browser-side HTML deletion (anno session cookie + CSRF) ---------------
# DELETE /api/files/<name> accepts the agent's Bearer (unchanged) OR the
# browser's anno session cookie: the management page can delete a document
# while in annotation mode. The cookie path requires CSRF, like the
# annotation writes. Deleting HTML also cascades to its .meta sidecar so
# annotations don't outlive the document as orphans.

def test_delete_file_with_cookie_deletes_html_and_cascades_meta(http_server):
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    anno_store.add(docroot, "design.html", "q", "c")
    assert (docroot / "design.html.meta").exists()

    from html_drop_server.auth_anno import ANNO_COOKIE_NAME, sign_cookie
    cookie_value = sign_cookie(cfg.password)
    host, port = srv.server_address
    conn, response = _delete(
        host, port, "/api/files/design.html",
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Origin": "https://notes.example.com",
            "Host": "notes.example.com",
        },
    )
    try:
        assert response.status == 200
        assert json.loads(response.read()) == {"deleted": True}
        assert not (docroot / "design.html").exists()
        assert not (docroot / "design.html.meta").exists()  # cascaded
    finally:
        conn.close()


def test_public_annotations_never_expose_a_password_hash(http_server):
    # goal: public reads must not become an offline password oracle
    # case: legacy sidecar contains a tk_<password-hash> author
    # checks: API normalizes it to the fixed owner label
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    entry = anno_store.add(docroot, "design.html", "q", "c")
    meta = docroot / "design.html.meta"
    doc = json.loads(meta.read_text(encoding="utf-8"))
    doc["annotations"][0]["author"] = "tk_1234abcd"
    meta.write_text(json.dumps(doc), encoding="utf-8")
    host, port = srv.server_address
    conn, response = _get(host, port, "/api/files/design.html/annotations")
    try:
        assert response.status == 200
        data = json.loads(response.read())
        assert data["annotations"][0]["id"] == entry["id"]
        assert data["annotations"][0]["author"] == anno_store.ANNO_AUTHOR
    finally:
        conn.close()


def test_corrupt_annotation_sidecar_is_reported_and_html_stays_public(http_server):
    # goal: corruption must not look like an empty annotation list
    # case: GET annotations while the sidecar is malformed
    # checks: API returns 500; public HTML read still succeeds
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    (docroot / "design.html.meta").write_text("{broken", encoding="utf-8")
    host, port = srv.server_address

    conn, response = _get(host, port, "/api/files/design.html/annotations")
    try:
        assert response.status == 500
        assert json.loads(response.read())["error"] == "annotation_storage_error"
    finally:
        conn.close()

    conn, response = _get(host, port, "/files/design.html")
    try:
        assert response.status == 200
        assert b"Design" in response.read()
    finally:
        conn.close()


def test_delete_file_reports_annotation_cleanup_failure(http_server, monkeypatch):
    # goal: HTML deletion must not claim annotations were cascaded
    # case: the .meta unlink fails after the HTML has been removed
    # checks: 500 annotation_cleanup_failed and the sidecar remains visible
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    anno_store.add(docroot, "design.html", "q", "c")

    def boom(docroot_path, name):
        raise anno_store.AnnotationStorageError("simulated unlink failure")

    monkeypatch.setattr(anno_store, "delete_all_for", boom)
    host, port = srv.server_address
    conn, response = _delete(
        host, port, "/api/files/design.html",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        assert response.status == 500
        data = json.loads(response.read())
        assert data["error"] == "annotation_cleanup_failed"
        assert not (docroot / "design.html").exists()
        assert (docroot / "design.html.meta").exists()
    finally:
        conn.close()


def test_delete_annotation_without_cookie_or_bearer_returns_401(http_server):
    srv, cfg = http_server
    host, port = srv.server_address
    conn, response = _delete(host, port, "/api/files/design.html")
    try:
        assert response.status == 401
        response.read()
    finally:
        conn.close()


def test_delete_file_with_cookie_wrong_origin_returns_403(http_server):
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    from html_drop_server.auth_anno import ANNO_COOKIE_NAME, sign_cookie
    cookie_value = sign_cookie(cfg.password)
    host, port = srv.server_address
    conn, response = _delete(
        host, port, "/api/files/design.html",
        headers={
            "Cookie": ANNO_COOKIE_NAME + "=" + cookie_value,
            "Origin": "https://evil.example.com",
            "Host": "notes.example.com",
        },
    )
    try:
        assert response.status == 403
        response.read()
        # Rejected before touching disk.
        assert (docroot / "design.html").exists()
    finally:
        conn.close()


def test_delete_file_with_bearer_still_works_and_cascades(http_server):
    """Agent path (Bearer) is unchanged and also cascades .meta cleanup."""
    srv, cfg = http_server
    docroot = Path(cfg.docroot)
    anno_store.add(docroot, "design.html", "q", "c")
    host, port = srv.server_address
    conn, response = _delete(
        host, port, "/api/files/design.html",
        headers={"Authorization": "Bearer " + cfg.password},
    )
    try:
        assert response.status == 200
        response.read()
        assert not (docroot / "design.html").exists()
        assert not (docroot / "design.html.meta").exists()
    finally:
        conn.close()
