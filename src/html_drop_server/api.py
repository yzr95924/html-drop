"""JSON API and public-file routes."""
import json
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any, Dict, Tuple
from urllib.parse import parse_qs, urlparse

from html_drop_server import nginx_config as nginx_mod
from html_drop_server import server as srv
from html_drop_server import _legacy_storage as storage
from html_drop_server.auth import check_bearer
from html_drop_server.auth_anno import (
    ANNO_COOKIE_NAME,
    cookie_set_header,
    csrf_check,
    sign_cookie,
    verify_cookie,
)
from html_drop_server.config import Config
from html_drop_server.storage import annotations as anno_store

from ._version import VERSION


JSON = {"Content-Type": "application/json"}
JSON_NO_STORE = {"Content-Type": "application/json", "Cache-Control": "no-store"}
TEXT = {"Content-Type": "text/plain; charset=utf-8"}

# Uniform 404 for the public /files/<name> route — missing / invalid name /
# traversal all look the same to avoid leaking which names are valid.
_NOT_FOUND = (404, b"not found\n", TEXT)


def _unauthorized() -> Tuple[int, bytes, Dict[str, str]]:
    return (
        401,
        b'{"error":"unauthorized"}',
        JSON,
    )


def _require_password(req, cfg: Config):
    """Return None on success, or an error response tuple."""
    if not check_bearer(req.headers.get("Authorization"), cfg.password):
        return _unauthorized()
    return None


def _storage_error(exc: storage.StorageError):
    status, code = storage.http_status(exc)
    return (status, _err(code, str(exc)), JSON)


def _anno_storage_error(exc: anno_store.AnnotationStorageError):
    return (500, _err("annotation_storage_error", str(exc)), JSON)


def _err(code: str, msg: str) -> bytes:
    return json.dumps({"error": code, "message": msg}).encode("utf-8")


def _file_info_payload(
    f: storage.FileInfo, public_base_url: str, docroot: Path
) -> Dict[str, Any]:
    return {
        "name": f.name,
        "size": f.size,
        "mtime": f.mtime,
        "url": public_base_url.rstrip("/") + "/files/" + f.name,
        "title": f.title,
        "annotation_count": anno_store.count(docroot, f.name),
    }


def _validate_anno_name(name: str) -> bool:
    try:
        storage.validate_name(name)
        return True
    except storage.InvalidName:
        return False


def _has_anno_session(req, cfg: Config) -> bool:
    cookie_header = req.headers.get("Cookie")
    if not cookie_header:
        return False
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header)
    except Exception:
        return False
    morsel = cookie.get(ANNO_COOKIE_NAME)
    return bool(morsel and verify_cookie(morsel.value, cfg.password))


def _parse_json_object(body: bytes):
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, (400, _err("invalid_body", "body must be JSON"), JSON)
    if not isinstance(payload, dict):
        return None, (400, _err("invalid_args", "body must be a JSON object"), JSON)
    return payload, None


def _anno_write_error(req, cfg: Config):
    if not _has_anno_session(req, cfg):
        return (401, _err("unauthorized", "no valid anno session"), JSON)
    if not csrf_check(
        req.headers.get("Host", ""),
        req.headers.get("Origin"),
        allow_insecure=cfg.allow_insecure_annotations,
    ):
        return (403, _err("csrf", "origin mismatch"), JSON)
    return None


def _make_get_annotations(cfg: Config):
    def handler(req, params, body):
        docroot = Path(cfg.docroot)
        name = params.get("name", "")
        if not _validate_anno_name(name):
            return (400, _err("invalid_name", "name failed validation"), JSON)
        try:
            entries = anno_store.list_for(docroot, name)
        except anno_store.AnnotationStorageError as exc:
            return _anno_storage_error(exc)
        return (
            200,
            json.dumps({
                "name": name,
                "annotations": entries,
            }, ensure_ascii=False).encode("utf-8"),
            JSON,
        )
    return handler


