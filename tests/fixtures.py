"""Raw Telemost payloads shaped like the web client responses (no network involved)."""

from __future__ import annotations

from datetime import UTC, datetime

from telemost_reader.errors import PushError
from telemost_reader.models import Chat, Message, ReplyRef, SendResult, ThreadRef
from telemost_reader.timeutil import now_mcs
from telemost_reader.views import thread_id_for, thread_prefix

BASE = int(datetime(2026, 9, 23, 11, 5, tzinfo=UTC).timestamp() * 1_000_000)
SECOND = 1_000_000
MINUTE = 60 * SECOND
HOUR = 60 * MINUTE
DAY = 24 * HOUR


def recent(days: int = 0, hours: int = 0) -> int:
    return now_mcs() - days * DAY - hours * HOUR


def server_message(
    ts_mcs: int,
    text: str | None = "Выкатили релиз на стенд",
    *,
    author: str = "Иван Петров",
    guid: str = "guid-ivan",
    chat_id: str = "3/0/100",
    replies: int = 0,
    files: list[str] | None = None,
    quote: str | None = None,
    forwarded: str | None = None,
    system: dict | None = None,
    deleted: bool = False,
    important: bool = False,
) -> dict:
    info: dict = {"Timestamp": ts_mcs, "From": {"DisplayName": author, "Guid": guid}}
    if replies:
        info["ThreadState"] = {"LastSeqNo": replies, "LastTsMcs": ts_mcs + HOUR}
    if deleted:
        info["Deleted"] = True

    client: dict = {}
    if system:
        client["SystemMessage"] = {"ChatId": chat_id, **system}
    else:
        plain: dict = {"ChatId": chat_id, "Text": {"MessageText": text}}
        if files:
            plain["MiscFile"] = {"FileInfo": {"Name": files[0]}}
            if len(files) > 1:
                plain["Gallery"] = {"Items": [{"Image": {"FileInfo": {"Name": name}}} for name in files[1:]]}
        if quote:
            plain["ForwardedMessageStyles"] = [{"Quote": quote}]
        if important:
            plain["IsImportant"] = True
        client["Plain"] = plain

    message: dict = {"ServerMessageInfo": info, "ClientMessage": client}
    if forwarded:
        message["ForwardedMessages"] = [
            {
                "Payload": {"Text": {"MessageText": forwarded}},
                "ServerMessageInfo": {"From": {"DisplayName": "Пётр Смирнов"}},
            }
        ]
    return message


def reply_forward(
    ts_mcs: int,
    text: str = "Исходное сообщение",
    *,
    author: str = "Анна Смирнова",
    guid: str = "guid-anastasia",
    chat_id: str = "3/0/100",
    files: list[str] | None = None,
    kind: int = 1,
) -> dict:
    """A ``ForwardedMessages`` item of type 1/3, as Telemost embeds a reply."""
    payload: dict = {"ChatId": chat_id, "PayloadId": "payload-1"}
    if files:
        payload["Gallery"] = {
            "Text": text,
            "Items": [{"Image": {"FileInfo": {"Name": name}}} for name in files],
        }
    else:
        payload["Text"] = {"MessageText": text}
    return {
        "Payload": payload,
        "ServerMessageInfo": {
            "Timestamp": ts_mcs,
            "SeqNo": 100,
            "From": {"DisplayName": author, "Guid": guid},
        },
        "Type": kind,
    }


def chat_record(
    chat_id: str = "3/0/100",
    name: str = "Релизы",
    *,
    members: int = 5,
    last_ts: int = BASE,
    last_seq: int = 10,
    seen_seq: int = 7,
    private: bool = False,
) -> dict:
    record: dict = {
        "ChatId": chat_id,
        "LastTsMcs": last_ts,
        "LastSeqNo": last_seq,
        "LastSeenByMeSeqNo": seen_seq,
        "Muted": False,
    }
    if private:
        record["PartnerInfo"] = {"DisplayName": name}
    else:
        record["ChatInfo"] = {"Name": name, "MemberCount": members, "Description": "Команда релизов"}
    return record


