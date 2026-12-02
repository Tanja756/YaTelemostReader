"""Pick chats by id or name for commands that talk to the live API."""

from __future__ import annotations

from .errors import AmbiguousChatError, NotFoundError
from .models import Chat


def resolve_chat(chats: list[Chat], reference: str) -> Chat:
    """Resolve an exact chat id, an exact name, or a unique substring."""
    reference = reference.strip()
    if not reference:
        raise NotFoundError("Пустая ссылка на чат")
    for chat in chats:
        if chat.chat_id == reference:
            return chat
    lowered = reference.casefold()
    exact = [chat for chat in chats if chat.name.casefold() == lowered]
    if len(exact) == 1:
        return exact[0]
    matches = [chat for chat in chats if lowered in chat.name.casefold()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise NotFoundError(f"Чат «{reference}» не найден. Посмотрите список: telemost-reader chats")
    raise AmbiguousChatError(reference, [f"{chat.name} — {chat.chat_id}" for chat in matches])


def select_chats(chats: list[Chat], *, include_private: bool = False, chat: str | None = None) -> list[Chat]:
    """All groups (optionally private dialogs), or exactly one chat if a reference is given."""
    if chat:
        return [resolve_chat(chats, chat)]
    return [item for item in chats if include_private or item.kind == "group"]
