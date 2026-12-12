#!/usr/bin/env python3
"""html-drop-client — client for html-drop-server.

Single-file, stdlib-only. Configure with two environment variables:

  HTML_DROP_SERVER_URL  server origin, e.g. https://notes.example.com
  HTML_DROP_PASSWORD    management password, sent as the Bearer credential

Commands:
  push FILE [--name NAME] [--no-clobber]   upload, print the public URL
  ls [--json]                              list files
  rm NAME                                  delete a file
  url NAME                                 print the public URL
  annotations NAME [--json]                list annotations
  annotation-rm NAME ID                    delete an annotation

Exit codes: 0 success, 1 request failed, 2 usage / config error.
"""
import argparse
import hashlib
import http.client
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

URL_ENV = "HTML_DROP_SERVER_URL"
PASSWORD_ENV = "HTML_DROP_PASSWORD"
CHUNK = 64 * 1024
CONTROL_TIMEOUT = 30
UPLOAD_TIMEOUT = 300


class UsageError(Exception):
    pass


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# --- config / transport ------------------------------------------------------

def _base_url():
    url = os.environ.get(URL_ENV, "").strip()
    if not url:
        raise UsageError("{} is not set".format(URL_ENV))
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UsageError(
            "{} must be an http(s) origin, got {!r}".format(URL_ENV, url)
        )
    return url.rstrip("/")


def _password():
    password = os.environ.get(PASSWORD_ENV, "")
    if not password:
        raise UsageError("{} is not set".format(PASSWORD_ENV))
    return password


def _endpoint(path):
    return urlsplit(_base_url()).path.rstrip("/") + path


def _connection(timeout):
    parts = urlsplit(_base_url())
    if parts.scheme == "https":
        return http.client.HTTPSConnection(parts.hostname, parts.port, timeout=timeout)
    return http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)


def _call(method, path, body=None, timeout=CONTROL_TIMEOUT):
    headers = {"Authorization": "Bearer " + _password()}
    if body is not None:
        headers["Content-Type"] = "application/json"
    conn = _connection(timeout)
    try:
        conn.request(method, _endpoint(path), body=body, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def _raise_for_error(status, data):
    if 200 <= status < 300:
        return
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}
    code = payload.get("error") or "http_{}".format(status)
    message = payload.get("message") or data.decode("utf-8", "replace").strip()
    raise ApiError(status, code, message)


def _load_json(data):
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ApiError(0, "bad_response", str(exc))


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _public_base_url():
    status, data = _call("GET", "/api/health")
    _raise_for_error(status, data)
    base = _load_json(data).get("public_base_url")
    if not base:
        raise ApiError(status, "bad_response", "server did not return public_base_url")
    return base.rstrip("/")


# --- commands ----------------------------------------------------------------

def _put_file(path, name, sha, force):
    """Stream the file body to PUT /files/<name>; return (status, data)."""
    query = "?force=true" if force else ""
    conn = _connection(timeout=UPLOAD_TIMEOUT)
    try:
        conn.putrequest("PUT", _endpoint("/files/" + quote(name, safe="")) + query)
        conn.putheader("Authorization", "Bearer " + _password())
        conn.putheader("Content-Type", "text/html; charset=utf-8")
        conn.putheader("Content-Length", str(path.stat().st_size))
        conn.putheader("Content-SHA256", sha)
        conn.endheaders()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(CHUNK)
                if not chunk:
                    break
                conn.send(chunk)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def _cmd_push(args):
    path = Path(args.file)
    if not path.is_file():
        raise UsageError("no such file: {}".format(path))
    name = args.name or path.name
    sha = _sha256_file(path)
    status, data = _put_file(path, name, sha, force=not args.no_clobber)

    try:
        _raise_for_error(status, data)
    except ApiError as exc:
        if exc.code != "invalid_name":
            raise
        raise ApiError(
            exc.status, exc.code,
            exc.message + "; pass --name with [A-Za-z0-9._-]+\\.html",
        ) from None
    payload = _load_json(data)
    if payload.get("sha256", "").lower() != sha:
        raise ApiError(0, "sha256_mismatch", "server hash differs from the local file")
    print(payload["url"])


