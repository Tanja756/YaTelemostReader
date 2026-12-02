"""Poll chats and threads for new messages, persist them, and stream them to the console.

Telemost has no public push channel for a user session, so watch uses short polling.
``interval`` trades freshness against request volume; 30 seconds is a safe default.
Transient network/protocol errors are retried with exponential backoff so a long-running
watch survives dropped Xiva sockets and short outages.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Callable
from typing import TextIO

from . import style
from .client import TelemostClient
from .errors import AuthError, TelemostError
from .models import Chat, Message
from .render import render_messages
from .store import Store
from .timeutil import now_mcs
from .views import thread_parent_prefix, thread_prefix, thread_title

Emitter = Callable[[list[Message], str | None], None]


def _human_emitter(out: TextIO, color: bool) -> Emitter:
    def emit(messages: list[Message], label: str | None) -> None:
        title = style.group(f"=== {label} ===", color) if label else None
        for start in range(0, len(messages), 20):
            chunk = messages[start : start + 20]
            print(render_messages(chunk, title=title, color=color), file=out, flush=True)

    return emit


def _json_emitter(out: TextIO) -> Emitter:
    def emit(messages: list[Message], label: str | None) -> None:
        for message in messages:
            payload = message.to_dict()
            if label:
                payload["chat"] = label
            print(json.dumps(payload, ensure_ascii=False), file=out, flush=True)

    return emit


def _thread_chat(thread_id: str, parent: Chat, last_ts: int) -> Chat:
    return Chat(
        chat_id=thread_id,
        name=thread_title(parent.name, thread_id),
        kind="thread",
        parent_id=parent.chat_id,
        last_activity_mcs=last_ts,
    )


def _report(failures: list[str], delay: float, stream: TextIO) -> None:
    for failure in failures[:5]:
        print(f"[watch] {failure}", file=stream, flush=True)
    if len(failures) > 5:
        print(f"[watch] … и ещё {len(failures) - 5}", file=stream, flush=True)
    print(f"[watch] повтор через {delay:g} с", file=stream, flush=True)


async def watch(
    client: TelemostClient,
    store: Store,
    chats: list[Chat],
    *,
    interval: float = 30,
    once: bool = False,
    include_threads: bool = True,
    limit: int = 50,
    json_mode: bool = False,
    color: bool = False,
    retry_delay: float = 5,
    max_retry_delay: float = 60,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> None:
    """Stream new messages until cancelled (or for a single pass when ``once``)."""
    if not chats:
        raise TelemostError("Нет чатов для наблюдения")
    stream = out or sys.stdout
    error_stream = err or sys.stderr
    emit: Emitter = _json_emitter(stream) if json_mode else _human_emitter(stream, color)
    prefix_to_parent = {thread_prefix(chat.chat_id): chat for chat in chats}
    last: dict[str, int] = {chat.chat_id: store.max_ts(chat.chat_id) or 0 for chat in chats}
    first_pass = True
    thread_since: int | None = None
    attempt = 0
    base_delay = max(retry_delay, 0.01)
    cap_delay = max(max_retry_delay, base_delay)

    while True:
        cycle_start = now_mcs()
        failures: list[str] = []

        for chat in chats:
            try:
                if not last[chat.chat_id]:
                    # No archive yet: show the latest page and set the baseline.
                    messages = await client.history(chat.chat_id, limit=limit)
                else:
                    messages = await client.history_since(chat.chat_id, last[chat.chat_id] + 1)
            except AuthError:
                raise
            except (TelemostError, OSError) as error:
                failures.append(f"{chat.name}: {error}")
                continue
            if messages:
                store.upsert_conversation(chat)
                store.upsert_messages(messages)
                fresh = [message for message in messages if message.ts_mcs > last[chat.chat_id]]
                if fresh:
                    emit(fresh, chat.name)
                    last[chat.chat_id] = max(message.ts_mcs for message in fresh)
                else:
                    last[chat.chat_id] = max(last[chat.chat_id], messages[-1].ts_mcs)

        if include_threads:
            lookback = max(int(interval * 1_000_000 * 3), 600_000_000 if first_pass else 120_000_000)
            if thread_since is None:
                thread_since = cycle_start - lookback
            thread_errors = False
            try:
                active = await client.active_threads(thread_since)
            except AuthError:
                raise
            except (TelemostError, OSError) as error:
                failures.append(f"треды: {error}")
                active = []
                thread_errors = True
            for ref in active:
                parent = prefix_to_parent.get(thread_parent_prefix(ref.thread_id))
                if parent is None:
                    continue
                cutoff = store.max_ts(ref.thread_id) or 0
                since = cutoff + 1 if cutoff else cycle_start - lookback
                try:
                    replies = await client.history_since(ref.thread_id, since, is_thread=True)
                except AuthError:
                    raise
                except (TelemostError, OSError) as error:
                    failures.append(f"{parent.name} › тред: {error}")
                    thread_errors = True
                    continue
                if not replies:
                    continue
                thread = _thread_chat(ref.thread_id, parent, ref.last_ts_mcs)
                store.upsert_conversation(thread)
                store.upsert_messages(replies)
                emit(replies, thread.name)
            if not thread_errors:
                # Keep a two-minute overlap; on errors, retry from the same cursor.
                thread_since = cycle_start - 120_000_000

        if once:
            if failures:
                for failure in failures:
                    print(f"[watch] {failure}", file=error_stream, flush=True)
                raise TelemostError("Не удалось опросить часть чатов")
            return

        first_pass = False
        if failures:
            attempt += 1
            delay = min(base_delay * (2 ** min(attempt - 1, 10)), cap_delay)
            _report(failures, delay, error_stream)
            await asyncio.sleep(delay)
        else:
            attempt = 0
            await asyncio.sleep(interval)
