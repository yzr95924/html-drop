"""Tests for annotation session cookies and CSRF Origin checks."""
import time

import pytest

from agent_html_drop.auth_anno import (
    ANNO_COOKIE_MAX_AGE,
    ANNO_COOKIE_NAME,
    cookie_set_header,
    csrf_check,
    sign_cookie,
    verify_cookie,
)


def test_session_cookie_is_opaque_and_roundtrips():
    # goal: the browser never receives the management credential
    # case: sign then verify with the same credential
    # checks: three opaque parts, no token text, valid verification
    cookie = sign_cookie("tok-abc", max_age=60)
    parts = cookie.split("|")
    assert len(parts) == 3
    assert "tok-abc" not in cookie
    assert verify_cookie(cookie, "tok-abc") == "tok-abc"


def test_session_cookie_rejects_expiry_tampering_and_rotation():
    # goal: sessions expire and cannot survive forgery or a password change
    # case: expired, modified, other-password and malformed cookies
    # checks: verification returns None for every case
    expired = sign_cookie("tok-abc", max_age=1)
    time.sleep(1.2)
    assert verify_cookie(expired, "tok-abc") is None

    valid = sign_cookie("tok-abc")
    assert verify_cookie(valid[:-2] + "AA", "tok-abc") is None
    assert verify_cookie(valid, "new-password") is None
    assert verify_cookie("not-a-cookie", "tok-abc") is None
    assert verify_cookie("", "tok-abc") is None
    assert verify_cookie("nonce|9999999999|signature", "") is None


def test_session_cookie_requires_a_credential():
    # goal: an empty credential never produces a session
    # case: signing without a credential
    # checks: fails fast
    with pytest.raises(ValueError, match="non-empty"):
        sign_cookie("")


def test_cookie_header_switches_secure_flag():
    # goal: production cookies are HTTPS-only, demo cookies work over HTTP
    # case: default and insecure cookie headers
    # checks: HttpOnly/SameSite always present; Secure only by default
    secure = cookie_set_header("v")
    insecure = cookie_set_header("v", secure=False)
    for header in (secure, insecure):
        assert "HttpOnly" in header
        assert "SameSite=Lax" in header
    assert "Secure" in secure
    assert "Secure" not in insecure
    assert ANNO_COOKIE_NAME == "anno_session"
    assert ANNO_COOKIE_MAX_AGE == 1800


def test_csrf_origin_matrix():
    # goal: Origin validation matches the configured HTTPS/insecure mode
    # case: absent, matching, mismatched, port-only and http origins
    # checks: only the explicitly allowed combinations pass
    assert csrf_check("notes.example.com", None) is True
    assert csrf_check("notes.example.com", "https://notes.example.com") is True
    assert csrf_check("notes.example.com:443", "https://notes.example.com") is True
    assert csrf_check("notes.example.com", "https://evil.com") is False
    assert csrf_check("notes.example.com", "http://notes.example.com") is False

    assert csrf_check("localhost:8765", "http://localhost:8765") is False
    assert csrf_check(
        "localhost:8765", "http://localhost:8765", allow_insecure=True
    ) is True
    assert csrf_check(
        "localhost:8765", "http://evil.com", allow_insecure=True
    ) is False
    assert csrf_check(
        "localhost:8765", "http://localhost:9999", allow_insecure=True
    ) is False
    assert csrf_check(
        "notes.example.com", "https://notes.example.com", allow_insecure=True
    ) is True