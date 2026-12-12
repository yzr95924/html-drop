"""Annotations stored as `<name>.meta` sidecar JSON files."""
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, List


# 10 time chars + 16 random chars; excludes I/L/O/U for OCR friendliness.
_ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LEN_TIME = 10
_ULID_LEN_RANDOM = 16

_META_VERSION = 1

# Never derive this from the password: public annotations would become an
# offline password-guessing oracle.
ANNO_AUTHOR = "owner"


class AnnotationStorageError(Exception):
    """The sidecar cannot be read, parsed or written safely."""


def ulid_new() -> str:
    """Return a fresh 26-char ULID-ish id, lexicographically sortable by time."""
    now_ms = int(time.time() * 1000)
    time_part = ""
    for _ in range(_ULID_LEN_TIME):
        time_part = _ULID_ALPHABET[now_ms % 32] + time_part
        now_ms //= 32
    rand_bytes = secrets.token_bytes(16)
    rand_part = "".join(_ULID_ALPHABET[b % 32] for b in rand_bytes)
    return time_part + rand_part


def _normalize_legacy_authors(doc: Dict[str, Any]) -> None:
    """Map password-derived legacy authors to the fixed owner label."""
    for entry in doc["annotations"]:
        if not isinstance(entry, dict):
            continue
        author = entry.get("author")
        if isinstance(author, str) and author.startswith("tk_"):
            entry["author"] = ANNO_AUTHOR


_WS_RE = re.compile(r"\s+")


def normalize_quote(s: str) -> str:
    """Collapse whitespace so iframe text matching survives re-rendering."""
    return _WS_RE.sub(" ", s).strip()


def _empty_doc() -> Dict[str, Any]:
    return {"version": _META_VERSION, "annotations": []}


def load(docroot: Path, name: str) -> Dict[str, Any]:
    """Read a sidecar; a malformed file raises so writes cannot erase it."""
    p = docroot / (name + ".meta")
    try:
        raw = p.read_text(encoding="utf-8")
        data = json.loads(raw)
    except FileNotFoundError:
        return _empty_doc()
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AnnotationStorageError(
            "cannot read annotation sidecar {!r}: {}".format(p.name, exc)
        ) from exc
    if not isinstance(data, dict):
        raise AnnotationStorageError(
            "annotation sidecar {!r} is not a JSON object".format(p.name)
        )
    if "annotations" not in data or not isinstance(data["annotations"], list):
        raise AnnotationStorageError(
            "annotation sidecar {!r} has no annotations list".format(p.name)
        )
    if "version" not in data:
        data["version"] = _META_VERSION
    _normalize_legacy_authors(data)
    return data


def save(docroot: Path, name: str, doc: Dict[str, Any]) -> None:
    """Atomic write of doc to `<name>.meta`."""
    p = docroot / (name + ".meta")
    tmp = p.with_name(p.name + ".tmp")
    payload = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
    try:
        with open(tmp, "wb") as f:
            f.write(payload)
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    except BaseException as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        if isinstance(exc, OSError):
            raise AnnotationStorageError(
                "cannot write annotation sidecar {!r}: {}".format(p.name, exc)
            ) from exc
        raise


_MAX_QUOTE_LEN = 200
_MAX_COMMENT_LEN = 2000


def add(
    docroot: Path,
    name: str,
    quote: str,
    comment: str,
    *,
    max_quote_len: int = _MAX_QUOTE_LEN,
    max_comment_len: int = _MAX_COMMENT_LEN,
) -> Dict[str, Any]:
    """Append a new annotation. Atomic write of `<name>.meta`."""
    if not isinstance(quote, str) or not isinstance(comment, str):
        raise TypeError("quote and comment must be strings")
    if len(comment) > max_comment_len:
        raise ValueError(
            "comment length {} exceeds max {}".format(len(comment), max_comment_len)
        )
    if not isinstance(name, str) or not name:
        raise ValueError("name must be a non-empty string")

    # Truncate quote silently (caps iframe match ambiguity).
    q = quote[:max_quote_len]
    entry = {
        "id": ulid_new(),
        "quote": q,
        "comment": comment,
        "author": ANNO_AUTHOR,
        "ts": int(time.time()),
    }
    doc = load(docroot, name)
    doc["annotations"].append(entry)
    save(docroot, name, doc)
    return entry


def list_for(docroot: Path, name: str) -> List[Dict[str, Any]]:
    """Return all annotations for `<name>`, oldest first."""
    return list(load(docroot, name)["annotations"])


def count(docroot: Path, name: str) -> int:
    """Number of annotations for `<name>` (0 if no meta file)."""
    return len(load(docroot, name)["annotations"])


def delete(docroot: Path, name: str, id: str) -> bool:  # noqa: A002
    doc = load(docroot, name)
    remaining = [entry for entry in doc["annotations"] if entry.get("id") != id]
    if len(remaining) == len(doc["annotations"]):
        return False
    doc["annotations"] = remaining
    save(docroot, name, doc)
    return True


def delete_all_for(docroot: Path, name: str) -> bool:
    """Delete the sidecar; missing is False, failure raises."""
    p = docroot / (name + ".meta")
    try:
        p.unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise AnnotationStorageError(
            "cannot remove annotation sidecar {!r}: {}".format(p.name, exc)
        ) from exc
    return True