def _make_post_annotation(cfg: Config):
    def handler(req, params, body):
        err = _anno_write_error(req, cfg)
        if err:
            return err
        name = params.get("name", "")
        if not _validate_anno_name(name):
            return (400, _err("invalid_name", "name failed validation"), JSON)
        payload, err = _parse_json_object(body)
        if err:
            return err
        quote = payload.get("quote")
        comment = payload.get("comment")
        if not isinstance(quote, str) or not isinstance(comment, str):
            return (400, _err("invalid_args", "quote and comment must be strings"), JSON)
        try:
            entry = anno_store.add(Path(cfg.docroot), name, quote, comment)
        except (ValueError, TypeError) as exc:
            return (400, _err("invalid_args", str(exc)), JSON)
        except anno_store.AnnotationStorageError as exc:
            return _anno_storage_error(exc)
        return (201, json.dumps(entry, ensure_ascii=False).encode("utf-8"), JSON)
    return handler


def _make_patch_annotation(cfg: Config):
    def handler(req, params, body):
        err = _anno_write_error(req, cfg)
        if err:
            return err
        name = params.get("name", "")
        id_ = params.get("id", "")
        if not _validate_anno_name(name):
            return (400, _err("invalid_name", "name failed validation"), JSON)
        docroot = Path(cfg.docroot)
        try:
            doc = anno_store.load(docroot, name)
            existing = next(
                (entry for entry in doc["annotations"] if entry.get("id") == id_),
                None,
            )
        except anno_store.AnnotationStorageError as exc:
            return _anno_storage_error(exc)
        if existing is None:
            return (404, _err("not_found", "annotation not found"), JSON)
        payload, err = _parse_json_object(body)
        if err:
            return err
        comment = payload.get("comment")
        if not isinstance(comment, str):
            return (400, _err("invalid_args", "comment must be a string"), JSON)
        existing["comment"] = comment[:2000]
        try:
            anno_store.save(docroot, name, doc)
        except anno_store.AnnotationStorageError as exc:
            return _anno_storage_error(exc)
        return (200, json.dumps(existing, ensure_ascii=False).encode("utf-8"), JSON)
    return handler


def _make_delete_annotation(cfg: Config):
    def handler(req, params, body):
        name = params.get("name", "")
        id_ = params.get("id", "")
        if not _validate_anno_name(name):
            return (400, _err("invalid_name", "name failed validation"), JSON)
        docroot = Path(cfg.docroot)
        authorized = check_bearer(req.headers.get("Authorization"), cfg.password)
        if not authorized:
            err = _anno_write_error(req, cfg)
            if err:
                return err
        try:
            ok = anno_store.delete(docroot, name, id_)
        except anno_store.AnnotationStorageError as exc:
            return _anno_storage_error(exc)
        if not ok:
            return (404, _err("not_found", "annotation not found"), JSON)
        return (200, json.dumps({"deleted": True}).encode("utf-8"), JSON)
    return handler


def _make_list_files(cfg: Config):
    def handler(req, params, body):
        docroot = Path(cfg.docroot)
        try:
            files = storage.list_files(docroot)
            payload = {
                "files": [
                    _file_info_payload(f, cfg.public_base_url, docroot)
                    for f in files
                ]
            }
        except storage.StorageError as exc:
            return _storage_error(exc)
        except anno_store.AnnotationStorageError as exc:
            return _anno_storage_error(exc)
        return (200, json.dumps(payload).encode("utf-8"), JSON)
    return handler


def _make_auth(cfg: Config):
    max_age = cfg.anno_session_max_age

    def handler(req, params, body):
        if not check_bearer(req.headers.get("Authorization"), cfg.password):
            return _unauthorized()
        cookie_value = sign_cookie(cfg.password, max_age=max_age)
        return (
            204,
            b"",
            {
                "Set-Cookie": cookie_set_header(
                    cookie_value,
                    max_age,
                    secure=not cfg.allow_insecure_annotations,
                ),
                "Cache-Control": "no-store",
            },
        )
    return handler


def _make_auth_status(cfg: Config):
    """GET /api/auth — 204 when the HttpOnly session cookie is still valid."""

    def handler(req, params, body):
        if _has_anno_session(req, cfg):
            return (204, b"", {"Cache-Control": "no-store"})
        return (401, _err("unauthorized", "no valid anno session"), JSON_NO_STORE)
    return handler


