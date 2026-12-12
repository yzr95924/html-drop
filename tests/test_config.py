"""Tests for TOML config loading, validation and deployment passwords."""
import os

import pytest

from agent_html_drop.config import (
    Config,
    InvalidConfig,
    MissingConfigFile,
    PASSWORD_ENV,
    load_config,
    password_from_env,
    save_config,
    validate_for_serve,
)


def test_load_config_requires_a_file(tmp_path):
    # goal: callers get a specific error that tells them to initialize
    # case: config path does not exist
    # checks: MissingConfigFile
    with pytest.raises(MissingConfigFile):
        load_config(tmp_path / "config.toml")


@pytest.mark.parametrize("payload", [b"[broken", b"\xff\xfe\x80"])
def test_load_config_wraps_unreadable_files(tmp_path, payload):
    # goal: parser and encoding errors stay in the config error family
    # case: malformed TOML or invalid UTF-8
    # checks: InvalidConfig rather than a raw parser traceback
    p = tmp_path / "config.toml"
    p.write_bytes(payload)
    with pytest.raises(InvalidConfig, match="cannot read config"):
        load_config(p)


def test_config_roundtrip_preserves_owned_and_unknown_fields(tmp_path):
    # goal: save/load is lossless, including third-party extension keys
    # case: all owned fields plus unknown top-level and [auth] keys
    # checks: values and extras survive a roundtrip
    p = tmp_path / "config.toml"
    cfg = Config(
        host="0.0.0.0",
        port=9000,
        docroot="/srv/notes",
        public_base_url="https://notes.example.com",
        max_file_size=12345,
        allow_insecure_annotations=True,
        anno_session_max_age=3600,
        token="x" * 64,
        extra_top={"schema_version": 7},
        extra_auth={"rotation_count": 3},
    )
    save_config(p, cfg)
    loaded = load_config(p)
    assert loaded.host == "0.0.0.0"
    assert loaded.port == 9000
    assert loaded.docroot == "/srv/notes"
    assert loaded.public_base_url == "https://notes.example.com"
    assert loaded.max_file_size == 12345
    assert loaded.allow_insecure_annotations is True
    assert loaded.anno_session_max_age == 3600
    assert loaded.token == "x" * 64
    assert loaded.extra_top == {"schema_version": 7}
    assert loaded.extra_auth == {"rotation_count": 3}

    loaded.port = 9001
    save_config(p, loaded)
    assert load_config(p).port == 9001
    assert load_config(p).extra_top["schema_version"] == 7


def test_load_config_rejects_wrong_field_types(tmp_path):
    # goal: type errors fail at the config boundary
    # case: invalid top-level fields and auth shapes
    # checks: each invalid document raises InvalidConfig
    invalid_documents = [
        'host = 12345\n',
        'port = "8765"\n',
        'max_file_size = "big"\n',
        'anno_session_max_age = "1800"\n',
        'allow_insecure_annotations = "yes"\n',
        'auth = "token"\n',
        '[auth]\ntoken = 123\n',
    ]
    for document in invalid_documents:
        p = tmp_path / "invalid.toml"
        p.write_text(document, encoding="utf-8")
        with pytest.raises(InvalidConfig):
            load_config(p)


def test_config_defaults(tmp_path):
    # goal: new configs default to the secure annotation behavior
    # case: Config without optional fields
    # checks: 30-minute sessions and HTTPS-only cookies
    cfg = Config(token="x" * 64)
    assert cfg.anno_session_max_age == 1800
    assert cfg.allow_insecure_annotations is False


def test_save_config_is_private_and_atomic(tmp_path):
    # goal: credentials never sit in group/world-readable or half-written files
    # case: save into a new directory, then save without a token
    # checks: parent created, mode 0600, no tmp, auth omitted when empty
    p = tmp_path / "nested" / "config.toml"
    save_config(p, Config(token="x" * 64))
    assert p.exists()
    assert os.stat(p).st_mode & 0o777 == 0o600
    assert not p.with_suffix(p.suffix + ".tmp").exists()

    no_auth = tmp_path / "no-token.toml"
    save_config(no_auth, Config())
    text = no_auth.read_text(encoding="utf-8")
    assert "[auth]" not in text
    assert "host" in text and "port" in text


def test_password_from_env_matrix(monkeypatch):
    # goal: Docker can supply a memorable password but not an unusable header
    # case: unset, valid personal password, and invalid values
    # checks: None, unchanged value, then InvalidConfig
    monkeypatch.delenv(PASSWORD_ENV, raising=False)
    assert password_from_env() is None

    monkeypatch.setenv(PASSWORD_ENV, "personal10")
    assert password_from_env() == "personal10"

    for value in ("", "has spaces", "密码密码", "line\nbreak"):
        monkeypatch.setenv(PASSWORD_ENV, value)
        with pytest.raises(InvalidConfig, match=PASSWORD_ENV):
            password_from_env()


def test_validate_for_serve_accepts_default_config():
    # goal: a normal config needs no extra validation switches
    # case: default token-bearing config
    # checks: validation passes
    validate_for_serve(Config(token="x" * 64))


def test_validate_for_serve_rejects_unusable_values():
    # goal: the daemon fails fast on every unusable runtime value
    # case: port, sizes, identity and credential fields
    # checks: each case raises InvalidConfig with a useful message
    cases = [
        (Config(), "token is missing"),
        (Config(token="x" * 64, port=0), "port must be in 1..65535"),
        (Config(token="x" * 64, port=99999), "port must be in 1..65535"),
        (Config(token="x" * 64, max_file_size=0), "max_file_size must be positive"),
        (Config(token="x" * 64, docroot=""), "docroot must be a non-empty"),
        (Config(token="x" * 64, public_base_url=""), "public_base_url must be a non-empty"),
        (
            Config(token="x" * 64, anno_session_max_age=0),
            "anno_session_max_age must be positive",
        ),
    ]
    for cfg, match in cases:
        with pytest.raises(InvalidConfig, match=match):
            validate_for_serve(cfg)