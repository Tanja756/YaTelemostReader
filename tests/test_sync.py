from __future__ import annotations

import asyncio

from fixtures import (
    DAY,
    HOUR,
    FakeTelemost,
    group_chat,
    message,
    private_chat,
)

from telemost_reader.errors import TelemostError
from telemost_reader.models import ThreadRef
from telemost_reader.store import Store
from telemost_reader.sync import sync
from telemost_reader.timeutil import now_mcs
from telemost_reader.views import thread_id_for


def _fake() -> FakeTelemost:
    now = now_mcs()
    group = group_chat(last_ts=now - HOUR)
    private = private_chat(last_ts=now - 2 * HOUR)
    starter = message(now - 2 * DAY, "Старт релиза", thread_id="pending", reply_count=1)
    thread_id = thread_id_for(group.chat_id, starter.ts_mcs)
    starter.thread_id = thread_id
    starter.last_reply_mcs = now - HOUR
    root = [starter, message(now - DAY, "Финал релиза")]
    replies = [message(now - DAY + HOUR, "Стенд принял релиз", chat_id=thread_id, author="Пётр")]
    return FakeTelemost(
        [group, private],
        {group.chat_id: root, private.chat_id: [message(now - 2 * HOUR, "Привет", chat_id=private.chat_id)]},
        {thread_id: (starter, replies)},
        active=[ThreadRef(thread_id, now - HOUR)],
    )


def test_sync_group_and_thread(tmp_path):
    fake = _fake()
    with Store(tmp_path / "archive.db") as store:
        report = asyncio.run(sync(fake, store, days=7))
        thread = next(chat for chat in store.conversations() if chat.kind == "thread")
        assert thread.parent_id == "3/0/100"
        assert [item.text for item in store.messages(thread.chat_id)] == ["Стенд принял релиз"]
    assert report.chats == 1
    assert report.threads == 1
    assert report.messages == 3
    assert report.errors == []


def test_sync_can_include_private(tmp_path):
    fake = _fake()
    with Store(tmp_path / "archive.db") as store:
        report = asyncio.run(sync(fake, store, days=7, include_private=True))
        assert store.conversation("42") is not None
        assert len(store.messages("42")) == 1
    assert report.chats == 2


def test_sync_single_chat_by_name(tmp_path):
    fake = _fake()
    with Store(tmp_path / "archive.db") as store:
        report = asyncio.run(sync(fake, store, days=7, chat="Релиз"))
        assert report.chats == 1
        assert store.conversation("42") is None


def test_sync_full_history(tmp_path):
    fake = _fake()
    with Store(tmp_path / "archive.db") as store:
        report = asyncio.run(sync(fake, store, days=0))
    assert report.chats == 1
    assert report.messages == 3


def test_sync_continues_after_chat_error(tmp_path):
    fake = _fake()

    async def broken(conversation_id, since_mcs, *, page=50, is_thread=False):
        raise TelemostError("boom")

    fake.history_since = broken  # type: ignore[method-assign]
    with Store(tmp_path / "archive.db") as store:
        report = asyncio.run(sync(fake, store, days=7, include_threads=False))
    assert report.chats == 0
    assert report.errors and "boom" in report.errors[0]
