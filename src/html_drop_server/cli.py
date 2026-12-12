"""html-drop-server command-line interface.

Subcommands:

  init           create config dir
  serve          foreground daemon
  config show    print config
  config path    print config path
  config edit    $EDITOR on the config
  nginx-config   print (or --write) the nginx reverse-proxy snippet
  status         report config / password / docroot state

The CLI is a thin orchestrator — every subcommand defers to a focused
module (paths / config / storage / auth / api / ui / nginx_config /
server).
"""
import argparse
import os
import sys
from pathlib import Path
from typing import Optional

from html_drop_server import api as api_mod
from html_drop_server import nginx_config as nginx_mod
from html_drop_server import paths
from html_drop_server import server as srv
from html_drop_server import ui as ui_mod
from html_drop_server.config import (
    Config,
    ConfigError,
    InvalidConfig,
    PASSWORD_ENV,
    load_config,
    password_from_env,
    save_config,
    validate_for_serve,
)

from ._version import VERSION


def _env_bool(name: str, default: bool) -> bool:
    """Parse a boolean env var; unset -> ``default``.

    Accepts 1/true/yes/on (case-insensitive) as True, anything else as False.
    """
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


# --- subcommand handlers ----------------------------------------------------

def cmd_init(args) -> int:
    config_path = paths.config_file()
    if config_path.exists() and not args.force:
        print(
            "config already exists at {}; pass --force to overwrite".format(config_path),
            file=sys.stderr,
        )
        return 1
    config_path.parent.mkdir(parents=True, exist_ok=True)
    save_config(config_path, Config())
    print("Created config at: {}".format(config_path))
    print("")
    print("Next steps:")
    print("  1. Set {} to the management password.".format(PASSWORD_ENV))
    print("  2. (Optional) edit {} to set docroot / public_base_url / port.".format(config_path))
    print("  3. Create the docroot if it doesn't exist:")
    print("       sudo mkdir -p /var/www/notes && sudo chown $USER /var/www/notes")
    print("  4. Render the nginx config:  html-drop-server nginx-config --write")
    print("  5. Start the daemon:           html-drop-server serve")
    return 0


def cmd_serve(args) -> int:
    config_path = Path(args.config) if args.config else paths.config_file()
    try:
        cfg = load_config(config_path)
    except ConfigError as exc:
        print("Error: {}".format(exc), file=sys.stderr)
        return 2
    try:
        password = password_from_env()
    except InvalidConfig as exc:
        print("Error: invalid password: {}".format(exc), file=sys.stderr)
        return 2
    if password is None:
        print("Error: {} is required".format(PASSWORD_ENV), file=sys.stderr)
        return 2
    cfg.password = password
    try:
        validate_for_serve(cfg)
    except InvalidConfig as exc:
        print("Error: invalid config: {}".format(exc), file=sys.stderr)
        return 2

    # Runtime env override: ALLOW_INSECURE_ANNOTATIONS flips the opt-in
    # plain-HTTP annotation mode on every start, so a docker-compose switch
    # takes effect on `up` without reseeding config.toml. TOML is the
    # persistent default; the env var, when set, wins.
    cfg.allow_insecure_annotations = _env_bool(
        "ALLOW_INSECURE_ANNOTATIONS", cfg.allow_insecure_annotations
    )
    if cfg.allow_insecure_annotations:
        print(
            "WARNING: ALLOW_INSECURE_ANNOTATIONS is on — annotation session "
            "cookies are served WITHOUT Secure and http Origins are accepted. "
            "This is insecure; use only for local testing with no TLS terminator.",
            file=sys.stderr,
        )

    # Runtime env override: ANNO_SESSION_MAX_AGE bumps the annotation session
    # cookie lifetime (default 1800s / 30 min). Unset -> use the TOML value.
    env_max_age = os.environ.get("ANNO_SESSION_MAX_AGE")
    if env_max_age is not None and env_max_age.strip():
        try:
            cfg.anno_session_max_age = int(env_max_age)
        except ValueError:
            print(
                "Error: ANNO_SESSION_MAX_AGE must be an integer, got {!r}".format(
                    env_max_age
                ),
                file=sys.stderr,
            )
            return 2

    # Wire config into runtime.
    srv.Handler.max_body_size = cfg.max_file_size
    api_mod.register_routes(cfg)
    ui_mod.register_routes()

    try:
        server = srv.make_server(cfg.host, cfg.port)
    except OSError as exc:
        print(
            "Error: cannot bind {}:{}: {}".format(cfg.host, cfg.port, exc),
            file=sys.stderr,
        )
        return 2
    print(
        "html-drop-server v{}: serving on http://{}:{} (docroot={})".format(
            VERSION, cfg.host, cfg.port, cfg.docroot
        ),
        file=sys.stderr,
    )
    srv.install_signal_shutdown(server)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        # Cancel the watchdog first — `server_close()` can take a moment
        # if a handler is mid-request, and we don't want SIGALRM firing
        # during teardown.
        srv.cancel_shutdown_watchdog()
        server.server_close()
    return 0


