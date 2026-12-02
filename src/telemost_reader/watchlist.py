"""The watch list: a text file with groups to monitor.

One group per line, either a chat id or a name. Blank lines and lines starting
with ``#`` are ignored. An absent or empty file means "all groups".
"""

from __future__ import annotations

import os
from pathlib import Path

from .errors import AmbiguousChatError, ConfigError, NotFoundError
from .models import Chat
from .selection import resolve_chat

DEFAULT_FILE = Path("~/.config/telemost-reader/watch.txt")


def watch_file_path(explicit: str | None = None) -> tuple[Path, bool]:
    """Return ``(path, required)``; ``required`` is True for explicit/env configuration."""
    if explicit:
        return Path(explicit).expanduser(), True
    if env_path := os.environ.get("TELEMOST_WATCH_FILE"):
        return Path(env_path).expanduser(), True
    local = Path.cwd() / "watch.txt"
    if local.is_file():
        return local, False
    return DEFAULT_FILE.expanduser(), False


def read_watchlist(path: Path) -> list[tuple[int, str]]:
    """Return ``(line_number, reference)`` pairs; comments and blanks are skipped."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ConfigError(f"Не удалось прочитать файл групп {path}: {error}") from error
    entries: list[tuple[int, str]] = []
    for number, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        entries.append((number, line.strip("'\"")))
    return entries


def resolve_watchlist(chats: list[Chat], entries: list[tuple[int, str]]) -> list[Chat]:
    """Resolve every reference and return unique chats in file order."""
    selected: list[Chat] = []
    seen: set[str] = set()
    for number, reference in entries:
        try:
            chat = resolve_chat(chats, reference)
        except AmbiguousChatError as error:
            raise ConfigError(f"Строка {number}: {error}") from error
        except NotFoundError as error:
            raise ConfigError(f"Строка {number}: {error}") from error
        if chat.chat_id not in seen:
            seen.add(chat.chat_id)
            selected.append(chat)
    if not selected:
        raise ConfigError("В файле групп нет ни одной существующей группы")
    return selected
