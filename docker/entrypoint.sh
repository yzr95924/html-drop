#!/bin/sh
# Container entrypoint for agent-html-drop (design §15.4).
#
# On first `serve`: validate the management password from
# AGENT_HTML_DROP_PASSWORD and seed a container-friendly config (host=0.0.0.0,
# docroot=/data/docroot, public_base_url=$PUBLIC_BASE_URL). The password stays
# in the environment and is never written to config.toml or logged. The config
# lives under $XDG_CONFIG_HOME (=/data/config) so it persists on the bind-mounted
# ./data/config volume. Then exec the daemon.
#
# Privilege drop (§15.5): the image has no USER directive, so this starts as
# root. It chowns /data to the app uid, then re-execs itself as non-root
# `ahd` via gosu; the re-invoked copy skips the block below (id -u != 0) and
# runs the seed + daemon as ahd. Net: ./data works for any host-side owner,
# and the daemon never runs as root.
set -e

if [ "$(id -u)" = "0" ]; then
    chown -R 1000:1000 /data
    exec gosu ahd "$0" "$@"
fi

if [ "$1" = "serve" ] || [ $# -eq 0 ]; then
    python3 - <<'PY'
import os
import sys

from agent_html_drop.config import (
    Config,
    InvalidConfig,
    PASSWORD_ENV,
    password_from_env,
    save_config,
)
from agent_html_drop.paths import config_dir, config_file

try:
    password = password_from_env()
except InvalidConfig as exc:
    sys.stderr.write("agent-html-drop: invalid password: {}\n".format(exc))
    sys.exit(1)
if password is None:
    sys.stderr.write(
        "agent-html-drop: {} is required; set it in .env before starting\n"
        .format(PASSWORD_ENV)
    )
    sys.exit(1)

cfg_path = config_file()
if not cfg_path.exists():
    os.makedirs(str(config_dir()), exist_ok=True)
    cfg = Config(
        host=os.environ.get("AHD_HOST", "0.0.0.0"),
        port=int(os.environ.get("AHD_PORT", "8765")),
        docroot=os.environ.get("AHD_DOCROOT", "/data/docroot"),
        public_base_url=os.environ.get("PUBLIC_BASE_URL", "http://localhost"),
    )
    save_config(cfg_path, cfg)
    sys.stderr.write("agent-html-drop: generated config at {}\n".format(cfg_path))
PY
    mkdir -p "${AHD_DOCROOT:-/data/docroot}"
fi

exec python3 -m agent_html_drop "$@"
