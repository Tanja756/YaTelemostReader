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
