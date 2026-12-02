from __future__ import annotations

import json

from fixtures import BASE, MINUTE, group_chat, message, seeded_store

from telemost_reader.export import collect, count_messages, render, render_data
from telemost_reader.store import Store


def _data(store, **kwargs):
    chats = [store.find("3/0/100")]
    return collect(store, chats, **kwargs)


def test_markdown_contains_messages_and_thread(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        seeded_store(store)
        text = render(store, [store.find("3/0/100")], fmt="md")
        assert "# Релизы" in text
        assert "Выкатили релиз на стенд" in text
        assert "Стенд принял релизы" in text
        assert "Тред" in text
        assert "Спасибо, закрываю задачу" in text


def test_jsonl_is_flat_and_complete(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        seeded_store(store)
        text = render(store, [store.find("3/0/100")], fmt="jsonl")
        lines = [json.loads(line) for line in text.splitlines()]
        assert len(lines) == 4
        assert {line["conversation_kind"] for line in lines} == {"group", "thread"}
        assert all(line["chat"] == "Релизы" for line in lines)


def test_json_has_nested_threads(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        seeded_store(store)
        payload = json.loads(render(store, [store.find("3/0/100")], fmt="json"))
        assert payload[0]["chat"]["name"] == "Релизы"
        assert payload[0]["messages"]
        assert payload[0]["threads"][0]["messages"]


def test_csv_has_bom_and_rows(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        seeded_store(store)
        text = render(store, [store.find("3/0/100")], fmt="csv")
        assert text.startswith("\ufeff")
        assert "conversation_id,chat,parent_id" in text
        assert len(text.strip().splitlines()) == 5


def test_since_filter(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        seeded_store(store)
        data = collect(store, [store.find("3/0/100")], since_mcs=BASE + 6 * MINUTE)
        assert count_messages(data) == 2
        rendered = render_data(data, "md")
        assert "Проверил релизом" in rendered
        assert "Выкатили релиз" not in rendered


def test_no_threads_option(tmp_path):
    with Store(tmp_path / "archive.db") as store:
        seeded_store(store)
        text = render(store, [store.find("3/0/100")], include_threads=False)
        assert "Стенд принял релизы" not in text


def test_markdown_shows_reply_reference(tmp_path):
    from telemost_reader.models import ReplyRef

    with Store(tmp_path / "archive.db") as store:
        store.upsert_conversation(group_chat())
        store.upsert_messages(
            [
                message(BASE, "Исходная заявка"),
                message(
                    BASE + 10,
                    "Ответ по заявке",
                    reply_to=ReplyRef(BASE, author="Иван Петров", text="Исходная заявка"),
                ),
            ]
        )
        text = render(store, [store.find("3/0/100")], fmt="md")
    assert "↳ ответ на" in text
    assert "Исходная заявка" in text
    assert "Ответ по заявке" in text
