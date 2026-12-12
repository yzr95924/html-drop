"""TOML-backed config for html-drop-server.

Unknown top-level keys land in ``Config.extra_top`` and round-trip verbatim
on save. The obsolete ``[auth]`` section is ignored so an old persisted
credential cannot become a second source of truth.

Atomic writes (``.tmp`` then ``os.replace``), ``chmod 0600`` on save.
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from html_drop_server._compat import toml_dump, toml_loads


# Fields html-drop-server owns at the top level. Anything else round-trips via
# ``extra_top``.
_TOP_LEVEL_FIELDS = (
    "host",
    "port",
    "docroot",
    "public_base_url",
    "max_file_size",
    "allow_insecure_annotations",
    "anno_session_max_age",
)


class ConfigError(Exception):
    """Base for config-level errors."""


class MissingConfigFile(ConfigError):
    """The config file does not exist (caller should run `html-drop-server init`)."""


class InvalidConfig(ConfigError):
    """A config field has an invalid value."""


PASSWORD_ENV = "HTML_DROP_PASSWORD"
_PASSWORD_RE = re.compile(r"^[\x21-\x7e]+$")


def password_from_env() -> Optional[str]:
    """Return the deployment password, or None when the env var is unset.

    Personal passwords are allowed. Only values that cannot be carried
    reliably in an HTTP Bearer header are rejected; the value is never
    normalized because that would make server and client disagree.
    """
    value = os.environ.get(PASSWORD_ENV)
    if value is None:
        return None
    if not _PASSWORD_RE.fullmatch(value):
        raise InvalidConfig(
            "{} must contain printable ASCII characters without spaces"
            .format(PASSWORD_ENV)
        )
    return value


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 8765
    docroot: str = "/var/www/notes"
    public_base_url: str = "https://notes.example.com"
    max_file_size: int = 52428800  # 50 MB
    # Opt-in escape hatch: when True the annotation session cookie is served
    # WITHOUT `Secure` and http Origins are accepted for CSRF, so browser-side
    # annotation/review works over PLAIN HTTP (no TLS terminator in front).
    # INSECURE — the annotation cookie then travels in cleartext. Default False
    # (secure; annotations require HTTPS). Flipped at runtime
    # by the ALLOW_INSECURE_ANNOTATIONS env var, see cli.cmd_serve.
    allow_insecure_annotations: bool = False
    # Lifetime (seconds) of the annotation session cookie issued by
    # POST /api/auth. Default 1800 (30 min). Overridden at runtime by
    # ANNO_SESSION_MAX_AGE, see cli.cmd_serve.
    anno_session_max_age: int = 1800
    # Runtime-only management password; never serialized.
    password: Optional[str] = field(default=None, repr=False)
    # Unknown top-level keys, preserved on save.
    extra_top: Dict[str, Any] = field(default_factory=dict)

    def to_toml_dict(self) -> Dict[str, Any]:
        """Serialize as a dict in canonical load order, with extras appended."""
        out: Dict[str, Any] = dict(self.extra_top)
        out["host"] = self.host
        out["port"] = self.port
        out["docroot"] = self.docroot
        out["public_base_url"] = self.public_base_url
        out["max_file_size"] = self.max_file_size
        out["allow_insecure_annotations"] = self.allow_insecure_annotations
        out["anno_session_max_age"] = self.anno_session_max_age
        return out


def load_config(path: Path) -> Config:
    """Load ``config.toml``. Missing file -> ``MissingConfigFile``."""
    if not path.exists():
        raise MissingConfigFile(
            "config not found at {}; run `html-drop-server init` first".format(path)
        )
    try:
        raw = toml_loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise InvalidConfig(
            "cannot read config {}: {}".format(path, exc)
        ) from exc
    if not isinstance(raw, dict):
        raise ConfigError(
            "config.toml root must be a table, got: {!r}".format(type(raw))
        )

    cfg = Config()

    # Validate types of owned top-level fields.
    if "host" in raw and not isinstance(raw["host"], str):
        raise InvalidConfig("host must be a string")
    if "port" in raw and not isinstance(raw["port"], int):
        raise InvalidConfig("port must be an integer")
    if "docroot" in raw and not isinstance(raw["docroot"], str):
        raise InvalidConfig("docroot must be a string")
    if "public_base_url" in raw and not isinstance(raw["public_base_url"], str):
        raise InvalidConfig("public_base_url must be a string")
    if "max_file_size" in raw and not isinstance(raw["max_file_size"], int):
        raise InvalidConfig("max_file_size must be an integer")
    if "allow_insecure_annotations" in raw and not isinstance(
        raw["allow_insecure_annotations"], bool
    ):
        raise InvalidConfig("allow_insecure_annotations must be a boolean")
    if "anno_session_max_age" in raw and (
        not isinstance(raw["anno_session_max_age"], int)
        or isinstance(raw["anno_session_max_age"], bool)
    ):
        raise InvalidConfig("anno_session_max_age must be an integer")

    # Pull owned fields + collect extras.
    for k, v in raw.items():
        if k in _TOP_LEVEL_FIELDS:
            setattr(cfg, k, v)
        elif k == "auth":
            continue
        else:
            cfg.extra_top[k] = v

    return cfg


def save_config(path: Path, cfg: Config) -> None:
    """Atomic write of ``config.toml`` with mode 0600."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = cfg.to_toml_dict()
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        toml_dump(raw, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def validate_for_serve(cfg: Config) -> None:
    """Validate that ``cfg`` is suitable for `serve`.

    Raises ``InvalidConfig`` if any field has an unusable value. Callers
    (the daemon) should fail fast on this.
    """
    if not (1 <= cfg.port <= 65535):
        raise InvalidConfig("port must be in 1..65535, got: {}".format(cfg.port))
    if cfg.max_file_size <= 0:
        raise InvalidConfig(
            "max_file_size must be positive, got: {}".format(cfg.max_file_size)
        )
    if cfg.anno_session_max_age <= 0:
        raise InvalidConfig(
            "anno_session_max_age must be positive, got: {}".format(
                cfg.anno_session_max_age
            )
        )
    if not cfg.docroot:
        raise InvalidConfig("docroot must be a non-empty string")
    if not cfg.public_base_url:
        raise InvalidConfig("public_base_url must be a non-empty string")
    if not cfg.password:
        raise InvalidConfig("{} is required".format(PASSWORD_ENV))