def cmd_config_show(_args) -> int:
    config_path = paths.config_file()
    if not config_path.exists():
        print(
            "No config at {}; run `html-drop-server init` first.".format(config_path),
            file=sys.stderr,
        )
        return 1
    cfg = load_config(config_path)
    out = cfg.to_toml_dict()
    from html_drop_server._compat import toml_dump
    import io as _io
    buf = _io.StringIO()
    toml_dump(out, buf)
    print(buf.getvalue())
    return 0


def cmd_config_path(_args) -> int:
    print(str(paths.config_file()))
    return 0


def cmd_config_edit(_args) -> int:
    config_path = paths.config_file()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    if not config_path.exists():
        config_path.write_text(
            "# Empty config. Run `html-drop-server init` to populate defaults.\n",
            encoding="utf-8",
        )
    editor = os.environ.get("EDITOR") or os.environ.get("VISUAL") or "vi"
    os.execvp(editor, [editor, str(config_path)])
    # os.execvp does not return.


def cmd_nginx_config(args) -> int:
    config_path = paths.config_file()
    try:
        cfg = load_config(config_path)
    except ConfigError as exc:
        print("Error: {}".format(exc), file=sys.stderr)
        return 1
    if args.write is None:
        # Print to stdout.
        print(nginx_mod.render(
            port=cfg.port,
            public_base_url=cfg.public_base_url,
            max_file_size=cfg.max_file_size,
        ))
        return 0
    # --write: empty string from `const` means default path.
    out_path = args.write if args.write else str(paths.nginx_example_file())
    nginx_mod.render_to(
        out_path,
        port=cfg.port,
        public_base_url=cfg.public_base_url,
        max_file_size=cfg.max_file_size,
    )
    print("Wrote {}".format(out_path), file=sys.stderr)
    return 0


def cmd_status(_args) -> int:
    try:
        password = password_from_env()
    except InvalidConfig as exc:
        print("Error: invalid password: {}".format(exc), file=sys.stderr)
        return 2
    config_path = paths.config_file()
    print("config path : {}".format(config_path))
    print("  password  : {}".format("set" if password else "NOT set"))
    if config_path.exists():
        print("  exists    : yes")
        try:
            cfg = load_config(config_path)
            print("  docroot   : {}".format(cfg.docroot))
            docroot_p = Path(cfg.docroot)
            if docroot_p.exists():
                print("  docroot exists: yes")
                print("  docroot writable: {}".format(
                    "yes" if os.access(str(docroot_p), os.W_OK) else "no"
                ))
            else:
                print("  docroot exists: NO (run `sudo mkdir -p {}`)".format(cfg.docroot))
            print("  port      : {} (listen on {})".format(cfg.port, cfg.host))
        except ConfigError as exc:
            print("  parse error: {}".format(exc))
    else:
        print("  exists    : NO (run `html-drop-server init`)")
    return 0


# --- argparse wiring --------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="html-drop-server",
        description=(
            "HTTP daemon + HTML management page for serving "
            "self-contained HTML on nginx."
        ),
    )
    parser.add_argument("--version", action="version", version=VERSION)

    sub = parser.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    # init
    p = sub.add_parser("init", help="Create the config directory and defaults.")
    p.add_argument("--force", action="store_true", help="Overwrite existing config.")
    p.set_defaults(func=cmd_init)

    # serve
    p = sub.add_parser("serve", help="Run the daemon in the foreground.")
    p.add_argument(
        "--config",
        help="Path to config.toml (default: ~/.config/html-drop-server/config.toml).",
    )
    p.set_defaults(func=cmd_serve)

    # config show | path | edit
    p = sub.add_parser("config", help="Inspect or edit the config.")
    config_sub = p.add_subparsers(dest="config_cmd", required=True, metavar="SUBCOMMAND")
    config_sub.add_parser("show", help="Print config.").set_defaults(func=cmd_config_show)
    config_sub.add_parser("path", help="Print the config file path.").set_defaults(func=cmd_config_path)
    config_sub.add_parser("edit", help="Open the config in $EDITOR.").set_defaults(func=cmd_config_edit)

    # nginx-config
    p = sub.add_parser(
        "nginx-config",
        help="Render the bundled nginx reverse-proxy snippet (stdout or --write).",
    )
    p.add_argument(
        "--write",
        nargs="?",
        const="",
        default=None,
        metavar="PATH",
        help=(
            "Write to file instead of stdout. "
            "Without PATH, writes to ~/.config/html-drop-server/nginx.conf.example."
        ),
    )
    p.set_defaults(func=cmd_nginx_config)

    # status
    p = sub.add_parser("status", help="One-line report on config / password / docroot.")
    p.set_defaults(func=cmd_status)

    return parser


def main(argv: Optional[list] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())