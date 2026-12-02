"""Export the local archive to Markdown, JSONL, JSON or CSV."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from itertools import groupby

from .models import Chat, Message
from .store import Store
from .timeutil import clock, day, human

FORMATS = ("md", "jsonl", "json", "csv")


@dataclass(slots=True)
class ConversationExport:
    chat: Chat
    messages: list[Message]
    threads: list[tuple[Chat, list[Message]]]


def collect(
    store: Store,
    chats: list[Chat],
    *,
    since_mcs: int | None = None,
    include_threads: bool = True,
) -> list[ConversationExport]:
    """Read selected conversations and (optionally) their threads into memory."""
    result: list[ConversationExport] = []
    for chat in chats:
        messages = store.messages(chat.chat_id, since_mcs=since_mcs)
        threads: list[tuple[Chat, list[Message]]] = []
        if include_threads and chat.kind == "group":
            for thread in store.threads_of(chat.chat_id):
                replies = store.messages(thread.chat_id, since_mcs=since_mcs)
                if replies:
                    threads.append((thread, replies))
        result.append(ConversationExport(chat=chat, messages=messages, threads=threads))
    return result


def render(
    store: Store,
    chats: list[Chat],
    *,
    fmt: str = "md",
    since_mcs: int | None = None,
    include_threads: bool = True,
) -> str:
    data = collect(store, chats, since_mcs=since_mcs, include_threads=include_threads)
    return render_data(data, fmt)


def render_data(data: list[ConversationExport], fmt: str = "md") -> str:
    if fmt not in FORMATS:
        raise ValueError(f"Неизвестный формат: {fmt}")
    if fmt == "md":
        return _markdown(data)
    if fmt == "jsonl":
        return _jsonl(data)
    if fmt == "json":
        return _json(data)
    return _csv(data)


def count_messages(data: list[ConversationExport]) -> int:
    return sum(len(item.messages) + sum(len(replies) for _, replies in item.threads) for item in data)


def _message_meta(message: Message) -> str:
    """One-line author/time header used in Markdown."""
    author = message.author or "неизвестный"
    marker = "[!!! ВАЖНОЕ !!!] " if message.is_important else ""
    return f"**{marker}{clock(message.ts_mcs)} · {author}**"


def _reply_preview(message: Message) -> str:
    reply = message.reply_to
    if reply is None:
        return ""
    text = " ".join((reply.text or "").split())
    if reply.files:
        text = f"{text} 📎 {', '.join(reply.files)}".strip()
    if len(text) > 160:
        text = text[:159] + "…"
    return text or "(без текста)"


def _message_body(message: Message, *, quote: bool = False) -> list[str]:
    prefix = "> " if quote else ""
    lines: list[str] = []
    if message.reply_to:
        reply = message.reply_to
        lines.append(
            f"{prefix}> ↳ ответ на [{human(reply.ts_mcs)}] {reply.author or 'неизвестный'}: {_reply_preview(message)}"
        )
    if message.text:
        lines.extend(f"{prefix}{line}" if line else prefix.rstrip() for line in message.text.splitlines())
    for quoted in message.quotes:
        lines.append(f"{prefix}> {quoted}")
    for forwarded in message.forwarded:
        lines.append(f"{prefix}↪ {forwarded}")
    if message.files:
        lines.append(f"{prefix}📎 {', '.join(message.files)}")
    if message.system:
        lines.append(f"{prefix}_{message.system}_")
    if message.deleted and not lines:
        lines.append(f"{prefix}_(удалено)_")
    return lines


def _markdown(data: list[ConversationExport]) -> str:
    out: list[str] = []
    for conversation in data:
        chat = conversation.chat
        out.append(f"# {chat.name}")
        out.append("")
        meta = [f"`{chat.chat_id}`"]
        if chat.members:
            meta.append(f"{chat.members} участников")
        if chat.description:
            meta.append(chat.description)
        out.append(" · ".join(meta))
        out.append("")

        rendered_threads: set[str] = set()
        messages_by_day = groupby(conversation.messages, key=lambda message: day(message.ts_mcs))
        for date, messages in messages_by_day:
            out.append(f"## {date}")
            out.append("")
            for message in messages:
                out.append(_message_meta(message))
                out.append("")
                body = _message_body(message)
                out.extend(body)
                if body:
                    out.append("")
                thread = next((item for item in conversation.threads if item[0].chat_id == message.thread_id), None)
                if thread is not None:
                    rendered_threads.add(thread[0].chat_id)
                    out.extend(_markdown_thread(*thread))
        for thread, replies in conversation.threads:
            if thread.chat_id not in rendered_threads:
                out.append(f"## {thread.name}")
                out.append("")
                out.extend(_markdown_thread(thread, replies, heading=False))
        if not conversation.messages and not conversation.threads:
            out.append("_Нет сообщений за выбранный период._")
            out.append("")
        out.append("---")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def _markdown_thread(thread: Chat, replies: list[Message], *, heading: bool = True) -> list[str]:
    lines: list[str] = []
    if heading:
        lines.append(f"**Тред · {len(replies)}**")
    else:
        lines.append(f"**{thread.name} · {len(replies)}**")
    lines.append("")
    for reply in replies:
        lines.append(f"> **{human(reply.ts_mcs)} · {reply.author or 'неизвестный'}**")
        body = _message_body(reply, quote=True)
        lines.extend(body)
        lines.append(">")
    if lines and lines[-1] == ">":
        lines.pop()
    lines.append("")
    return lines


def _jsonl(data: list[ConversationExport]) -> str:
    lines: list[str] = []
    for conversation in data:
        chat = conversation.chat
        for message in conversation.messages:
            payload = {"chat": chat.name, "conversation_kind": chat.kind, **message.to_dict()}
            lines.append(json.dumps(payload, ensure_ascii=False))
        for _thread, replies in conversation.threads:
            for reply in replies:
                payload = {
                    "chat": chat.name,
                    "conversation_kind": "thread",
                    "thread_parent": chat.chat_id,
                    **reply.to_dict(),
                }
                lines.append(json.dumps(payload, ensure_ascii=False))
    return "\n".join(lines) + ("\n" if lines else "")


def _json(data: list[ConversationExport]) -> str:
    payload = [
        {
            "chat": conversation.chat.to_dict(),
            "messages": [message.to_dict() for message in conversation.messages],
            "threads": [
                {"chat": thread.to_dict(), "messages": [reply.to_dict() for reply in replies]}
                for thread, replies in conversation.threads
            ],
        }
        for conversation in data
    ]
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _csv(data: list[ConversationExport]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "conversation_id",
            "chat",
            "parent_id",
            "ts",
            "author",
            "text",
            "files",
            "quotes",
            "forwarded",
            "system",
            "thread_id",
            "deleted",
            "important",
            "reply_to_ts",
            "reply_to_author",
            "reply_to_text",
        ]
    )
    for conversation in data:
        chat = conversation.chat
        for message in conversation.messages:
            writer.writerow(_csv_row(chat, message, chat.chat_id))
        for thread, replies in conversation.threads:
            for reply in replies:
                writer.writerow(_csv_row(chat, reply, thread.chat_id))
    return "\ufeff" + buffer.getvalue()


def _csv_row(chat: Chat, message: Message, conversation_id: str) -> list[str]:
    return [
        conversation_id,
        chat.name,
        chat.chat_id if conversation_id != chat.chat_id else "",
        message.ts or "",
        message.author or "",
        message.text or "",
        " | ".join(message.files),
        " | ".join(message.quotes),
        " | ".join(message.forwarded),
        message.system or "",
        message.thread_id or "",
        "1" if message.deleted else "0",
        "1" if message.is_important else "0",
        message.reply_to.ts if message.reply_to else "",
        message.reply_to.author if message.reply_to else "",
        message.reply_to.text if message.reply_to else "",
    ]
