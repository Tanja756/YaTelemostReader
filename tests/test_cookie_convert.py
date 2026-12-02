from __future__ import annotations

import io
import json
import stat

import pytest

from telemost_reader.cookie_convert import convert, parse_cookie_header, read_pasted, write_env
from telemost_reader.errors import ConfigError

SESSION = "3:1:mOuQLQ|1234567890.2:3:4"
COOKIE = f"_mssngr_flags=theme=auto; Session_id={SESSION}; yandexuid=42"


def test_table_with_tabs_and_quotes():
    text = f'_mssngr_flags\t"theme=auto"\nSession_id\t"{SESSION}"\nyandexuid\t"42"\n_mssngr_saved_state\t""\n'
    cookie, pairs = convert(text)
    assert cookie == COOKIE
    assert list(pairs) == ["_mssngr_flags", "Session_id", "yandexuid"]


def test_table_with_single_spaces_and_quotes():
    text = f'_mssngr_flags "theme=auto"\nSession_id "{SESSION}"\nyandex_login "user@example.com"\n'
    cookie, _ = convert(text)
    assert cookie == f"_mssngr_flags=theme=auto; Session_id={SESSION}; yandex_login=user@example.com"


def test_cookie_header():
    cookie, pairs = convert(f"Cookie: _mssngr_flags=theme=auto; Session_id={SESSION}; yandexuid=42")
    assert cookie == COOKIE
    assert pairs["yandexuid"] == "42"


def test_curl_header():
    text = (
        "curl 'https://telemost.360.yandex.ru' \\\n"
        f"  -H 'Cookie: _mssngr_flags=theme=auto; Session_id={SESSION}; yandexuid=42' \\\n"
        "  -H 'Origin: https://telemost.360.yandex.ru'\n"
    )
    cookie, _ = convert(text)
    assert cookie == COOKIE


def test_json_object_and_list():
    obj = {"_mssngr_flags": "theme=auto", "Session_id": SESSION, "yandexuid": "42"}
    cookie, _ = convert(json.dumps(obj))
    assert cookie == COOKIE

    rows = [{"name": name, "value": value} for name, value in obj.items()]
    cookie, _ = convert(json.dumps(rows))
    assert cookie == COOKIE


def test_existing_env_line():
    cookie, _ = convert(f"TELEMOST_COOKIE={COOKIE}\n")
    assert cookie == COOKIE


def test_parse_header_ignores_empty_parts():
    pairs = parse_cookie_header(" a=1; ; b=2; ")
    assert dict(pairs) == {"a": "1", "b": "2"}


def test_missing_session_id():
    with pytest.raises(ConfigError) as error:
        convert("_mssngr_flags=theme=auto; yandexuid=42")
    assert "Session_id" in str(error.value)


def test_invalid_session_uid():
    with pytest.raises(ConfigError):
        convert("Session_id=abc; yandexuid=42")


def test_write_env_preserves_other_keys_and_updates_cookie(tmp_path):
    path = tmp_path / ".env"
    path.write_text("FOO=bar\nTELEMOST_COOKIE=old\n", encoding="utf-8")
    write_env(path, COOKIE)
    text = path.read_text(encoding="utf-8")
    assert "FOO=bar" in text
    assert "TELEMOST_COOKIE=old" not in text
    assert f"TELEMOST_COOKIE={COOKIE}" in text
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_read_pasted_from_pipe():
    stream = io.StringIO("a=1\nSession_id=x\n")
    assert "Session_id=x" in read_pasted(stream, io.StringIO())


def test_cli_cookie_convert(monkeypatch, tmp_path):
    from telemost_reader.cli import main

    monkeypatch.setattr("sys.stdin", io.StringIO(f'_mssngr_flags\t"theme=auto"\nSession_id\t"{SESSION}"\n'))
    out, err = io.StringIO(), io.StringIO()
    assert main(["cookie-convert"], stdout=out, stderr=err) == 0
    assert out.getvalue().startswith("TELEMOST_COOKIE=")
    assert "Session_id" in err.getvalue()


def test_cli_cookie_convert_write(monkeypatch, tmp_path):
    from telemost_reader.cli import main

    monkeypatch.setattr("sys.stdin", io.StringIO(f'Session_id\t"{SESSION}"\n'))
    target = tmp_path / ".env"
    out, err = io.StringIO(), io.StringIO()
    assert main(["cookie-convert", "--write", str(target)], stdout=out, stderr=err) == 0
    assert out.getvalue() == ""
    assert f"TELEMOST_COOKIE=Session_id={SESSION}" in target.read_text(encoding="utf-8")
    assert "Записано" in err.getvalue()


def test_nested_json_wrapper():
    text = json.dumps(
        {"Куки запроса": {"_mssngr_flags": "theme=auto", "Session_id": SESSION, "yandexuid": "42"}},
        ensure_ascii=False,
        indent=2,
    )
    cookie, pairs = convert(text)
    assert cookie == COOKIE
    assert list(pairs) == ["_mssngr_flags", "Session_id", "yandexuid"]
