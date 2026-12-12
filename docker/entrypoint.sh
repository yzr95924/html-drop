#!/bin/sh
# Container entrypoint for html-drop-server.
#
# On first `serve`: validate the management password from
# HTML_DROP_PASSWORD and seed a container-friendly config (host=0.0.0.0,
# docroot=/data/docroot, public_base_url=$PUBLIC_BASE_URL). The password stays
# in the environment and is never written to config.toml or logged. The config
# lives under $XDG_CONFIG_HOME (=/data/config) so it persists on the bind-mounted
# ./data/config volume. Then exec the daemon.
#
# Privilege drop: the image has no USER directive, so this starts as
# root. It chowns /data to the app uid, then re-execs itself as non-root
# `hds` via gosu; the re-invoked copy skips the block below (id -u != 0) and
# runs the seed + daemon as hds. Net: ./data works for any host-side owner,
# and the daemon never runs as root.
set -e

if [ "$(id -u)" = "0" ]; then
    chown -R 1000:1000 /data
    exec gosu hds "$0" "$@"
fi

if [ "$1" = "serve" ] || [ $# -eq 0 ]; then
    python3 - <<'PY'
import os
import sys

from html_drop_server.config import (
    Config,
    InvalidConfig,
    PASSWORD_ENV,
    password_from_env,
    save_config,
)
from html_drop_server.paths import config_dir, config_file

try:
    password = password_from_env()
except InvalidConfig as exc:
    sys.stderr.write("html-drop-server: invalid password: {}\n".format(exc))
    sys.exit(1)
if password is None:
    sys.stderr.write(
        "html-drop-server: {} is required; set it in .env before starting\n"
        .format(PASSWORD_ENV)
    )
    sys.exit(1)

cfg_path = config_file()
if not cfg_path.exists():
    os.makedirs(str(config_dir()), exist_ok=True)
    cfg = Config(
        host=os.environ.get("HTML_DROP_SERVER_HOST", "0.0.0.0"),
        port=int(os.environ.get("HTML_DROP_SERVER_PORT", "8765")),
        docroot=os.environ.get("HTML_DROP_SERVER_DOCROOT", "/data/docroot"),
        public_base_url=os.environ.get("PUBLIC_BASE_URL", "http://localhost"),
    )
    save_config(cfg_path, cfg)
    sys.stderr.write("html-drop-server: generated config at {}\n".format(cfg_path))
PY
    mkdir -p "${HTML_DROP_SERVER_DOCROOT:-/data/docroot}"
fi

exec python3 -m html_drop_server "$@"
