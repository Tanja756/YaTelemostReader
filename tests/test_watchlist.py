from __future__ import annotations

from fixtures import group_chat, private_chat

from telemost_reader.errors import ConfigError
from telemost_reader.watchlist import read_watchlist, resolve_watchlist, watch_file_path


def test_read_watchlist_skips_comments_and_blanks(tmp_path):
    path = tmp_path / "watch.txt"
    path.write_text("# comment\n\n  Релизы  \n'Проект X'\n", encoding="utf-8")
    assert read_watchlist(path) == [(3, "Релизы"), (4, "Проект X")]


def test_resolve_watchlist_accepts_ids_names_and_deduplicates():
    chats = [group_chat("3/0/1", "Релизы"), group_chat("3/0/2", "Проект X")]
    selected = resolve_watchlist(chats, [(1, "3/0/1"), (2, "проект x"), (3, "3/0/1")])
    assert [chat.chat_id for chat in selected] == ["3/0/1", "3/0/2"]


def test_resolve_watchlist_allows_private_chat():
    chats = [group_chat("3/0/1", "Релизы"), private_chat("42", "Иван")]
    selected = resolve_watchlist(chats, [(1, "Иван")])
    assert selected[0].kind == "private"


def test_resolve_watchlist_reports_unknown_line():
    with __import__("pytest").raises(ConfigError) as error:
        resolve_watchlist([group_chat()], [(7, "Нет такого чата")])
    assert "Строка 7" in str(error.value)


def test_resolve_watchlist_reports_ambiguous_line():
    chats = [group_chat("3/0/1", "Релизы backend"), group_chat("3/0/2", "Релизы frontend")]
    with __import__("pytest").raises(ConfigError) as error:
        resolve_watchlist(chats, [(2, "Релизы")])
    assert "Строка 2" in str(error.value)


def test_watch_file_path_explicit_and_env(monkeypatch, tmp_path):
    path, required = watch_file_path(str(tmp_path / "custom.txt"))
    assert path == tmp_path / "custom.txt" and required is True

    monkeypatch.setenv("TELEMOST_WATCH_FILE", str(tmp_path / "env.txt"))
    path, required = watch_file_path()
    assert path == tmp_path / "env.txt" and required is True


def test_watch_file_path_prefers_local_file(monkeypatch, tmp_path):
    monkeypatch.delenv("TELEMOST_WATCH_FILE", raising=False)
    monkeypatch.chdir(tmp_path)
    local = tmp_path / "watch.txt"
    local.write_text("# empty\n", encoding="utf-8")
    path, required = watch_file_path()
    assert path == local and required is False


def test_watch_file_path_default_when_no_local(monkeypatch, tmp_path):
    monkeypatch.delenv("TELEMOST_WATCH_FILE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    path, required = watch_file_path()
    assert path == tmp_path / ".config" / "telemost-reader" / "watch.txt"
    assert required is False
