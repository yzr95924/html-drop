"""Tests for Bearer password comparison."""
from html_drop_server.auth import check_bearer


PASSWORD = "x" * 64


def test_check_bearer_accepts_valid_headers():
    # goal: valid Bearer headers are accepted case-insensitively
    # case: canonical and mixed-case schemes
    # checks: each form succeeds
    assert check_bearer("Bearer " + PASSWORD, PASSWORD) is True
    assert check_bearer("bearer " + PASSWORD, PASSWORD) is True
    assert check_bearer("BeArEr " + PASSWORD, PASSWORD) is True


def test_check_bearer_rejects_invalid_headers():
    # goal: malformed or mismatched passwords fail closed
    # case: missing/wrong scheme, wrong password, missing expected or header value
    # checks: every invalid form returns False
    invalid = [
        (None, PASSWORD),
        ("", PASSWORD),
        ("Basic " + PASSWORD, PASSWORD),
        ("Bearer " + "y" * 64, PASSWORD),
        ("Bearer " + PASSWORD, None),
        ("Bearer " + PASSWORD, ""),
        ("Bearer ", PASSWORD),
        ("not even close", PASSWORD),
        ("Bearer  " + PASSWORD + " extra", PASSWORD),
    ]
    for header, expected in invalid:
        assert check_bearer(header, expected) is False