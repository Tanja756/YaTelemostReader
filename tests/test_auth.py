from __future__ import annotations

import stat

import pytest

from telemost_reader.auth import (
    cookie_permissions_warning,
    load_cookie,
    read_env_value,
    session_uid,
)
from telemost_reader.errors import ConfigError

COOKIE = "Session_id=abc123|1234567890.; yandexuid=42; other=1"


def test_load_from_explicit_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"# comment\nexport TELEMOST_COOKIE='{COOKIE}'\n", encoding="utf-8")
    assert load_cookie(env) == COOKIE
    assert read_env_value(env) == COOKIE


def test_env_var(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TELEMOST_COOKIE", COOKIE)
    assert load_cookie() == COOKIE


def test_legacy_telemost_mcp_file(monkeypatch, tmp_path):
    monkeypatch.delenv("TELEMOST_COOKIE", raising=False)
    monkeypatch.delenv("TELEMOST_ENV", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    legacy = tmp_path / ".config" / "telemost-mcp" / ".env"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(f"TELEMOST_COOKIE={COOKIE}\n", encoding="utf-8")
    assert load_cookie() == COOKIE


def test_missing_cookie_mentions_instructions(monkeypatch, tmp_path):
    monkeypatch.delenv("TELEMOST_COOKIE", raising=False)
    monkeypatch.delenv("TELEMOST_ENV", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigError) as error:
        load_cookie()
    assert "Session_id" in str(error.value)


def test_invalid_cookie_without_uid(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TELEMOST_COOKIE=Session_id=abc; foo=bar\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_cookie(env)


def test_missing_explicit_env_file(tmp_path):
    with pytest.raises(ConfigError):
        load_cookie(tmp_path / "missing.env")


def test_session_uid():
    assert session_uid(COOKIE) == 1234567890
    with pytest.raises(ConfigError):
        session_uid("Session_id=abc; foo=bar")


def test_permissions_warning(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TELEMOST_COOKIE=x\n", encoding="utf-8")
    stat.S_IMODE(env.stat().st_mode)
    env.chmod(0o644)
    assert cookie_permissions_warning(env)
    env.chmod(0o600)
    assert cookie_permissions_warning(env) is None
