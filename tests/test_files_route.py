"""Tests for public GET and authenticated streaming PUT on /files/*."""
import hashlib
import http.client
import json
import threading

import pytest

from html_drop_server import api as api_mod
from html_drop_server import server as srv
from html_drop_server.config import Config


PASSWORD = "x" * 64


@pytest.fixture
def http_with_files(tmp_path):
    docroot = tmp_path / "notes"
    docroot.mkdir()
    cfg = Config(
        docroot=str(docroot),
        public_base_url="https://notes.example.com",
        port=8765,
        max_file_size=1024 * 1024,
        password=PASSWORD,
    )
    srv.routes.clear()
    api_mod.register_routes(cfg)
    http = srv.make_server("127.0.0.1", 0, quiet=True)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        yield http, cfg, docroot
    finally:
        http.shutdown()
        http.server_close()
        srv.routes.clear()


def _get(httpd, path):
    host, port = httpd.server_address
    conn = http.client.HTTPConnection(host, port, timeout=2)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def _put(httpd, path, body, *, auth=PASSWORD, content_length=None, content_sha256=None):
    host, port = httpd.server_address
    conn = http.client.HTTPConnection(host, port, timeout=5)
    try:
        if content_length is None:
            content_length = len(body)
        headers = {
            "Content-Length": str(content_length),
            "Content-Type": "text/html",
        }
        if auth is not None:
            headers["Authorization"] = "Bearer " + auth
        if content_sha256 is not None:
            headers["Content-SHA256"] = content_sha256
        conn.request("PUT", path, body=body, headers=headers)
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def _put_until_cap(httpd, path, declared_length, send_body):
    host, port = httpd.server_address
    conn = http.client.HTTPConnection(host, port, timeout=5)
    try:
        conn.putrequest("PUT", path)
        conn.putheader("Authorization", "Bearer " + PASSWORD)
        conn.putheader("Content-Type", "text/html")
        conn.putheader("Content-Length", str(declared_length))
        conn.endheaders()
        conn.send(send_body)
        response = conn.getresponse()
        response.read()
        return response.status
    finally:
        conn.close()


def test_get_serves_existing_html(http_with_files):
    # goal: public HTML is streamed with the correct content type
    # case: lowercase and uppercase .HTML names
    # checks: exact bytes and text/html
    httpd, _, docroot = http_with_files
    body = b"<html><body>hello</body></html>"
    (docroot / "design.html").write_bytes(body)
    status, headers, data = _get(httpd, "/files/design.html")
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert data == body

    (docroot / "Design.HTML").write_bytes(b"<html>upper</html>")
    status, _, data = _get(httpd, "/files/Design.HTML")
    assert status == 200 and data == b"<html>upper</html>"


def test_get_returns_uniform_404_for_bad_paths(http_with_files):
    # goal: missing, invalid, traversal and nested paths are indistinguishable
    # case: non-HTML, missing, encoded traversal and subpath requests
    # checks: every response is 404
    httpd, _, docroot = http_with_files
    (docroot / "readme.txt").write_text("hi")
    (docroot / "real.html").write_bytes(b"x")
    for path in (
        "/files/readme.txt",
        "/files/missing.html",
        "/files/../../etc/passwd",
        "/files/sub/real.html",
    ):
        assert _get(httpd, path)[0] == 404


def test_get_streams_large_html(http_with_files):
    # goal: large documents do not depend on whole-file buffering
    # case: a 2 MiB HTML response
    # checks: Content-Length and bytes round-trip exactly
    httpd, _, docroot = http_with_files
    body = b"<html>" + b"x" * (2 * 1024 * 1024) + b"</html>"
    (docroot / "big.html").write_bytes(body)
    status, headers, data = _get(httpd, "/files/big.html")
    assert status == 200
    assert int(headers["Content-Length"]) == len(body)
    assert data == body


def test_annotation_viewer_injection_cases(http_with_files):
    # goal: inject the read-only viewer once, only when annotations exist
    # case: annotated with/without body/html, existing viewer, plain document
    # checks: exactly one tag in the right place; no change when unannotated
    from html_drop_server.storage import annotations as anno_store

    httpd, _, docroot = http_with_files

    (docroot / "design.html").write_text(
        "<html><body><p>hello world</p></body></html>", encoding="utf-8"
    )
    anno_store.add(docroot, "design.html", "hello world", "a note")
    status, headers, data = _get(httpd, "/files/design.html")
    assert status == 200
    text = data.decode("utf-8")
    assert text.count('<script src="/anno-viewer.js"') == 1
    assert text.index('<script src="/anno-viewer.js"') < text.lower().index(
        "</body>"
    )
    assert "hello world" in text
    assert int(headers["Content-Length"]) == len(data)

    (docroot / "plain.html").write_bytes(b"<html><body>plain</body></html>")
    assert _get(httpd, "/files/plain.html")[2] == b"<html><body>plain</body></html>"

    (docroot / "existing.html").write_text(
        '<html><body>x<script src="/anno-viewer.js" defer></script></body></html>',
        encoding="utf-8",
    )
    anno_store.add(docroot, "existing.html", "x", "n")
    assert _get(httpd, "/files/existing.html")[2].decode().count(
        "anno-viewer.js"
    ) == 1

    (docroot / "no-body.html").write_text("<html><p>hi</p></html>", encoding="utf-8")
    anno_store.add(docroot, "no-body.html", "hi", "n")
    no_body = _get(httpd, "/files/no-body.html")[2].decode()
    assert no_body.count("anno-viewer.js") == 1
    assert no_body.index("anno-viewer.js") < no_body.lower().index("</html>")

    (docroot / "fragment.html").write_text("plain fragment", encoding="utf-8")
    anno_store.add(docroot, "fragment.html", "fragment", "n")
    fragment = _get(httpd, "/files/fragment.html")[2].decode()
    assert fragment.startswith("plain fragment")
    assert fragment.count("anno-viewer.js") == 1


