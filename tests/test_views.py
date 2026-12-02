from __future__ import annotations

from fixtures import BASE, HOUR, chat_record, reply_forward, server_message

from telemost_reader.views import (
    chat_from_history,
    message_from_server,
    thread_id_for,
    thread_parent_prefix,
    thread_prefix,
)


def test_message_text_files_quotes_forwarded_and_thread():
    raw = server_message(
        BASE,
        "Выкатили релиз",
        replies=3,
        files=["release.pdf", "screen.png"],
        quote="Предыдущий релиз",
        forwarded="Отчёт от коллег",
    )
    message = message_from_server(raw, "3/0/100")

    assert message.chat_id == "3/0/100"
    assert message.text == "Выкатили релиз"
    assert message.files == ["release.pdf", "screen.png"]
    assert message.quotes == ["Предыдущий релиз"]
    assert message.forwarded == ["Пётр Смирнов: Отчёт от коллег"]
    assert message.thread_id == thread_id_for("3/0/100", BASE)
    assert message.reply_count == 3
    assert message.last_reply_mcs == BASE + HOUR
    assert message.author == "Иван Петров"
    assert message.author_guid == "guid-ivan"


def test_thread_replies_are_not_nested_threads():
    raw = server_message(BASE + 5 * 60, "Ответ", replies=2)
    reply = message_from_server(raw, "103/0/100_123", is_thread=True)
    assert reply.thread_id is None


def test_gallery_caption_is_message_text():
    raw = server_message(BASE, None)
    raw["ClientMessage"]["Plain"] = {
        "ChatId": "3/0/100",
        "Gallery": {"Text": "Подпись к скриншоту", "Items": []},
    }
    message = message_from_server(raw)
    assert message.text == "Подпись к скриншоту"


def test_system_message_describes_changes():
    raw = server_message(
        BASE,
        None,
        system={
            "ParticipantsChangedDiff": {
                "AddedUsers": [{"DisplayName": "Анна"}],
                "RemovedUsers": [{"DisplayName": "Олег"}],
            },
            "ChatInfoDiff": {"Name": "Новые релизы"},
        },
    )
    message = message_from_server(raw)
    assert message.text is None
    assert "добавлен участник: Анна" in message.system
    assert "удалён участник: Олег" in message.system
    assert "чат переименован в «Новые релизы»" in message.system


def test_deleted_flag():
    message = message_from_server(server_message(BASE, None, deleted=True))
    assert message.deleted is True


def test_chat_group_and_private():
    group = chat_from_history(chat_record(members=12, last_seq=20, seen_seq=15))
    assert group.kind == "group"
    assert group.name == "Релизы"
    assert group.members == 12
    assert group.unread == 5

    private = chat_from_history(chat_record(chat_id="42", name="Иван", private=True))
    assert private.kind == "private"
    assert private.name == "Иван"


def test_thread_id_layout():
    assert thread_id_for("3/0/100", 123) == "103/0/100_123"
    assert thread_id_for("12/0/5", 123) == "112/0/5_123"
    assert thread_id_for("12345", 123) == "110/0/12345_123"
    assert thread_prefix("3/0/100") == "103/0/100"
    assert thread_parent_prefix("103/0/100_123") == "103/0/100"


def test_reply_is_extracted_from_forwarded_payload():
    raw = server_message(BASE + 120, "Ответ на заявку")
    raw["ForwardedMessages"] = [reply_forward(BASE, "Исходная заявка", files=["scheme.pdf"])]
    message = message_from_server(raw, "3/0/100")

    assert message.reply_to is not None
    assert message.reply_to.ts_mcs == BASE
    assert message.reply_to.author == "Анна Смирнова"
    assert message.reply_to.text == "Исходная заявка"
    assert message.reply_to.files == ["scheme.pdf"]
    assert message.reply_to.seq_no == 100
    assert message.forwarded == []
    assert message.to_dict()["reply_to"]["ts_mcs"] == BASE


def test_forward_from_another_chat_is_not_a_reply():
    raw = server_message(BASE + 120, "Переслал коллегам")
    raw["ForwardedMessages"] = [reply_forward(BASE, "Из другого чата", chat_id="9/0/other", kind=2)]
    message = message_from_server(raw, "3/0/100")

    assert message.reply_to is None
    assert message.forwarded == ["Анна Смирнова: Из другого чата"]


def test_important_flag_is_parsed():
    message = message_from_server(server_message(BASE, "Срочно", important=True), "3/0/100")
    assert message.is_important is True
    assert message.to_dict()["important"] is True

    ordinary = message_from_server(server_message(BASE, "Обычное"), "3/0/100")
    assert ordinary.is_important is False
    assert "important" not in ordinary.to_dict()