def _cmd_ls(args):
    status, data = _call("GET", "/api/files")
    _raise_for_error(status, data)
    payload = _load_json(data)
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    files = payload["files"]
    if not files:
        print("no files")
        return
    rows = [("NAME", "SIZE", "MTIME", "ANNOTATIONS", "URL")]
    for item in files:
        rows.append((
            item["name"],
            str(item["size"]),
            time.strftime("%Y-%m-%d %H:%M", time.localtime(item["mtime"])),
            str(item.get("annotation_count", 0)),
            item["url"],
        ))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        line = "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row))
        print(line.rstrip())


def _cmd_rm(args):
    status, data = _call("DELETE", "/api/files/" + quote(args.name, safe=""))
    _raise_for_error(status, data)
    print("deleted " + args.name)


def _cmd_url(args):
    print(_public_base_url() + "/files/" + args.name)


def _cmd_annotations(args):
    status, data = _call(
        "GET", "/api/files/{}/annotations".format(quote(args.name, safe=""))
    )
    _raise_for_error(status, data)
    payload = _load_json(data)
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    entries = payload["annotations"]
    if not entries:
        print("no annotations")
        return
    for entry in entries:
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry["ts"]))
        print("{}  {}  {}".format(entry["id"], entry["author"], stamp))
        print("  quote: " + entry["quote"])
        print("  comment: " + entry["comment"])


def _cmd_annotation_rm(args):
    status, data = _call(
        "DELETE",
        "/api/files/{}/annotations/{}".format(
            quote(args.name, safe=""), quote(args.id, safe="")
        ),
    )
    _raise_for_error(status, data)
    print("deleted " + args.id)


# --- entry point -------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        prog="html-drop-client",
        description="Upload and manage HTML on an html-drop-server.",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("push", help="Upload a local HTML file and print its public URL.")
    p.add_argument("file", help="Local HTML file to upload.")
    p.add_argument("--name", help="Filename on the server (default: basename of FILE).")
    p.add_argument(
        "--no-clobber", action="store_true",
        help="Fail if the file already exists (default: overwrite).",
    )
    p.set_defaults(func=_cmd_push)

    p = sub.add_parser("ls", help="List files on the server.")
    p.add_argument("--json", action="store_true", help="Print the public list as JSON.")
    p.set_defaults(func=_cmd_ls)

    p = sub.add_parser("rm", help="Delete a server file.")
    p.add_argument("name", help="Server filename, including .html.")
    p.set_defaults(func=_cmd_rm)

    p = sub.add_parser("url", help="Print the public URL for a server filename.")
    p.add_argument("name", help="Server filename, including .html.")
    p.set_defaults(func=_cmd_url)

    p = sub.add_parser("annotations", help="List annotations for a server file.")
    p.add_argument("name", help="Server filename, including .html.")
    p.add_argument("--json", action="store_true", help="Print annotations as JSON.")
    p.set_defaults(func=_cmd_annotations)

    p = sub.add_parser("annotation-rm", help="Delete an annotation by id.")
    p.add_argument("name", help="Server filename, including .html.")
    p.add_argument("id", help="Annotation id from annotations --json.")
    p.set_defaults(func=_cmd_annotation_rm)

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except UsageError as exc:
        print("error: {}".format(exc), file=sys.stderr)
        return 2
    except ApiError as exc:
        line = "error: {}".format(exc.code)
        if exc.message:
            line += ": " + exc.message
        if exc.status:
            line += " (HTTP {})".format(exc.status)
        print(line, file=sys.stderr)
        return 1
    except OSError as exc:
        print("error: {}".format(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())