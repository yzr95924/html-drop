"""End-to-end tests for client/html-drop-client.py against a live daemon.

The client is a standalone script (no package import), so each case runs
it in a subprocess with only HTML_DROP_SERVER_URL /
HTML_DROP_PASSWORD in the environment — the same way an agent host
invokes it.
"""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from html_drop_server import api as api_mod
from html_drop_server import server as srv
from html_drop_server.config import Config
from html_drop_server.storage import annotations as anno_store


CLIENT = Path(__file__).resolve().parents[1] / "client" / "html-drop-client.py"
PASSWORD = "client-test-password"
PUBLIC_BASE = "https://notes.example.com"


@pytest.fixture
def live_server(tmp_path):
    docroot = tmp_path / "docroot"
    docroot.mkdir()
    cfg = Config(
        docroot=str(docroot),
        public_base_url=PUBLIC_BASE,
        port=8765,
        max_file_size=8 * 1024 * 1024,
        password=PASSWORD,
    )
    srv.routes.clear()
    api_mod.register_routes(cfg)
    httpd = srv.make_server("127.0.0.1", 0, quiet=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    host, port = httpd.server_address
    try:
        yield "http://{}:{}".format(host, port), docroot
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.routes.clear()


def _run(base_url, *args, password=PASSWORD):
    env = dict(os.environ)
    if base_url is None:
        env.pop("HTML_DROP_SERVER_URL", None)
    else:
        env["HTML_DROP_SERVER_URL"] = base_url
    if password is None:
        env.pop("HTML_DROP_PASSWORD", None)
    else:
        env["HTML_DROP_PASSWORD"] = password
    return subprocess.run(
        [sys.executable, str(CLIENT), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )


def test_push_uploads_and_prints_url(live_server, tmp_path):
    # goal: the push command uploads bytes and prints the public URL
    # case: one small HTML file over the default (overwrite) path
    # checks: exit 0, stdout is the URL, bytes match on disk
    base, docroot = live_server
    body = "<html><body>hello</body></html>"
    source = tmp_path / "design.html"
    source.write_text(body, encoding="utf-8")

    result = _run(base, "push", str(source))

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == PUBLIC_BASE + "/files/design.html"
    assert (docroot / "design.html").read_text(encoding="utf-8") == body


def test_push_overwrites_by_default(live_server, tmp_path):
    # goal: re-pushing the same name replaces the file without a flag
    # case: existing design.html, push a new body
    # checks: exit 0, on-disk content is the new body
    base, docroot = live_server
    (docroot / "design.html").write_text("old", encoding="utf-8")
    source = tmp_path / "design.html"
    source.write_text("new", encoding="utf-8")

    result = _run(base, "push", str(source))

    assert result.returncode == 0, result.stderr
    assert (docroot / "design.html").read_text(encoding="utf-8") == "new"


def test_push_no_clobber_conflict(live_server, tmp_path):
    # goal: --no-clobber turns an existing name into a clean failure
    # case: same name already on the server, push with --no-clobber
    # checks: exit 1, stderr mentions conflict, existing content untouched
    base, docroot = live_server
    (docroot / "design.html").write_text("old", encoding="utf-8")
    source = tmp_path / "design.html"
    source.write_text("new", encoding="utf-8")

    result = _run(base, "push", str(source), "--no-clobber")

    assert result.returncode == 1
    assert "conflict" in result.stderr
    assert (docroot / "design.html").read_text(encoding="utf-8") == "old"


def test_push_missing_file_is_usage_error(live_server, tmp_path):
    # goal: a missing local file fails before any request is made
    # case: push a path that does not exist
    # checks: exit 2, stderr says no such file
    base, _ = live_server
    result = _run(base, "push", str(tmp_path / "nope.html"))
    assert result.returncode == 2
    assert "no such file" in result.stderr


def test_push_invalid_basename_hints_name_flag(live_server, tmp_path):
    # goal: server-side invalid_name is surfaced with a usable hint
    # case: basename contains a space ("my design.html")
    # checks: exit 1, stderr points at --name
    base, _ = live_server
    source = tmp_path / "my design.html"
    source.write_text("<html></html>", encoding="utf-8")

    result = _run(base, "push", str(source))

    assert result.returncode == 1
    assert "invalid_name" in result.stderr
    assert "--name" in result.stderr


def test_push_missing_url_env_is_usage_error(tmp_path):
    # goal: the client refuses to run without its server origin
    # case: HTML_DROP_SERVER_URL unset
    # checks: exit 2, stderr names the variable
    source = tmp_path / "x.html"
    source.write_text("<html></html>", encoding="utf-8")
    result = _run(None, "push", str(source))
    assert result.returncode == 2
    assert "HTML_DROP_SERVER_URL" in result.stderr


def test_all_commands_require_password(live_server, tmp_path):
    # goal: every html-drop-client command uses the management password
    # case: HTML_DROP_PASSWORD unset for reads and writes
    # checks: all commands exit 2 and name the variable
    base, _ = live_server
    source = tmp_path / "x.html"
    source.write_text("<html></html>", encoding="utf-8")
    commands = [
        ("push", str(source)),
        ("ls",),
        ("url", "design.html"),
        ("rm", "design.html"),
        ("annotations", "design.html"),
        ("annotation-rm", "design.html", "missing-id"),
    ]
    for command in commands:
        result = _run(base, *command, password=None)
        assert result.returncode == 2, (command, result.stderr)
        assert "HTML_DROP_PASSWORD" in result.stderr, command


def test_push_wrong_password_exits_nonzero(live_server, tmp_path):
    # goal: a rejected password is a request failure, not a usage error
    # case: push with a wrong password
    # checks: exit 1, stderr says unauthorized
    base, _ = live_server
    source = tmp_path / "x.html"
    source.write_text("<html></html>", encoding="utf-8")
    result = _run(base, "push", str(source), password="wrong")
    assert result.returncode == 1
    assert "unauthorized" in result.stderr


def test_push_large_file_streams(live_server, tmp_path):
    # goal: multi-chunk uploads round-trip intact
    # case: a 2 MiB body (fixture cap is 8 MiB)
    # checks: exit 0, on-disk size matches
    base, docroot = live_server
    body = b"<html>" + b"x" * (2 * 1024 * 1024) + b"</html>"
    source = tmp_path / "big.html"
    source.write_bytes(body)

    result = _run(base, "push", str(source))

    assert result.returncode == 0, result.stderr
    assert (docroot / "big.html").stat().st_size == len(body)


def test_ls_json_lists_files(live_server):
    # goal: ls --json returns the server's file list
    # case: one file in the docroot
    # checks: exit 0, JSON entry carries name + URL
    base, docroot = live_server
    (docroot / "design.html").write_text("<title>D</title>", encoding="utf-8")

    result = _run(base, "ls", "--json")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["files"][0]["name"] == "design.html"
    assert payload["files"][0]["url"] == PUBLIC_BASE + "/files/design.html"


def test_rm_deletes_file(live_server):
    # goal: rm removes the named file
    # case: delete an existing design.html
    # checks: exit 0, file gone
    base, docroot = live_server
    (docroot / "design.html").write_text("x", encoding="utf-8")

    result = _run(base, "rm", "design.html")

    assert result.returncode == 0, result.stderr
    assert not (docroot / "design.html").exists()


def test_url_uses_server_public_base_url(live_server):
    # goal: url works without the file existing (health carries the origin)
    # case: ask for a name that is not uploaded yet
    # checks: exit 0, prints public_base_url + /files/<name>
    base, _ = live_server
    result = _run(base, "url", "not-yet.html")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == PUBLIC_BASE + "/files/not-yet.html"


def test_annotations_list_and_delete(live_server):
    # goal: the agent can list and delete annotations over HTTP
    # case: one annotation authored through a browser session, then annotation-rm
    # checks: list sees it, delete succeeds, store is empty
    base, docroot = live_server
    (docroot / "design.html").write_text("<html></html>", encoding="utf-8")
    entry = anno_store.add(docroot, "design.html", "q", "c")

    listed = _run(base, "annotations", "design.html", "--json")

    assert listed.returncode == 0, listed.stderr
    payload = json.loads(listed.stdout)
    assert payload["annotations"][0]["id"] == entry["id"]

    deleted = _run(base, "annotation-rm", "design.html", entry["id"])

    assert deleted.returncode == 0, deleted.stderr
    assert anno_store.count(docroot, "design.html") == 0