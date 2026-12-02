"""Cookie loading and session parsing.

The server authenticates as the user, so the only secret is the browser's ``Cookie`` header.
It is read from (in order): an explicit env file, ``TELEMOST_COOKIE``, ``TELEMOST_ENV``,
``./.env``, ``~/.config/telemost-reader/.env``, and finally the telemost-mcp config.
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from .errors import ConfigError

DEFAULT_ENV = Path("~/.config/telemost-reader/.env")
LEGACY_ENV = Path("~/.config/telemost-mcp/.env")
COOKIE_KEY = "TELEMOST_COOKIE"
SESSION_RE = re.compile(r"Session_id=[^;]*?\|(\d+)\.")

COOKIE_HINT = (
    "Нужен Cookie авторизованной сессии Яндекса. Откройте telemost.360.yandex.ru, DevTools → Network, "
    "запрос к messenger.360.yandex.ru/api/, скопируйте заголовок Cookie целиком (в нём должен быть Session_id) "
    "и сохраните его в ~/.config/telemost-reader/.env строкой TELEMOST_COOKIE=..."
)


def read_env_value(path: Path, key: str = COOKIE_KEY) -> str | None:
    """Read ``KEY=value`` from a dotenv-like file, ignoring comments and an optional ``export``."""
    if not path.expanduser().is_file():
        return None
    try:
        lines = path.expanduser().read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ConfigError(f"Не удалось прочитать {path}: {error}") from error
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.strip().removeprefix("export ").strip() == key:
            return value.strip().strip("'\"")
    return None


def _validate(cookie: str, source: str) -> str:
    if "Session_id=" not in cookie:
        raise ConfigError(f"В {source} нет Session_id. {COOKIE_HINT}")
    if not SESSION_RE.search(cookie):
        raise ConfigError(
            f"В Cookie из {source} не найден uid (ожидается Session_id=...|1234567890.). "
            "Скопируйте заголовок Cookie целиком, а не только значение Session_id."
        )
    return cookie


def load_cookie(env_file: str | Path | None = None) -> str:
    """Return a validated Cookie header, or raise :class:`ConfigError` with instructions."""
    if env_file:
        path = Path(env_file).expanduser()
        if not path.is_file():
            raise ConfigError(f"Env-файл не найден: {path}")
        cookie = read_env_value(path)
        if not cookie:
            raise ConfigError(f"В {path} нет строки {COOKIE_KEY}=...")
        return _validate(cookie, str(path))

    if cookie := os.environ.get(COOKIE_KEY):
        return _validate(cookie.strip().strip("'\""), "переменной окружения TELEMOST_COOKIE")

    candidates: list[Path] = []
    if env_path := os.environ.get("TELEMOST_ENV"):
        candidates.append(Path(env_path))
    candidates += [Path.cwd() / ".env", DEFAULT_ENV, LEGACY_ENV]

    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.expanduser()
        if resolved in seen:
            continue
        seen.add(resolved)
        if cookie := read_env_value(resolved):
            return _validate(cookie, str(resolved))

    raise ConfigError(COOKIE_HINT)


def session_uid(cookie: str) -> int:
    """Extract the logged-in uid from ``Session_id=...|1234567890.``."""
    match = SESSION_RE.search(cookie)
    if not match:
        raise ConfigError("В Cookie не найден uid (Session_id=...|1234567890.). " + COOKIE_HINT)
    return int(match.group(1))


def cookie_permissions_warning(path: str | Path) -> str | None:
    """Warn when other users can read the file that grants full access to the account."""
    file = Path(path).expanduser()
    try:
        mode = file.stat().st_mode
    except OSError:
        return None
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        return f"Cookie-файл {file} доступен другим пользователям. Выполните: chmod 600 {file}"
    return None
