from __future__ import annotations

import os
import stat

import pytest
from fixtures import BASE, group_chat, message, seeded_store

from telemost_reader.errors import AmbiguousChatError, NotFoundError
from telemost_reader.store import Store


def test_upsert_is_idempotent(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        chat = group_chat()
        store.upsert_conversation(chat)
        items = [message(BASE, "Релиз"), message(BASE + 1, "Релизы")]
        assert store.upsert_messages(items) == 2
        assert store.upsert_messages(items) == 2
        assert len(store.messages(chat.chat_id)) == 2


def test_prefix_search_finds_word_forms_and_threads(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        thread_id = seeded_store(store)
        hits = store.search("релиз")
        assert len(hits) == 3
        assert {hit["conversation_id"] for hit in hits} == {"3/0/100", thread_id}
        assert any("тред" in hit["chat"] for hit in hits)

        group_hits = store.search("релиз", chat_id="3/0/100")
        assert len(group_hits) == 3
        thread_hits = store.search("релиз", chat_id=thread_id)
        assert len(thread_hits) == 2


def test_replace_removes_remote_deletions(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        store.upsert_conversation(group_chat())
        store.upsert_messages([message(BASE, "старое"), message(BASE + 10, "удалённое"), message(BASE + 11, "новое")])
        store.replace_conversation("3/0/100", BASE + 5, [message(BASE + 11, "новое")])
        assert [item.text for item in store.messages("3/0/100")] == ["старое", "новое"]


def test_find_by_id_name_and_substring(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        seeded_store(store)
        assert store.find("3/0/100").name == "Релизы"
        assert store.find("релизы").chat_id == "3/0/100"
        assert store.find("Релиз").chat_id == "3/0/100"
        with pytest.raises(NotFoundError):
            store.find("ничего")


def test_find_ambiguous(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        store.upsert_conversation(group_chat("3/0/1", "Релизы backend"))
        store.upsert_conversation(group_chat("3/0/2", "Релизы frontend"))
        with pytest.raises(AmbiguousChatError) as error:
            store.find("Релизы")
        assert len(error.value.candidates) == 2


def test_prune_and_stats(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        seeded_store(store)
        before = store.stats()
        assert before["messages"] == 5
        result = store.prune(0, dry_run=True)
        assert result["messages"] == 5 and result["deleted"] == 0
        deleted = store.prune(0)
        assert deleted["deleted"] == 5
        assert store.stats()["messages"] == 0


def test_archive_permissions(tmp_path):
    path = tmp_path / "private" / "archive.db"
    with Store(path):
        pass
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_memory_store_has_no_path():
    with Store() as store:
        store.upsert_conversation(group_chat())
        assert store.stats()["path"] == ":memory:"


def test_corrupt_cookie_file_is_reported(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TELEMOST_COOKIE=no-session\n", encoding="utf-8")
    os.chmod(env, 0o600)
    from telemost_reader.auth import load_cookie
    from telemost_reader.errors import ConfigError

    with pytest.raises(ConfigError):
        load_cookie(env)


def test_replace_empty_window_clears_old_rows(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        store.upsert_conversation(group_chat())
        store.upsert_messages([message(BASE, "старое"), message(BASE + 10, "удалённое")])
        assert store.replace_conversation("3/0/100", BASE + 5, []) == 0
        assert [item.text for item in store.messages("3/0/100")] == ["старое"]


def test_reply_reference_survives_roundtrip(tmp_path):
    from telemost_reader.models import ReplyRef

    ref = ReplyRef(BASE, author="Анастасия", author_guid="guid-a", text="Исходное", files=["a.pdf"], seq_no=7)
    with Store(tmp_path / "archive.db") as store:
        store.upsert_conversation(group_chat())
        store.upsert_messages([message(BASE + 10, "Ответ", reply_to=ref)])
        saved = store.messages("3/0/100")[0]
        assert saved.reply_to is not None
        assert saved.reply_to.ts_mcs == BASE
        assert saved.reply_to.author == "Анастасия"
        assert saved.reply_to.text == "Исходное"
        assert saved.reply_to.files == ["a.pdf"]
        assert saved.reply_to.seq_no == 7


def test_migrates_version_one_database(tmp_path):
    import sqlite3

    path = tmp_path / "archive.db"
    with Store(path) as store:
        store.upsert_conversation(group_chat())
        store.upsert_messages([message(BASE, "старое")])
    connection = sqlite3.connect(path)
    for column in (
        "reply_to_ts_mcs",
        "reply_to_author",
        "reply_to_guid",
        "reply_to_text",
        "reply_to_files",
        "reply_to_seq",
        "reply_to_chat_id",
    ):
        connection.execute(f"ALTER TABLE messages DROP COLUMN {column}")
    connection.execute("PRAGMA user_version=1")
    connection.commit()
    connection.close()

    from telemost_reader.models import ReplyRef

    with Store(path) as store:
        store.upsert_messages([message(BASE + 10, "ответ", reply_to=ReplyRef(BASE, author="Анастасия", text="старое"))])
        saved = store.messages("3/0/100")
    assert saved[1].reply_to is not None
    assert saved[1].reply_to.ts_mcs == BASE


def test_raw_payload_is_preserved(tmp_path):
    raw = {
        "ServerMessageInfo": {"Timestamp": BASE, "SeqNo": 42, "Version": 1},
        "ClientMessage": {"Plain": {"Text": {"MessageText": "сырой текст"}}},
        "UnknownField": {"nested": [1, 2, 3]},
    }
    with Store(tmp_path / "archive.db") as store:
        store.upsert_conversation(group_chat())
        store.upsert_messages([message(BASE, "текст", raw=raw)])
        saved = store.messages("3/0/100")[0]
    assert saved.raw == raw
    assert saved.to_dict()["raw"] == raw


def test_important_flag_survives_roundtrip(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        store.upsert_conversation(group_chat())
        store.upsert_messages([message(BASE, "Срочно", is_important=True)])
        saved = store.messages("3/0/100")[0]
    assert saved.is_important is True
    assert saved.to_dict()["important"] is True
