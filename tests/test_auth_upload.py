"""Tests for agent_html_drop.auth_upload — presigned upload capability sign/verify.

Pure unit tests (no config / no HTTP): the capability is a stateless HMAC token
mirroring auth_anno's cookie, so it's exercised directly rather than through
the PUT handler. The HTTP-layer behavior is covered in test_files_route.py.
"""
import base64

from agent_html_drop import auth_upload


TOK = "test-secret-token"


def test_upload_ttl_constant():
    assert auth_upload.UPLOAD_TTL_SECONDS == 120


def test_mint_format_is_b64_dot_sig():
    cap = auth_upload.mint_upload_capability(TOK, "design.html")
    assert cap.count(".") == 1
    b64, sig = cap.split(".")
    assert b64 and sig
    # b64 half is URL-safe (no padding, no chars outside the urlsafe alphabet).
    assert "=" not in b64
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
    assert set(b64) <= allowed
    # sig half is hex.
    assert set(sig) <= set("0123456789abcdef")


def test_roundtrip_verifies():
    cap = auth_upload.mint_upload_capability(TOK, "design.html")
    assert auth_upload.verify_upload_capability(TOK, "design.html", cap) is True


def test_verify_expired_returns_false():
    cap = auth_upload.mint_upload_capability(TOK, "a.html", ttl=-10)
    assert auth_upload.verify_upload_capability(TOK, "a.html", cap) is False


def test_verify_wrong_name_returns_false():
    cap = auth_upload.mint_upload_capability(TOK, "a.html")
    assert auth_upload.verify_upload_capability(TOK, "b.html", cap) is False


def test_verify_wrong_token_returns_false():
    cap = auth_upload.mint_upload_capability(TOK, "a.html")
    assert auth_upload.verify_upload_capability("other-token", "a.html", cap) is False


def test_verify_tampered_sig_returns_false():
    cap = auth_upload.mint_upload_capability(TOK, "a.html")
    b64, _, sig = cap.rpartition(".")
    tampered = b64 + "." + ("0" * len(sig))
    assert auth_upload.verify_upload_capability(TOK, "a.html", tampered) is False


def test_verify_missing_or_garbage_returns_false():
    assert auth_upload.verify_upload_capability(TOK, "a.html", None) is False
    assert auth_upload.verify_upload_capability(TOK, "a.html", "") is False
    assert auth_upload.verify_upload_capability(TOK, "a.html", "garbage") is False


def test_verify_no_dot_returns_false():
    assert auth_upload.verify_upload_capability(TOK, "a.html", "nodothere") is False


def test_verify_empty_halves_return_false():
    assert auth_upload.verify_upload_capability(TOK, "a.html", ".sig") is False
    assert auth_upload.verify_upload_capability(TOK, "a.html", "b64.") is False


def test_verify_malformed_b64_returns_false():
    # "_w" is b64 of the single byte 0xff — valid b64, but decodes to bytes
    # that aren't UTF-8 → UnicodeDecodeError → False. (Attacker-craftable
    # without the token, unlike a signature forgery.) b64decode with invalid
    # alphabet chars would be lenient (discard) and fall through to the
    # no-"|" check instead; this targets the decode-exception branch.
    assert auth_upload.verify_upload_capability(TOK, "a.html", "_w.sig") is False


def test_verify_non_integer_expiry_returns_false():
    # A correctly-signed payload whose expiry field isn't an int must be
    # rejected, not crash. Reachable only by a token-holder abusing the
    # internals (mint always emits an int), so we forge via the module's own
    # signer to exercise verify's defensive int() guard.
    payload = "a.html|notanint"
    b64 = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    sig = auth_upload._sign(auth_upload._secret(TOK), payload)
    cap = "{}.{}".format(b64, sig)
    assert auth_upload.verify_upload_capability(TOK, "a.html", cap) is False


def test_verify_payload_without_pipe_returns_false():
    # Valid b64 that decodes to a string with no "|" → rejected before sig check.
    b64 = base64.urlsafe_b64encode(b"nopipe").decode().rstrip("=")
    assert auth_upload.verify_upload_capability(TOK, "a.html", b64 + ".deadbeef") is False


def test_mint_with_empty_token_raises():
    import pytest
    with pytest.raises(ValueError):
        auth_upload.mint_upload_capability("", "a.html")


def test_verify_empty_token_returns_false():
    cap = auth_upload.mint_upload_capability(TOK, "a.html")
    assert auth_upload.verify_upload_capability("", "a.html", cap) is False
