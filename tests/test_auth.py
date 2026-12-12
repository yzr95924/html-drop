"""Tests for token comparison and redaction."""
from agent_html_drop.auth import check_bearer, redact_token


TOKEN = "x" * 64


def test_check_bearer_accepts_valid_headers():
    # goal: valid Bearer headers are accepted case-insensitively
    # case: canonical and mixed-case schemes
    # checks: each form succeeds
    assert check_bearer("Bearer " + TOKEN, TOKEN) is True
    assert check_bearer("bearer " + TOKEN, TOKEN) is True
    assert check_bearer("BeArEr " + TOKEN, TOKEN) is True


def test_check_bearer_rejects_invalid_headers():
    # goal: malformed or mismatched credentials fail closed
    # case: missing/wrong scheme, wrong token, missing expected or header token
    # checks: every invalid form returns False
    invalid = [
        (None, TOKEN),
        ("", TOKEN),
        ("Basic " + TOKEN, TOKEN),
        ("Bearer " + "y" * 64, TOKEN),
        ("Bearer " + TOKEN, None),
        ("Bearer " + TOKEN, ""),
        ("Bearer ", TOKEN),
        ("not even close", TOKEN),
        ("Bearer  " + TOKEN + " extra", TOKEN),
    ]
    for header, expected in invalid:
        assert check_bearer(header, expected) is False


def test_redact_token_preserves_useful_shape_without_leaking():
    # goal: diagnostics can identify a token without exposing it
    # case: normal, short, empty and boundary-length tokens
    # checks: only masked output is returned
    assert redact_token(TOKEN) == "xxxx****xxxx"
    assert redact_token("abcdefghi") == "abcd****fghi"
    assert redact_token("short") == "****"
    assert redact_token("12345678") == "****"
    assert redact_token("") == "<none>"
    assert redact_token(None) == "<none>"
    assert TOKEN not in redact_token(TOKEN)