def _make_logout(cfg: Config):
    """DELETE /api/auth — clear the session cookie (same-origin only)."""

    def handler(req, params, body):
        if not csrf_check(
            req.headers.get("Host", ""),
            req.headers.get("Origin"),
            allow_insecure=cfg.allow_insecure_annotations,
        ):
            return (403, _err("csrf", "origin mismatch"), JSON)
        return (
            204,
            b"",
            {
                "Set-Cookie": cookie_set_header(
                    "",
                    0,
                    secure=not cfg.allow_insecure_annotations,
                ),
                "Cache-Control": "no-store",
            },
        )
    return handler


def _make_delete_file(cfg: Config):
    def handler(req, params, body):
        auth_error = _require_password(req, cfg)
        if auth_error is not None:
            err = _anno_write_error(req, cfg)
            if err:
                return err
        name = params.get("name", "")
        docroot = Path(cfg.docroot)
        try:
            deleted = storage.delete(docroot, name)
        except storage.StorageError as exc:
            return _storage_error(exc)
        if not deleted:
            return (404, _err("not_found", "file does not exist: {}".format(name)), JSON)
        # The HTML is already gone if this fails, so report the partial state.
        try:
            anno_store.delete_all_for(docroot, name)
        except anno_store.AnnotationStorageError as exc:
            return (
                500,
                _err(
                    "annotation_cleanup_failed",
                    "file deleted but annotations remain: {}".format(exc),
                ),
                JSON,
            )
        return (200, json.dumps({"deleted": True}).encode("utf-8"), JSON)
    return handler


def _make_nginx_config(cfg: Config):
    def handler(req, params, body):
        err = _require_password(req, cfg)
        if err:
            return err
        text = nginx_mod.render(
            port=cfg.port,
            public_base_url=cfg.public_base_url,
            max_file_size=cfg.max_file_size,
        )
        return (200, text.encode("utf-8"), TEXT)
    return handler


def _make_health(cfg: Config):
    """Public liveness probe; also exposes the URL prefix to the CLI."""
    def handler(req, params, body):
        payload = {
            "status": "ok",
            "version": VERSION,
            "public_base_url": cfg.public_base_url,
        }
        return (200, json.dumps(payload).encode("utf-8"), JSON)
    return handler


_ANNO_VIEWER_TAG = '<script src="/anno-viewer.js" defer></script>'


def _inject_viewer(html: str) -> str:
    """Insert the public annotation-viewer <script> once, as late as the
    document allows (``</body>`` → ``</html>`` → append). Idempotent — a
    page that already references the viewer is returned unchanged."""
    if "anno-viewer.js" in html:
        return html
    lowered = html.lower()
    idx = lowered.find("</body>")
    if idx < 0:
        idx = lowered.find("</html>")
    if idx < 0:
        return html + _ANNO_VIEWER_TAG
    return html[:idx] + _ANNO_VIEWER_TAG + html[idx:]


def _make_get_file(cfg: Config):
    """Public streaming HTML route with a uniform 404 for bad paths."""
    docroot = Path(cfg.docroot)

    def handler(req, params, body):
        name = params.get("name", "")
        try:
            storage.validate_name(name)
        except storage.InvalidName:
            return _NOT_FOUND
        base = docroot.resolve()
        try:
            target = (docroot / name).resolve()
            target.relative_to(base)  # raises ValueError if outside docroot
        except (ValueError, OSError):
            return _NOT_FOUND
        if not target.is_file():
            return _NOT_FOUND
        # A broken sidecar must not make the public document unreadable.
        try:
            has_annotations = anno_store.count(docroot, name) > 0
        except anno_store.AnnotationStorageError:
            has_annotations = False
        if has_annotations:
            try:
                text = target.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                req.send_file(str(target), "text/html; charset=utf-8")
                return (200, srv.STREAMED, {})
            injected = _inject_viewer(text).encode("utf-8")
            return (200, injected, {"Content-Type": "text/html; charset=utf-8"})
        req.send_file(str(target), "text/html; charset=utf-8")
        return (200, srv.STREAMED, {})

    return handler


