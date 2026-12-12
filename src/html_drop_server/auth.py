"""Bearer password check.

Pure logic. The HTTP layer extracts the ``Authorization`` header and hands
the raw value to ``check_bearer``. Constant-time comparison (via
``hmac.compare_digest``) blocks trivial timing-based password guessing.
"""
import hmac
from typing import Optional


_BEARER_PREFIX = "bearer"


def check_bearer(auth_header: Optional[str], expected_password: Optional[str]) -> bool:
    """Return True iff ``auth_header`` carries exactly ``expected_password``.

    Returns False on missing header, wrong scheme, malformed value, or a
    mismatched password.
    """
    if not expected_password:
        return False
    if not auth_header:
        return False
    parts = auth_header.split(" ", 1)
    if len(parts) != 2:
        return False
    if parts[0].lower() != _BEARER_PREFIX:
        return False
    return hmac.compare_digest(parts[1], expected_password)