def test_put_metadata_and_roundtrip(http_with_files):
    # goal: a successful PUT returns everything the client needs
    # case: upload then public GET
    # checks: name, URL, size, sha256, persisted bytes
    httpd, _, docroot = http_with_files
    body = b"<html><body>hello</body></html>"
    status, _, data = _put(httpd, "/files/design.html", body)
    assert status == 201
    payload = json.loads(data)
    assert payload["name"] == "design.html"
    assert payload["url"] == "https://notes.example.com/files/design.html"
    assert payload["size"] == len(body)
    assert payload["sha256"] == hashlib.sha256(body).hexdigest()
    assert (docroot / "design.html").read_bytes() == body
    assert _get(httpd, "/files/design.html")[2] == body


def test_put_requires_bearer_and_valid_name(http_with_files):
    # goal: unauthenticated and malformed uploads never write
    # case: missing/wrong Bearer, invalid characters and traversal
    # checks: 401/400 responses
    httpd, _, docroot = http_with_files
    assert _put(httpd, "/files/a.html", b"x", auth=None)[0] == 401
    assert _put(httpd, "/files/a.html", b"x", auth="wrong")[0] == 401
    assert _put(httpd, "/files/bad%20name.html", b"x")[0] == 400
    assert _put(httpd, "/files/..%2Fetc%2Fpasswd.html", b"x")[0] == 400
    assert list(docroot.iterdir()) == []


def test_put_requires_a_bounded_content_length(http_with_files):
    # goal: uploads are length-bounded before and during streaming
    # case: missing header, declared over server cap, actual over file cap
    # checks: 411/413 and no resulting file or tmp
    httpd, _, docroot = http_with_files
    host, port = httpd.server_address
    conn = http.client.HTTPConnection(host, port, timeout=2)
    try:
        conn.putrequest("PUT", "/files/x.html")
        conn.putheader("Authorization", "Bearer " + PASSWORD)
        conn.endheaders()
        conn.send(b"<html>x</html>")
        assert conn.getresponse().status == 411
    finally:
        conn.close()

    assert _put(
        httpd,
        "/files/x.html",
        b"x",
        content_length=60 * 1024 * 1024,
    )[0] == 413
    assert _put_until_cap(
        httpd, "/files/big.html", 2 * 1024 * 1024, b"x" * (1024 * 1024 + 65536)
    ) == 413
    assert not (docroot / "big.html").exists()
    assert not list(docroot.glob("*.tmp"))


def test_put_conflicts_and_sha_rollback(http_with_files):
    # goal: overwrite skips conflict only with force and never on bad integrity
    # case: conflict, force, case variant and SHA mismatch
    # checks: statuses, preserved casing and unchanged bytes on failure
    from html_drop_server.storage import annotations as anno_store

    httpd, _, docroot = http_with_files
    (docroot / "Design.HTML").write_bytes(b"old")
    assert _put(httpd, "/files/design.html", b"new")[0] == 409
    status, _, payload = _put(
        httpd, "/files/design.html?force=true", b"new"
    )
    assert status == 201
    assert json.loads(payload)["name"] == "Design.HTML"
    assert sorted(p.name for p in docroot.iterdir()) == ["Design.HTML"]

    anno_store.add(docroot, "Design.HTML", "q", "c")
    meta_before = (docroot / "Design.HTML.meta").read_bytes()
    status, _, payload = _put(
        httpd,
        "/files/design.html?force=true",
        b"must-not-land",
        content_sha256="0" * 64,
    )
    assert status == 400
    assert json.loads(payload)["error"] == "sha256_mismatch"
    assert (docroot / "Design.HTML").read_bytes() == b"new"
    assert (docroot / "Design.HTML.meta").read_bytes() == meta_before


def test_put_sha_and_large_stream_roundtrip(http_with_files):
    # goal: optional integrity checks and the streaming path both work
    # case: matching SHA then a 700 KiB body
    # checks: 201 and exact bytes
    httpd, _, docroot = http_with_files
    body = b"<html>ok</html>"
    good = hashlib.sha256(body).hexdigest()
    assert _put(
        httpd, "/files/ok.html", body, content_sha256=good
    )[0] == 201
    assert (docroot / "ok.html").read_bytes() == body

    large = b"<html>" + b"y" * (700 * 1024) + b"</html>"
    assert _put(httpd, "/files/big.html", large)[0] == 201
    assert (docroot / "big.html").read_bytes() == large