def history_record(chat_id: str, messages: list[dict], *, parent: dict | None = None) -> dict:
    record: dict = {"ChatId": chat_id, "Messages": [{"ServerMessage": message} for message in messages]}
    if parent:
        record["ThreadParentMessage"] = parent
    return record


def group_chat(
    chat_id: str = "3/0/100",
    name: str = "Релизы",
    *,
    last_ts: int = BASE,
    members: int = 5,
    unread: int = 3,
) -> Chat:
    return Chat(
        chat_id=chat_id,
        name=name,
        kind="group",
        description="Команда релизов",
        members=members,
        unread=unread,
        last_activity_mcs=last_ts,
    )


def private_chat(chat_id: str = "42", name: str = "Иван Петров", *, last_ts: int = BASE) -> Chat:
    return Chat(chat_id=chat_id, name=name, kind="private", last_activity_mcs=last_ts)


def message(
    ts_mcs: int,
    text: str = "Выкатили релиз на стенд",
    *,
    chat_id: str = "3/0/100",
    author: str = "Иван Петров",
    guid: str = "guid-ivan",
    thread_id: str | None = None,
    reply_count: int | None = None,
    files: list[str] | None = None,
    reply_to: ReplyRef | None = None,
    raw: dict | None = None,
    is_important: bool = False,
) -> Message:
    return Message(
        chat_id=chat_id,
        ts_mcs=ts_mcs,
        author=author,
        author_guid=guid,
        text=text,
        files=files or [],
        reply_to=reply_to,
        raw=raw,
        is_important=is_important,
        thread_id=thread_id,
        reply_count=reply_count,
        last_reply_mcs=ts_mcs + HOUR if thread_id else None,
    )


def seeded_store(store, *, base: int = BASE) -> str:
    """A group with two messages and one thread; returns the thread id."""
    group = group_chat(last_ts=base + 10 * MINUTE)
    store.upsert_conversation(group)
    thread_id = thread_id_for(group.chat_id, base)
    parent = message(base, "Выкатили релиз на стенд", thread_id=thread_id, reply_count=2)
    reply_one = message(base + 5 * MINUTE, "Стенд принял релизы", chat_id=thread_id, author="Пётр Смирнов")
    reply_two = message(base + 9 * MINUTE, "Проверил релизом, всё ок", chat_id=thread_id, author="Иван Петров")
    later = message(base + 10 * MINUTE, "Спасибо, закрываю задачу", author="Пётр Смирнов")
    store.upsert_messages([parent, reply_one, reply_two, later])

    thread = Chat(
        chat_id=thread_id,
        name=f"{group.name} › тред",
        kind="thread",
        parent_id=group.chat_id,
        last_activity_mcs=base + 9 * MINUTE,
    )
    store.upsert_conversation(thread)
    store.upsert_messages([reply_one, reply_two])

    private = private_chat(last_ts=base + 2 * MINUTE)
    store.upsert_conversation(private)
    store.upsert_messages([message(base + 2 * MINUTE, "Привет", chat_id=private.chat_id, author="Иван")])
    return thread_id


