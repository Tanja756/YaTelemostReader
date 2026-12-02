"""Human-readable console rendering (the ``--json`` flag bypasses this module)."""

from __future__ import annotations

from . import style
from .models import Chat, Message
from .timeutil import human


def _plural(count: int, one: str, few: str, many: str) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return one
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return few
    return many


def chat_lines(chat: Chat, color: bool = False) -> list[str]:
    details: list[str] = []
    if chat.members:
        details.append(f"{chat.members} {_plural(chat.members, 'участник', 'участника', 'участников')}")
    if chat.unread:
        details.append(f"{chat.unread} непрочитанных")
    if chat.last_activity:
        details.append(f"последняя активность {chat.last_activity.replace('T', ' ')[:16]}")
    if chat.kind == "private":
        details.append("личный")
    lines = [chat.chat_id]
    if chat.name != chat.chat_id:
        lines.append(f"  {style.group(chat.name, color)}")
    if details:
        lines.append("  " + " · ".join(details))
    return lines


def render_chats(chats: list[Chat], color: bool = False) -> str:
    if not chats:
        return "Чаты не найдены."
    return "\n".join("\n".join(chat_lines(chat, color)) for chat in chats)


def _preview(text: str | None, files: list[str], limit: int = 160) -> str:
    body = " ".join((text or "").split())
    if files:
        body = f"{body} 📎 {', '.join(files)}".strip()
    if len(body) > limit:
        body = body[: limit - 1] + "…"
    return body or "(без текста)"


def _message_lines(
    message: Message,
    indent: str = "",
    *,
    show_reply: bool = True,
    color: bool = False,
) -> list[str]:
    who = message.author or "неизвестный"
    header = style.message_header(human(message.ts_mcs), who, message.is_important, color)
    lines = [f"{indent}{header}"]
    if show_reply and message.reply_to:
        reply = message.reply_to
        lines.append(
            f"{indent}  ↳ ответ на [{human(reply.ts_mcs)}] {reply.author or 'неизвестный'}: "
            f"{_preview(reply.text, reply.files)}"
        )
    if message.text:
        lines.extend(f"{indent}  {line}" for line in message.text.splitlines())
    for quoted in message.quotes:
        lines.append(f"{indent}  ❝ {quoted}")
    for forwarded in message.forwarded:
        lines.append(f"{indent}  ↪ {forwarded}")
    if message.files:
        lines.append(f"{indent}  📎 {', '.join(message.files)}")
    if message.system:
        lines.append(f"{indent}  — {message.system}")
    if message.deleted:
        lines.append(f"{indent}  (удалено)")
    if message.thread_id:
        count = message.reply_count or 0
        suffix = f" · последний {human(message.last_reply_mcs)}" if message.last_reply_mcs else ""
        lines.append(f"{indent}  ↳ тред: {count} {_plural(count, 'ответ', 'ответа', 'ответов')}{suffix}")
    for reply in message.replies or []:
        lines.append("")
        lines.extend(_message_lines(reply, indent + "    ", color=color))
    return lines


def render_messages(messages: list[Message], *, title: str | None = None, color: bool = False) -> str:
    if not messages:
        return (f"{title}\n\n" if title else "") + "Сообщений нет."
    blocks = ["\n".join(_message_lines(message, color=color)) for message in messages]
    body = "\n\n".join(blocks)
    return f"{title}\n\n{body}" if title else body


def render_tree(messages: list[Message], *, title: str | None = None, color: bool = False) -> str:
    """Render reply-to links as a tree; messages whose parent is outside the page stay roots."""
    if not messages:
        return (f"{title}\n\n" if title else "") + "Сообщений нет."
    by_ts = {message.ts_mcs: message for message in messages}
    children: dict[int, list[Message]] = {}
    roots: list[Message] = []
    for message in messages:
        parent = by_ts.get(message.reply_to.ts_mcs) if message.reply_to else None
        if parent is not None and parent is not message:
            children.setdefault(parent.ts_mcs, []).append(message)
        else:
            roots.append(message)

    lines: list[str] = []
    seen: set[int] = set()

    def walk(message: Message, depth: int) -> None:
        if message.ts_mcs in seen:
            return
        seen.add(message.ts_mcs)
        indent = "    " * depth
        block = _message_lines(
            message,
            indent=indent,
            show_reply=bool(message.reply_to and message.reply_to.ts_mcs not in by_ts),
            color=color,
        )
        if depth:
            block[0] = f"{indent}↳ {block[0][len(indent) :]}"
        if lines:
            lines.append("")
        lines.extend(block)
        for child in sorted(children.get(message.ts_mcs, []), key=lambda item: item.ts_mcs):
            walk(child, depth + 1)

    for root in sorted(roots, key=lambda item: item.ts_mcs):
        walk(root, 0)
    body = "\n".join(lines)
    return f"{title}\n\n{body}" if title else body


def render_thread(parent: Message | None, replies: list[Message], color: bool = False) -> str:
    parts: list[str] = []
    if parent:
        parts.append("Родительское сообщение:\n" + "\n".join(_message_lines(parent, color=color)))
    parts.append(f"Ответы ({len(replies)}):")
    if replies:
        parts.append(
            render_tree(replies, color=color)
            if any(reply.reply_to for reply in replies)
            else render_messages(replies, color=color)
        )
    else:
        parts.append("Ответов нет.")
    return "\n\n".join(parts)


def render_search(hits: list[dict], color: bool = False) -> str:
    if not hits:
        return "Ничего не найдено."
    lines: list[str] = []
    for hit in hits:
        when = (hit.get("ts") or "").replace("T", " ")[:16]
        marker = "[!!! ВАЖНОЕ !!!] " if hit.get("important") else ""
        meta = marker + " · ".join(
            part
            for part in [
                style.date(when, color) if when else "",
                hit.get("chat"),
                style.author(hit["author"], color) if hit.get("author") else "",
            ]
            if part
        )
        lines.append(meta)
        snippet = (hit.get("snippet") or "").replace("\n", " ")
        if snippet:
            lines.append(f"  {snippet}")
    return "\n".join(lines)


def render_whoami(me: dict) -> str:
    lines = [f"{me.get('name') or 'без имени'} <{me.get('email') or '—'}>"]
    lines.append(f"uid: {me.get('uid')} · guid: {me.get('guid')}")
    if me.get("organization"):
        lines.append(f"организация: {me['organization']} (id {me.get('organization_id')})")
    return "\n".join(lines)
