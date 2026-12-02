"""Synchronize a time window from Telemost into the local archive."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .client import TelemostClient
from .errors import AuthError, TelemostError
from .models import Chat
from .selection import select_chats
from .store import Store
from .timeutil import iso, now_mcs
from .views import thread_parent_prefix, thread_prefix, thread_title

Progress = Callable[[str], None]


@dataclass(slots=True)
class SyncReport:
    since_mcs: int
    chats: int = 0
    threads: int = 0
    messages: int = 0
    per_chat: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = {
            "since": iso(self.since_mcs) or "вся история",
            "chats": self.chats,
            "threads": self.threads,
            "messages": self.messages,
            "per_chat": self.per_chat,
        }
        if self.errors:
            data["errors"] = self.errors
        return data


async def sync(
    client: TelemostClient,
    store: Store,
    *,
    days: int = 14,
    chat: str | None = None,
    include_private: bool = False,
    include_threads: bool = True,
    progress: Progress | None = None,
) -> SyncReport:
    """Load messages from the last ``days`` days (0 means the whole history).

    Root chats are paged until the window is covered. Threads are listed separately because
    a late reply under an old message does not move the chat's ``LastTsMcs``.
    """
    since = now_mcs() - days * 86400 * 1_000_000 if days > 0 else 0
    report = SyncReport(since_mcs=since)
    say = progress or (lambda _message: None)

    all_chats = await client.chats()
    selected = select_chats(all_chats, include_private=include_private, chat=chat)
    if not selected:
        say("Нет чатов для синхронизации")
        return report

    parent_of_prefix = {thread_prefix(item.chat_id): item for item in all_chats if item.kind == "group"}
    selected_ids = {item.chat_id for item in selected}
    threads: dict[str, Chat] = {}

    def add_thread(thread_id: str, parent: Chat, last_ts: int) -> None:
        if thread_id not in threads:
            threads[thread_id] = Chat(
                chat_id=thread_id,
                name=thread_title(parent.name, thread_id),
                kind="thread",
                parent_id=parent.chat_id,
                last_activity_mcs=last_ts,
            )

    if include_threads:
        say("Ищу активные треды…")
        try:
            active = await client.active_threads(since)
        except TelemostError as error:
            report.errors.append(f"active_threads: {error}")
            active = []
        for ref in active:
            parent = parent_of_prefix.get(thread_parent_prefix(ref.thread_id))
            if parent is not None and parent.chat_id in selected_ids:
                add_thread(ref.thread_id, parent, ref.last_ts_mcs)

    for index, item in enumerate(selected, start=1):
        say(f"[{index}/{len(selected)}] {item.name}")
        store.upsert_conversation(item)
        try:
            messages = await client.history_since(item.chat_id, since)
        except AuthError:
            raise
        except TelemostError as error:
            report.errors.append(f"{item.name}: {error}")
            continue
        store.replace_conversation(item.chat_id, since, messages)
        report.chats += 1
        report.messages += len(messages)
        report.per_chat[item.name] = report.per_chat.get(item.name, 0) + len(messages)
        if include_threads:
            for message in messages:
                if message.thread_id:
                    add_thread(message.thread_id, item, message.last_reply_mcs or message.ts_mcs)

    if threads:
        say(f"Загружаю треды: {len(threads)}")
    for index, thread in enumerate(threads.values(), start=1):
        try:
            replies = await client.history_since(thread.chat_id, since, is_thread=True)
        except AuthError:
            raise
        except TelemostError as error:
            report.errors.append(f"{thread.name}: {error}")
            continue
        existing = store.conversation(thread.chat_id)
        if not replies and existing is None:
            continue  # the thread was listed, but its activity is older than the requested window
        store.upsert_conversation(thread)
        store.replace_conversation(thread.chat_id, since, replies)
        report.threads += 1
        report.messages += len(replies)
        report.per_chat[thread.name] = report.per_chat.get(thread.name, 0) + len(replies)
        if len(threads) > 3 and index % 10 == 0:
            say(f"  треды: {index}/{len(threads)}")

    return report


async def sync_many(
    client: TelemostClient,
    store: Store,
    *,
    days: int,
    chats: list[str],
    include_private: bool,
    include_threads: bool,
    progress: Progress | None = None,
) -> SyncReport:
    """Convenience wrapper for a batch of chat references (used by tests and scripts)."""
    reports = []
    for reference in chats:
        reports.append(
            await sync(
                client,
                store,
                days=days,
                chat=reference,
                include_private=include_private,
                include_threads=include_threads,
                progress=progress,
            )
        )
    if not reports:
        return SyncReport(since_mcs=0)
    combined = reports[0]
    for report in reports[1:]:
        combined.chats += report.chats
        combined.threads += report.threads
        combined.messages += report.messages
        combined.per_chat.update(report.per_chat)
        combined.errors.extend(report.errors)
    return combined