def _make_put_file(cfg: Config):
    """Password-protected streaming upload; ``?force=true`` overwrites in place.

    Content-Length is required (no chunked support), Content-SHA256 is an
    optional integrity check, and success returns ``{name, url, size,
    sha256}``.
    """
    docroot = Path(cfg.docroot)

    def handler(req, params, body):
        name = params.get("name", "")
        try:
            storage.validate_name(name)
        except storage.InvalidName:
            return (400, _err("invalid_name",
                              "name failed validation"), JSON)

        if not check_bearer(req.headers.get("Authorization"), cfg.password):
            return _unauthorized()

        # Chunked framing is not parsed; every upload declares its length.
        length_str = req.headers.get("Content-Length")
        if length_str is None:
            return (411, _err("length_required",
                              "Content-Length header is required"),
                    JSON)
        try:
            content_length = int(length_str)
        except ValueError:
            return (400, _err("invalid_content_length",
                              "Content-Length must be an integer"), JSON)

        if content_length > srv.Handler.max_body_size:
            return (413, _err("too_large",
                              "declared content-length {} > server cap {}".format(
                                  content_length, srv.Handler.max_body_size
                              )), JSON)

        # Case variants are one logical file; overwrite preserves on-disk casing.
        force = _query_force(req.path)

        existing = storage._existing_case_insensitive(docroot, name)
        if existing is not None and not force:
            return (409, _err("conflict",
                              "file exists (case-insensitive match: {!r}); "
                              "pass ?force=true to overwrite".format(existing.name)),
                    JSON)

        expected_sha = req.headers.get("Content-SHA256")
        try:
            info = storage.upload_stream(
                docroot,
                name,
                req.rfile,
                max_size=cfg.max_file_size,
                content_length=content_length,
                force=force,
                expected_sha256=expected_sha,
            )
        except storage.StorageError as exc:
            return _storage_error(exc)

        actual_sha = storage.sha256_file(docroot / info.name)
        payload = {
            "name": info.name,
            "url": cfg.public_base_url.rstrip("/") + "/files/" + info.name,
            "size": info.size,
            "sha256": actual_sha,
        }
        return (201, json.dumps(payload).encode("utf-8"), JSON)

    return handler


def _query_force(path: str) -> bool:
    qs = parse_qs(urlparse(path).query)
    return qs.get("force", [""])[0].lower() == "true"


def register_routes(cfg: Config) -> None:
    """Register all API and public-file routes."""
    srv.register("GET", r"^/api/files$", _make_list_files(cfg))
    srv.register("DELETE", r"^/api/files/(?P<name>[^/]+)$", _make_delete_file(cfg))
    srv.register("GET", r"^/api/nginx-config$", _make_nginx_config(cfg))
    srv.register("GET", r"^/api/health$", _make_health(cfg))
    srv.register("POST", r"^/api/auth$", _make_auth(cfg))
    srv.register("GET", r"^/api/auth$", _make_auth_status(cfg))
    srv.register("DELETE", r"^/api/auth$", _make_logout(cfg))
    srv.register("GET",
                 r"^/api/files/(?P<name>[^/]+)/annotations$",
                 _make_get_annotations(cfg))
    srv.register("POST",
                 r"^/api/files/(?P<name>[^/]+)/annotations$",
                 _make_post_annotation(cfg))
    srv.register("PATCH",
                 r"^/api/files/(?P<name>[^/]+)/annotations/(?P<id>[A-Za-z0-9_-]+)$",
                 _make_patch_annotation(cfg))
    srv.register("DELETE",
                 r"^/api/files/(?P<name>[^/]+)/annotations/(?P<id>[A-Za-z0-9_-]+)$",
                 _make_delete_annotation(cfg))
    srv.register("GET", r"^/files/(?P<name>[^/]+)$", _make_get_file(cfg))
    srv.register("PUT", r"^/files/(?P<name>[^/]+)$",
                 _make_put_file(cfg), streams_body=True)