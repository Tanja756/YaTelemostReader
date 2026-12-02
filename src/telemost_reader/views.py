"""Translate raw Telemost payloads into :class:`Message` and :class:`Chat` objects.

The payload shape is reverse-engineered from the Telemost web client: messages arrive as
``ServerMessage`` records, chats as ``history`` records with ``ChatInfo`` or ``PartnerInfo``.
Every accessor is defensive: a missing optional block must not lose the whole message.
"""

from __future__ import annotations

from .models import Chat, Message, ReplyRef, ThreadRef
from .timeutil import human
from .util import compact


def thread_id_for(chat_id: str, ts_mcs: int) -> str:
    """Build a thread id the way the web client does.

    Group ``N/Y/Z`` becomes ``1NN/Y/Z_<ts>``; a private chat id without slashes becomes
    ``110/0/<chat>_<ts>``. The parent message timestamp is the suffix.
    """
    head, sep, rest = chat_id.partition("/")
    if sep:
        prefix = f"1{int(head):02d}/{rest}"
    else:
        prefix = f"110/0/{chat_id}"
    return f"{prefix}_{ts_mcs}"


def thread_prefix(chat_id: str) -> str:
    """The prefix shared by all threads of a root chat (``3/0/10`` -> ``103/0/10``)."""
    return thread_id_for(chat_id, 0).rsplit("_", 1)[0]


def thread_parent_prefix(thread_id: str) -> str:
    """The prefix of an existing thread id (``103/0/10_<ts>`` -> ``103/0/10``)."""
    return thread_id.rsplit("_", 1)[0]


def thread_title(parent_name: str, thread_id: str) -> str:
    """A readable, unique-ish thread name: the parent time disambiguates threads."""
    _prefix, _sep, suffix = thread_id.rpartition("_")
    if suffix.isdigit():
        return f"{parent_name} › тред {human(int(suffix))}"
    return f"{parent_name} › тред"


def file_names(plain: dict) -> list[str]:
    """Names of single files, images and gallery items attached to a message."""
    names: list[str] = []
    for kind in ("MiscFile", "Image"):
        info = (plain.get(kind) or {}).get("FileInfo") or {}
        if info.get("Name"):
            names.append(info["Name"])
    gallery = plain.get("Gallery") or {}
    for item in gallery.get("Items") or []:
        info = (item.get("Image") or {}).get("FileInfo") or {}
        if info.get("Name"):
            names.append(info["Name"])
    return names


def plain_text(plain: dict) -> str | None:
    """A caption under images lives in ``Gallery.Text``, not in ``Text``."""
    return (plain.get("Text") or {}).get("MessageText") or (plain.get("Gallery") or {}).get("Text")


def _author_name(message: dict) -> str | None:
    return ((message.get("ServerMessageInfo") or {}).get("From") or {}).get("DisplayName")


def reply_ref(forwarded: dict) -> ReplyRef:
    """The quoted original, as Telemost embeds it in ``ForwardedMessages`` for a reply."""
    info = forwarded.get("ServerMessageInfo") or {}
    payload = forwarded.get("Payload") or {}
    author = info.get("From") or {}
    return ReplyRef(
        ts_mcs=int(info.get("Timestamp") or 0),
        author=author.get("DisplayName"),
        author_guid=author.get("Guid"),
        text=plain_text(payload),
        files=file_names(payload),
        seq_no=info.get("SeqNo"),
        chat_id=payload.get("ChatId"),
    )


def forwarded_text(forwarded: dict) -> str:
    """``Author: text [files]``; a forwarded screenshot often carries the whole report."""
    payload = forwarded.get("Payload") or {}
    text, files = plain_text(payload), ", ".join(file_names(payload))
    body = f"{text} [{files}]" if text and files else text or files or "(вложение)"
    author = _author_name(forwarded) or "переслано"
    return f"{author}: {body}"


