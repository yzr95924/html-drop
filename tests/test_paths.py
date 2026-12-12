"""Tests for XDG path resolution."""
import pytest

from html_drop_server.paths import config_dir, config_file, nginx_example_file

pytestmark = pytest.mark.no_isolation


def test_config_dir_honors_xdg_then_home_default(monkeypatch, tmp_path):
    # goal: paths follow XDG when set and the standard home fallback otherwise
    # case: XDG_CONFIG_HOME set, then unset
    # checks: both resolve to the expected directory
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config_dir() == tmp_path / "html-drop-server"

    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert config_dir() == tmp_path / ".config" / "html-drop-server"


def test_derived_files_do_not_create_directories(monkeypatch, tmp_path):
    # goal: path helpers are pure resolution
    # case: derive config and nginx paths
    # checks: expected locations without filesystem side effects
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config_file() == tmp_path / "html-drop-server" / "config.toml"
    assert (
        nginx_example_file()
        == tmp_path / "html-drop-server" / "nginx.conf.example"
    )
    assert not (tmp_path / "html-drop-server").exists()