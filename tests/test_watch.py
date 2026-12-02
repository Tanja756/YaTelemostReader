from __future__ import annotations

import asyncio
import io
from contextlib import suppress

import pytest
from fixtures import HOUR, FakeTelemost, group_chat, message, thread_history

from telemost_reader.errors import AuthError, TelemostError
from telemost_reader.models import ThreadRef
from telemost_reader.store import Store
from telemost_reader.timeutil import now_mcs
from telemost_reader.views import thread_id_for
from telemost_reader.watch import watch


def test_first_pass_shows_latest_and_recent_thread(tmp_path):
    now = now_mcs()
    group = group_chat(last_ts=now)
    starter = message(now - HOUR, "Старт", thread_id="pending", reply_count=1)
    thread_id = thread_id_for(group.chat_id, starter.ts_mcs)
    starter.thread_id = thread_id
    fake = FakeTelemost(
        [group],
        {group.chat_id: [starter]},
        {thread_id: (starter, thread_history(thread_id, base=now - 8 * 60 * 1_000_000))},
        active=[ThreadRef(thread_id, now - 5 * 60 * 1_000_000)],
    )
    out = io.StringIO()
    with Store(tmp_path / "archive.db") as store:
        asyncio.run(
            watch(
                fake,
                store,
                [group],
                interval=30,
                once=True,
                include_threads=True,
                out=out,
            )
        )
        assert store.conversation(thread_id) is not None
        assert len(store.messages(thread_id)) == 1
    assert "Старт" in out.getvalue()
    assert "Стенд принял релиз" in out.getvalue()


def test_second_pass_prints_only_new_messages(tmp_path):
    now = now_mcs()
    group = group_chat(last_ts=now)
    fake = FakeTelemost([group], {group.chat_id: [message(now - HOUR, "Первое")]})
    with Store(tmp_path / "archive.db") as store:
        first = io.StringIO()
        asyncio.run(watch(fake, store, [group], once=True, out=first))
        assert "Первое" in first.getvalue()

        fake.histories[group.chat_id].append(message(now - 60 * 1_000_000, "Второе"))
        second = io.StringIO()
        asyncio.run(watch(fake, store, [group], once=True, out=second))
        assert "Второе" in second.getvalue()
        assert "Первое" not in second.getvalue()
        assert len(store.messages(group.chat_id)) == 2


def test_new_reply_is_stored_and_rendered_in_tree(tmp_path):
    import io

    from telemost_reader.cli import main
    from telemost_reader.models import ReplyRef

    now = now_mcs()
    group = group_chat(last_ts=now)
    root = message(now - 2 * HOUR, "Исходная заявка")
    fake = FakeTelemost([group], {group.chat_id: [root]})
    db = tmp_path / "archive.db"

    with Store(db) as store:
        asyncio.run(watch(fake, store, [group], once=True, out=io.StringIO()))
        reply = message(
            now - HOUR,
            "Ответ на заявку",
            reply_to=ReplyRef(root.ts_mcs, author=root.author, text=root.text),
        )
        fake.histories[group.chat_id].append(reply)
        asyncio.run(watch(fake, store, [group], once=True, out=io.StringIO()))
        saved = store.messages(group.chat_id)
        assert saved[-1].reply_to is not None
        assert saved[-1].reply_to.ts_mcs == root.ts_mcs

    out = io.StringIO()
    assert main(["read", "Релизы", "--archive", "--limit", "1", "--db", str(db)], stdout=out) == 0
    assert "Исходная заявка" in out.getvalue()
    assert "    ↳ [" in out.getvalue()


class FlakyTelemost(FakeTelemost):
    def __init__(self, *args, failures: int = 1, **kwargs):
        super().__init__(*args, **kwargs)
        self.failures = failures

    async def history(self, conversation_id, *, limit=50, before=None, is_thread=False):
        if self.failures:
            self.failures -= 1
            raise TelemostError("временная сетевая ошибка")
        return await super().history(conversation_id, limit=limit, before=before, is_thread=is_thread)


class AuthBrokenTelemost(FakeTelemost):
    async def history(self, conversation_id, *, limit=50, before=None, is_thread=False):
        raise AuthError("cookie expired")


def test_watch_retries_transient_errors(tmp_path):
    now = now_mcs()
    group = group_chat(last_ts=now)
    fake = FlakyTelemost([group], {group.chat_id: [message(now - HOUR, "После сбоя")]}, failures=1)
    err = io.StringIO()

    async def scenario():
        with Store(tmp_path / "archive.db") as store:
            task = asyncio.create_task(
                watch(
                    fake,
                    store,
                    [group],
                    interval=0.01,
                    retry_delay=0.01,
                    max_retry_delay=0.02,
                    err=err,
                )
            )
            try:
                for _ in range(100):
                    if store.messages(group.chat_id):
                        break
                    await asyncio.sleep(0.01)
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            return store.messages(group.chat_id)

    messages = asyncio.run(scenario())
    assert [item.text for item in messages] == ["После сбоя"]
    assert "временная сетевая ошибка" in err.getvalue()
    assert "повтор через" in err.getvalue()


def test_watch_stops_on_auth_error(tmp_path):
    now = now_mcs()
    group = group_chat(last_ts=now)
    fake = AuthBrokenTelemost([group], {group.chat_id: []})
    with Store(tmp_path / "archive.db") as store, pytest.raises(AuthError):
        asyncio.run(watch(fake, store, [group], once=True))


def test_watch_once_reports_failure_instead_of_hanging(tmp_path):
    now = now_mcs()
    group = group_chat(last_ts=now)
    fake = FlakyTelemost([group], {group.chat_id: [message(now - HOUR, "Позже")]}, failures=1)
    with Store(tmp_path / "archive.db") as store, pytest.raises(TelemostError):
        asyncio.run(watch(fake, store, [group], once=True))
