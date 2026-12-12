"""Tests for the public management API."""
import http.client
import json
import threading

import pytest

from html_drop_server import api as api_mod
from html_drop_server import server as srv
from html_drop_server.config import Config


PASSWORD = "x" * 64
AUTH = "Bearer " + PASSWORD


@pytest.fixture
def http_with_api(tmp_path):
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


def _request(httpd, method, path, headers=None):
    host, port = httpd.server_address
    conn = http.client.HTTPConnection(host, port, timeout=2)
    try:
        conn.request(method, path, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def test_health_and_public_file_list(http_with_api):
    # goal: health and file metadata are public and complete
    # case: empty list, stale auth header, then mixed docroot
    # checks: health fields, ignored stale credential, HTML filtering and URLs
    httpd, _, docroot = http_with_api
    status, _, body = _request(httpd, "GET", "/api/health")
    assert status == 200
    health = json.loads(body)
    assert health["status"] == "ok"
    assert "version" in health
    assert health["public_base_url"] == "https://notes.example.com"

    status, _, body = _request(httpd, "GET", "/api/files")
    assert status == 200 and json.loads(body)["files"] == []
    assert _request(
        httpd, "GET", "/api/files", headers={"Authorization": "Bearer wrong"}
    )[0] == 200

    (docroot / "design.html").write_text("<title>My Design</title>")
    (docroot / "readme.txt").write_text("hi")
    status, _, body = _request(httpd, "GET", "/api/files")
    files = json.loads(body)["files"]
    assert [f["name"] for f in files] == ["design.html"]
    assert files[0]["title"] == "My Design"
    assert files[0]["url"].startswith("https://notes.example.com/files/")
    assert files[0]["size"] > 0


def test_delete_requires_password_and_handles_all_outcomes(http_with_api):
    # goal: deletion is authenticated and distinguishes invalid/missing/existing
    # case: no/wrong password, invalid name, missing file, then existing file
    # checks: 401, 400, 404 and 200 with cascade
    httpd, _, docroot = http_with_api
    assert _request(httpd, "DELETE", "/api/files/design.html")[0] == 401
    assert _request(
        httpd,
        "DELETE",
        "/api/files/design.html",
        headers={"Authorization": "Bearer wrong"},
    )[0] == 401

    status, _, body = _request(
        httpd,
        "DELETE",
        "/api/files/bad%20name.html",
        headers={"Authorization": AUTH},
    )
    assert status == 400 and json.loads(body)["error"] == "invalid_name"

    status, _, body = _request(
        httpd, "DELETE", "/api/files/missing.html", headers={"Authorization": AUTH}
    )
    assert status == 404 and json.loads(body)["error"] == "not_found"

    (docroot / "design.html").write_text("x")
    status, _, body = _request(
        httpd, "DELETE", "/api/files/design.html", headers={"Authorization": AUTH}
    )
    assert status == 200
    assert json.loads(body)["deleted"] is True
    assert not (docroot / "design.html").exists()


def test_nginx_config_renders_and_requires_password(http_with_api):
    # goal: operators can render the proxy snippet only with credentials
    # case: missing password, then authenticated request
    # checks: 401 then rendered port/body cap without a server wrapper
    httpd, cfg, _ = http_with_api
    assert _request(httpd, "GET", "/api/nginx-config")[0] == 401

    status, headers, body = _request(
        httpd, "GET", "/api/nginx-config", headers={"Authorization": AUTH}
    )
    assert status == 200
    assert "text/plain" in headers.get("Content-Type", "")
    text = body.decode("utf-8")
    assert "proxy_pass http://127.0.0.1:{}".format(cfg.port) in text
    assert "client_max_body_size {};".format(cfg.max_file_size) in text
    assert "server {" not in text