"""Short-lived upload capabilities for the token-less PUT side-channel.

Some AI agents' shell policies block commands that carry known secrets or an
``Authorization`` header — so the agent cannot run the ``curl -H
"Authorization: Bearer ..." PUT /files/<name>`` step of the large-HTML
side-channel (see ``MEMORY/mcp-upload-large-html-passthrough.md``). The MCP
channel itself is unaffected because the token rides the transport.

This module implements the S3 presigned-URL escape hatch: the agent calls the
already-authenticated MCP tool ``prepare_upload(name)``, which mints a
short-lived, name-scoped, HMAC-signed capability. The agent then PUTs with that
capability in the **URL query** (``?upload=<cap>``) — no ``Authorization``
header, and the master token never appears in any command.

The pattern mirrors ``auth_anno`` (HMAC signing with the bearer token as the
secret) but uses a distinct domain-separation tag (``upload-cap-v1``) so an
annotation session cookie can never be replayed as an upload capability, and the
token is passed **explicitly** rather than re-loaded from config on every call.

Stateless by design: there is no server-side consumed-set, so single-use is NOT
enforced. A captured capability only lets an attacker overwrite the single named
public file within its TTL — acceptable under the single-user, public-docroot
trust model. Add a consumed-set later if that trade-off ever stops holding.
"""
import base64
import hashlib
import hmac
import time
from typing import Optional


# How long a minted capability is accepted (seconds). Short on purpose: the
# agent uses it immediately after minting, so 2 minutes is generous while
# keeping the replay window tiny.
UPLOAD_TTL_SECONDS = 120

_DOMAIN = b"upload-cap-v1"


def _secret(token: str) -> bytes:
    """Derive the HMAC key from the configured bearer token.

    Domain-separated from ``auth_anno`` (which uses ``anno-cookie-v1``) so the
    two credential streams can't cross-authenticate.
    """
    return hashlib.sha256(_DOMAIN + b"|" + token.encode("utf-8")).digest()


def _sign(secret: bytes, payload: str) -> str:
    return hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def mint_upload_capability(
    token: str, name: str, ttl: int = UPLOAD_TTL_SECONDS
) -> str:
    """Return a capability string authorizing a PUT to ``name`` for ``ttl`` s.

    Format: ``<b64url(name|exp)>.<hex sig>`` — both halves are URL-safe and
    contain no ``.``, so the two parts split cleanly on the first dot.
    The signature is computed over the *decoded* payload so verification can
    recompute it from the round-tripped ``name|exp`` without ambiguity.
    """
    if not token:
        raise ValueError("token must be configured to mint an upload capability")
    expires = int(time.time()) + int(ttl)
    payload = "{}|{}".format(name, expires)
    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    sig = _sign(_secret(token), payload)
    return "{}.{}".format(b64, sig)


def verify_upload_capability(
    token: str, expected_name: str, presented: Optional[str]
) -> bool:
    """True iff ``presented`` is a valid, unexpired capability for ``expected_name``.

    Returns False (never raises) on missing/malformed/expired/tampered input or a
    name mismatch. Comparison of the signature is constant-time.
    """
    if not token or not presented:
        return False
    if "." not in presented:
        return False
    b64, _, sig = presented.rpartition(".")
    if not b64 or not sig:
        return False
    # Recreate the exact padding urlsafe_b64decode wants.
    padding = "=" * (-len(b64) % 4)
    try:
        raw = base64.urlsafe_b64decode(b64 + padding).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return False
    if "|" not in raw:
        return False
    name, _, expires_s = raw.rpartition("|")
    expected_sig = _sign(_secret(token), raw)
    if not hmac.compare_digest(sig, expected_sig):
        return False
    try:
        expires = int(expires_s)
    except ValueError:
        return False
    if name != expected_name:
        return False
    if expires <= int(time.time()):
        return False
    return True