class FakeTelemost:
    """The subset of ``TelemostClient`` used by sync, watch and the CLI."""

    def __init__(
        self,
        chats: list[Chat],
        histories: dict[str, list[Message]] | None = None,
        threads: dict[str, tuple[Message | None, list[Message]]] | None = None,
        active: list[ThreadRef] | None = None,
        info: dict | None = None,
    ):
        self._chats = chats
        self.histories = histories or {}
        self.threads = threads or {}
        self.active = active or []
        self.info = info or {}
        self.me = {
            "uid": 1234567890,
            "guid": "guid-me",
            "name": "Тестовый Пользователь",
            "email": "me@example.com",
            "organization_id": 7,
            "organization": "ООО Тест",
        }
        self.history_calls: list[tuple[str, int | None]] = []
        self.sent: list[dict] = []
        self.deleted: list[tuple[str, int]] = []

    async def __aenter__(self) -> FakeTelemost:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        return None

    async def whoami(self) -> dict:
        return dict(self.me)

    async def chats(self) -> list[Chat]:
        return list(self._chats)

    async def history(
        self,
        conversation_id: str,
        *,
        limit: int = 50,
        before: int | None = None,
        is_thread: bool = False,
    ) -> list[Message]:
        self.history_calls.append((conversation_id, before))
        items = self.histories.get(conversation_id, [])
        if before:
            items = [item for item in items if item.ts_mcs < before]
        return sorted(items, key=lambda item: item.ts_mcs)[-limit:]

    async def history_since(
        self, conversation_id: str, since_mcs: int, *, page: int = 50, is_thread: bool = False
    ) -> list[Message]:
        items = self.histories.get(conversation_id)
        if items is None:
            items = self.threads.get(conversation_id, (None, []))[1]
        return [item for item in sorted(items, key=lambda item: item.ts_mcs) if item.ts_mcs >= since_mcs]

    async def message_at(self, conversation_id: str, ts_mcs: int):
        items = self.histories.get(conversation_id)
        if items is None:
            items = self.threads.get(conversation_id, (None, []))[1]
        return next((item for item in items if item.ts_mcs == ts_mcs), None)

    async def thread(self, thread_id: str, *, limit: int = 50, before: int | None = None):
        return self.threads.get(thread_id, (None, []))

    async def active_threads(self, since_mcs: int) -> list[ThreadRef]:
        return [item for item in self.active if item.last_ts_mcs >= since_mcs]

    async def chat_info(self, chat_id: str) -> dict:
        return {
            "chat_id": chat_id,
            "name": self.info.get("name", "Релизы"),
            "description": self.info.get("description", "Команда релизов"),
            "my_role": "member",
            "members_count": 2,
            "members": [
                {
                    "guid": "guid-ivan",
                    "name": "Иван Петров",
                    "email": "ivan@example.com",
                    "position": "Разработчик",
                    "department": "Backend",
                },
                {"guid": "guid-petr", "name": "Пётр Смирнов", "email": "petr@example.com"},
            ],
        }

    async def search_messages(self, query: str, *, chat_id: str | None = None, limit: int = 50):
        found = [
            item
            for items in self.histories.values()
            for item in items
            if query.casefold() in (item.text or "").casefold()
        ]
        return found[:limit]

    async def send_message(self, chat_id: str, text: str, *, important: bool = False, payload_id=None):
        items = self.histories.setdefault(chat_id, [])
        ts_mcs = max((item.ts_mcs for item in items), default=BASE) + MINUTE
        item = message(
            ts_mcs,
            text,
            chat_id=chat_id,
            author=self.me["name"],
            guid=self.me["guid"],
            is_important=important,
        )
        items.append(item)
        self.sent.append({"chat_id": chat_id, "text": text, "important": important, "payload_id": payload_id})
        return SendResult(chat_id=chat_id, ts_mcs=ts_mcs, seq_no=len(items), version=1)

    async def delete_message(self, chat_id: str, ts_mcs: int):
        for item in self.histories.get(chat_id, []):
            if item.ts_mcs == ts_mcs:
                item.deleted = True
                item.text = None
                self.deleted.append((chat_id, ts_mcs))
                return SendResult(chat_id=chat_id, ts_mcs=ts_mcs, version=2)
        raise PushError(11)


def group_history(*, thread_id: str | None = None, base: int = BASE) -> list[Message]:
    parent = message(base, "Выкатили релиз на стенд", thread_id=thread_id, reply_count=1 if thread_id else None)
    later = message(base + 10 * MINUTE, "Спасибо, закрываю задачу", author="Пётр Смирнов")
    return [parent, later]


def thread_history(thread_id: str, *, base: int = BASE) -> list[Message]:
    return [message(base + 5 * MINUTE, "Стенд принял релиз", chat_id=thread_id, author="Пётр Смирнов")]


__all__ = [
    "BASE",
    "DAY",
    "HOUR",
    "MINUTE",
    "FakeTelemost",
    "chat_record",
    "group_chat",
    "group_history",
    "history_record",
    "message",
    "private_chat",
    "recent",
    "seeded_store",
    "server_message",
    "thread_history",
    "thread_id_for",
    "thread_prefix",
]
