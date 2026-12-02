"""Exceptions with messages that tell the user what to do next."""

from __future__ import annotations


class TelemostError(RuntimeError):
    """Base error for configuration, protocol and API failures."""


class ConfigError(TelemostError):
    """No cookie, unreadable env file, invalid database path."""


class AuthError(TelemostError):
    """The Yandex session is missing, expired, or lacks access."""


class NotFoundError(TelemostError):
    """A chat, thread or conversation was not found."""


PUSH_STATUS_NAMES = {
    0: "UNCOMMMITED",
    1: "FULLY_COMMITTED",
    2: "UNIPROXY_COMMITTED",
    3: "FAILED",
    4: "NO_SUCH_CHAT",
    5: "NOT_LEADING",
    6: "FOREIGN_PARTITION",
    7: "SENDER_NOT_IN_CHAT",
    8: "DUPLICATE",
    9: "POSTPROC_COMMITTED",
    10: "KIKIMR_WRITE_FAILED",
    11: "MESSAGE_NOT_FOUND",
    12: "DEQUEUED_AFTER_ERROR",
    13: "BAD_REQUEST",
    14: "FILESHARE_FAILED",
    15: "NO_PERMISSION",
    16: "CONFLICT",
    17: "NO_SUCH_USER",
    18: "THROTTLED",
    19: "BANNED",
    20: "BLACKLISTED",
    21: "NOT_FOUND",
    22: "SPAM_DETECTED",
    23: "RATE_LIMIT_EXCEEDED",
    24: "BLOCKED_BY_PRIVACY_SETTINGS",
    25: "PUSH_UNAUTHORIZED",
}

PUSH_STATUS_HINTS = {
    4: "Чат не найден или больше недоступен.",
    7: "Вы не участник этого чата.",
    8: "Сообщение с таким PayloadId уже отправлено.",
    11: "Сообщение не найдено — возможно, оно уже удалено.",
    13: "Сервер счёл запрос некорректным.",
    15: "Недостаточно прав для записи в этот чат.",
    16: "Конфликт версий — обновите историю чата.",
    18: "Слишком много запросов, попробуйте позже.",
    19: "Аккаунт заблокирован в этом чате.",
    20: "Вы в чёрном списке этого чата.",
    22: "Сработала антиспам-проверка.",
    23: "Превышен лимит запросов, попробуйте позже.",
    24: "Получатель ограничил приём сообщений настройками приватности.",
    25: "Сессия не авторизована — обновите Cookie.",
}


class PushError(TelemostError):
    """The server answered a ``push`` call with a non-success status."""

    def __init__(self, status: int, response: dict | None = None):
        self.status = status
        self.response = response or {}
        name = PUSH_STATUS_NAMES.get(status, f"STATUS_{status}")
        hint = PUSH_STATUS_HINTS.get(status, "Повторите позже или проверьте чат.")
        super().__init__(f"Сервер не принял запись: {name} (код {status}). {hint}")


class AmbiguousChatError(TelemostError):
    """A chat reference matched several chats."""

    def __init__(self, reference: str, candidates: list[str]):
        self.reference = reference
        self.candidates = candidates
        preview = "\n".join(f"  • {name}" for name in candidates[:15])
        more = f"\n  … и ещё {len(candidates) - 15}" if len(candidates) > 15 else ""
        message = (
            f"По запросу «{reference}» найдено несколько чатов:\n{preview}{more}\n"
            "Уточните название или укажите chat_id."
        )
        super().__init__(message)
