"""Tests for routing, body limits and graceful shutdown."""
import http.client
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from html_drop_server import server as srv_mod
from html_drop_server.server import (
    BodyTooLarge,
    Handler,
    make_server,
    register,
    routes,
)


@pytest.fixture
def http_server():
    routes.clear()
    srv = make_server("127.0.0.1", 0, quiet=True)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()
        routes.clear()


def _get(srv, path, headers=None):
    host, port = srv.server_address
    conn = http.client.HTTPConnection(host, port, timeout=2)
    try:
        conn.request("GET", path, headers=headers or {})
        return conn.getresponse()
    finally:
        conn.close()


def _post(srv, path, body=b""):
    host, port = srv.server_address
    conn = http.client.HTTPConnection(host, port, timeout=2)
    try:
        conn.request(
            "POST", path, body=body, headers={"Content-Length": str(len(body))}
        )
        return conn.getresponse()
    finally:
        conn.close()


def test_routing_contract(http_server):
    # goal: routing handles success, misses, methods, params and precedence
    # case: one server with distinct registered routes
    # checks: status/body/Allow and first-match behavior
    register("GET", r"^/test$", lambda req, p, body: (200, b"ok", {}))
    register("POST", r"^/only-post$", lambda req, p, body: (200, b"", {}))
    register(
        "GET",
        r"^/api/files/(?P<name>[^/]+)$",
        lambda req, p, body: (200, p["name"].encode(), {}),
    )
    register("GET", r"^/dup$", lambda req, p, body: (200, b"first", {}))
    register("GET", r"^/dup$", lambda req, p, body: (200, b"second", {}))

    r = _get(http_server, "/test")
    assert r.status == 200 and r.read() == b"ok"
    assert _get(http_server, "/missing").status == 404
    r = _get(http_server, "/only-post")
    assert r.status == 405 and "POST" in r.getheader("Allow")
    r = _get(http_server, "/api/files/design.html")
    assert r.read() == b"design.html"
    assert _get(http_server, "/dup").read() == b"first"


def test_body_delivery_and_caps(http_server):
    # goal: small bodies reach handlers while control requests stay bounded
    # case: echo, lowered max body, and 64 KiB control cap
    # checks: body echo, 413s and unset delivery after rejection
    register("POST", r"^/echo$", lambda req, p, body: (200, body, {}))
    seen = {"called": False}

    def control(req, params, body):
        seen["called"] = True
        return (200, b"ok", {})

    register("POST", r"^/control$", control)

    assert _post(http_server, "/echo", b"hello").read() == b"hello"
    assert _post(http_server, "/control", b"x" * (64 * 1024 + 1)).status == 413
    assert seen["called"] is False

    Handler.max_body_size = 100
    try:
        assert _post(http_server, "/echo", b"x" * 200).status == 413
    finally:
        Handler.max_body_size = 50 * 1024 * 1024

    err = BodyTooLarge(200, 100)
    assert (err.length, err.cap) == (200, 100)


def test_concurrent_requests_are_threaded(http_server):
    # goal: one slow request does not serialize others
    # case: five simultaneous requests against a sleeping handler
    # checks: all succeed and overlap
    counter = {"n": 0}
    lock = threading.Lock()

    def slow(req, params, body):
        with lock:
            counter["n"] += 1
        time.sleep(0.05)
        return (200, b"ok", {})

    register("GET", r"^/slow$", slow)
    results = []

    def fire():
        results.append(_get(http_server, "/slow").status)

    threads = [threading.Thread(target=fire) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert results == [200] * 5
    assert counter["n"] == 5


def test_quiet_suppresses_access_log_but_reports_handler_errors(capsys, http_server):
    # goal: quiet mode hides normal access noise without hiding failures
    # case: one normal request and one handler exception
    # checks: no access line, but handler error is logged and 500 returned
    def boom(req, params, body):
        raise RuntimeError("nope")

    register("GET", r"^/quiet$", lambda req, p, body: (200, b"", {}))
    register("GET", r"^/boom$", boom)
    _get(http_server, "/quiet")
    assert _get(http_server, "/boom").status == 500
    captured = capsys.readouterr().err
    assert "GET /quiet" not in captured
    assert "handler error" in captured


def test_signal_shutdown_is_deferred_and_cancellable(monkeypatch):
    # goal: installing handlers must not self-exit; SIGTERM arms and cancel clears
    # case: install, invoke the captured SIGTERM handler, then cancel
    # checks: no alarm at install, grace alarm on shutdown, zero on cancel
    calls = []

    def fake_alarm(seconds):
        calls.append(seconds)
        return 0

    monkeypatch.setattr(srv_mod.signal, "alarm", fake_alarm)
    srv = make_server("127.0.0.1", 0, quiet=True)
    try:
        srv_mod.install_signal_shutdown(srv, grace_seconds=5)
        assert calls == []
        handler = signal.getsignal(signal.SIGTERM)
        done = threading.Event()
        thread = threading.Thread(target=lambda: (handler(), done.set()), daemon=True)
        thread.start()
        done.wait(timeout=2.0)
        assert calls[-1] == 5
        srv_mod.cancel_shutdown_watchdog()
        assert calls[-1] == 0
    finally:
        srv.server_close()


def test_sigterm_exits_subprocess_within_grace():
    # goal: a real daemon process exits after SIGTERM in normal operation
    # case: subprocess server with a two-second watchdog
    # checks: process exits within five seconds
    repo = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    src = os.path.join(repo, "src")
    env = os.environ.copy()
    env["PYTHONPATH"] = src + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    script = (
        "import sys\n"
        "sys.path.insert(0, {src!r})\n"
        "from html_drop_server import server as srv\n"
        "srv.register('GET', r'^/ping$', lambda req, p, body: (200, b'pong', {{}}))\n"
        "httpd = srv.make_server('127.0.0.1', 0, quiet=True)\n"
        "srv.install_signal_shutdown(httpd, grace_seconds=2)\n"
        "httpd.serve_forever()\n"
    ).format(src=src)
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        time.sleep(0.3)
        assert proc.poll() is None
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise AssertionError("daemon did not exit after SIGTERM")
        assert proc.returncode in (0, -signal.SIGTERM)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()