def system_text(system: dict) -> str | None:
    """Describe participant or title changes as a short human-readable line."""
    if not system:
        return None
    diff = system.get("ParticipantsChangedDiff") or {}
    parts = [f"добавлен участник: {user.get('DisplayName')}" for user in diff.get("AddedUsers") or []]
    parts += [f"удалён участник: {user.get('DisplayName')}" for user in diff.get("RemovedUsers") or []]
    if name := (system.get("ChatInfoDiff") or {}).get("Name"):
        parts.append(f"чат переименован в «{name}»")
    return ", ".join(parts) or "системное событие"


def message_from_server(
    server_message: dict,
    chat_id: str | None = None,
    *,
    is_thread: bool = False,
) -> Message:
    """Normalize one ``ServerMessage``.

    ``chat_id`` is authoritative when the caller knows the conversation (history, sync).
    Thread replies keep ``thread_id=None`` so they are not treated as nested threads;
    a root message with ``ThreadState`` gets the derived thread id.
    """
    info = server_message.get("ServerMessageInfo") or {}
    client = server_message.get("ClientMessage") or {}
    plain = client.get("Plain") or {}
    system = client.get("SystemMessage") or {}
    author = info.get("From") or {}
    ts_mcs = int(info.get("Timestamp") or 0)
    conversation = chat_id or plain.get("ChatId") or system.get("ChatId") or ""

    thread_state = info.get("ThreadState") or {}
    thread_id = None
    if not is_thread and thread_state.get("LastSeqNo"):
        thread_id = thread_id_for(conversation, ts_mcs)

    important = plain.get("IsImportant")
    is_important = important is True or str(important).lower() in {"1", "true", "yes"}

    reply_to: ReplyRef | None = None
    forwarded: list[str] = []
    for item in server_message.get("ForwardedMessages") or []:
        # Type 1/3 is a reply to an earlier message; type 2 is a forward, often from another chat.
        if item.get("Type") in (1, 3) and reply_to is None:
            reply_to = reply_ref(item)
        else:
            forwarded.append(forwarded_text(item))

    return Message(
        chat_id=conversation,
        ts_mcs=ts_mcs,
        author=author.get("DisplayName"),
        author_guid=author.get("Guid"),
        text=plain_text(plain),
        files=file_names(plain),
        quotes=[style["Quote"] for style in plain.get("ForwardedMessageStyles") or [] if style.get("Quote")],
        forwarded=forwarded,
        reply_to=reply_to,
        raw=server_message,
        system=system_text(system),
        deleted=bool(info.get("Deleted")),
        is_important=is_important,
        thread_id=thread_id,
        reply_count=thread_state.get("LastSeqNo"),
        last_reply_mcs=thread_state.get("LastTsMcs"),
    )


def chat_from_history(record: dict) -> Chat:
    """Normalize a chat record from the ``history`` fanout method."""
    info = record.get("ChatInfo") or {}
    partner = record.get("PartnerInfo") or {}
    chat_id = record["ChatId"]
    name = info.get("Name") or partner.get("DisplayName") or chat_id
    last_seq = int(record.get("LastSeqNo") or 0)
    seen_seq = int(record.get("LastSeenByMeSeqNo") or 0)
    return Chat(
        chat_id=chat_id,
        name=name,
        kind="private" if partner else "group",
        description=info.get("Description"),
        members=info.get("MemberCount"),
        unread=max(last_seq - seen_seq, 0),
        muted=bool(record.get("Muted")),
        last_activity_mcs=record.get("LastTsMcs"),
    )


def thread_ref_from_history(record: dict) -> ThreadRef:
    return ThreadRef(thread_id=record["ChatId"], last_ts_mcs=int(record.get("LastTsMcs") or 0))


def user_view(user: dict) -> dict:
    """Compact employee card from ``get_users_data``."""
    employee = user.get("employee_info") or {}
    return compact(
        {
            "guid": user.get("guid"),
            "name": user.get("display_name"),
            "email": user.get("email"),
            "position": employee.get("position"),
            "department": (employee.get("department") or {}).get("name"),
            "robot": user.get("is_robot"),
        }
    )
