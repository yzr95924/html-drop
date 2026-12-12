"""Tests for the minimal nginx reverse-proxy template."""
import os

from html_drop_server import nginx_config


MAX_FILE_SIZE = 52428800


def _render(**overrides):
    kwargs = {
        "port": 8765,
        "public_base_url": "https://notes.example.com",
        "max_file_size": MAX_FILE_SIZE,
    }
    kwargs.update(overrides)
    return nginx_config.render(**kwargs)


def test_render_is_a_minimal_proxy_with_upload_cap():
    # goal: nginx only terminates TLS and proxies to the daemon
    # case: render with non-default values
    # checks: substitutions, catch-all proxy and no docroot/SSL directives
    out = _render(
        port=9999,
        public_base_url="https://my.example.com",
        max_file_size=1234567,
    )
    assert "9999" in out
    assert "https://my.example.com" in out
    assert "client_max_body_size 1234567;" in out
    assert "location /" in out
    assert "127.0.0.1:9999" in out
    assert "/mcp" not in out
    assert "alias" not in out
    assert "ssl_certificate" not in out
    assert "proxy_cookie_path" not in out
    for marker in ("{{PORT}}", "{{PUBLIC_BASE_URL}}", "{{MAX_FILE_SIZE}}"):
        assert marker not in out


def test_render_limits_auth_and_annotation_writes():
    # goal: password and annotation write paths are rate-limited at the edge
    # case: rendered auth and annotation locations
    # checks: shared auth zone and both locations are present
    out = _render()
    assert "limit_req_zone" in out
    assert "rate=10r/s" in out
    auth_block = out.split("location = /api/auth", 1)[1].split("}", 1)[0]
    assert "limit_req zone=auth" in auth_block
    assert "location ~ ^/api/files/[^/]+/annotations" in out


def test_render_to_writes_private_file_atomically(tmp_path):
    # goal: generated snippets are private and safe to install
    # case: nested output path
    # checks: parent dirs, rendered content, mode 0600 and no tmp file
    out_path = str(tmp_path / "deep" / "nested" / "nginx.conf.example")
    nginx_config.render_to(
        out_path,
        port=9000,
        public_base_url="https://x.example.com",
        max_file_size=MAX_FILE_SIZE,
    )
    assert os.path.isfile(out_path)
    text = open(out_path).read()
    assert "9000" in text
    assert "{{PORT}}" not in text
    assert os.stat(out_path).st_mode & 0o777 == 0o600
    assert not os.path.exists(out_path + ".tmp")