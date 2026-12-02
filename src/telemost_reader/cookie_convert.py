"""Convert cookie data copied from DevTools into a ``TELEMOST_COOKIE`` line.

DevTools shows cookies in several shapes: a Name/Value table, a ``Cookie:``
request header, a cURL command, or JSON. The converter accepts all of them,
strips quotes, drops empty values, and validates that ``Session_id`` is present.
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from pathlib import Path
from typing import TextIO

from .auth import session_uid
from .errors import ConfigError

NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
ENV_KEY_RE = re.compile(r"^\s*(?:export\s+)?TELEMOST_COOKIE\s*=")
COOKIE_PREFIX_RE = re.compile(r"(?i)^\s*cookie:\s*")


def _clean(value: str) -> str:
    value = value.strip().rstrip(",").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value.strip()


def parse_cookie_header(text: str) -> OrderedDict[str, str]:
    """Parse ``name=value; name=value`` (with or without a leading ``Cookie:``)."""
    text = COOKIE_PREFIX_RE.sub("", text.strip()).strip()
    pairs: OrderedDict[str, str] = OrderedDict()
    for part in text.split(";"):
        name, sep, value = part.partition("=")
        name, value = name.strip(), _clean(value)
        if sep and name and NAME_RE.match(name):
            pairs[name] = value
    return pairs


def _json_pairs(data: object) -> OrderedDict[str, str]:
    pairs: OrderedDict[str, str] = OrderedDict()
    if isinstance(data, dict):
        if "name" in data and "value" in data:
            name, value = str(data["name"]), _clean(str(data["value"]))
            if NAME_RE.match(name) and value:
                pairs[name] = value
            return pairs
        for name, value in data.items():
            if isinstance(value, (str, int, float, bool)):
                cleaned = _clean(str(value))
                if cleaned and NAME_RE.match(str(name)):
                    pairs[str(name)] = cleaned
            elif isinstance(value, (dict, list)):
                # DevTools JSON is often wrapped as {"Куки запроса": {...}}.
                pairs.update(_json_pairs(value))
    elif isinstance(data, list):
        for item in data:
            pairs.update(_json_pairs(item))
    return pairs


def _parse_json(text: str) -> OrderedDict[str, str] | None:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    pairs = _json_pairs(data)
    return pairs or None


def _parse_table(text: str) -> OrderedDict[str, str]:
    pairs: OrderedDict[str, str] = OrderedDict()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower() in {"name value", "name\tvalue"} or line in {"{", "}", "[", "]"}:
            continue

        if "\t" in line:
            name, value = line.split("\t", 1)
        else:
            parts = re.split(r"\s{2,}", line, maxsplit=1)
            if len(parts) == 2:
                name, value = parts
            else:
                match = re.match(r"^([A-Za-z0-9_.\-]+)\s+(.+)$", line)
                if match:
                    name, value = match.group(1), match.group(2)
                else:
                    name, sep, value = line.partition(":")
                    if not sep:
                        name, sep, value = line.partition("=")
                    if not sep:
                        continue

        name = _clean(name)
        value = _clean(value)
        if name and value and NAME_RE.match(name):
            pairs[name] = value
    return pairs


def _normalise_session(pairs: OrderedDict[str, str]) -> OrderedDict[str, str]:
    if "Session_id" not in pairs:
        for key in list(pairs):
            if key.casefold() == "session_id":
                pairs["Session_id"] = pairs.pop(key)
                break
    if "Session_id" not in pairs:
        raise ConfigError(
            "В вставленных данных не найден Session_id. "
            "Скопируйте Cookie из Request Headers целиком, а не только отдельные поля."
        )
    return pairs


def _finish(pairs: OrderedDict[str, str]) -> tuple[str, OrderedDict[str, str]]:
    pairs = _normalise_session(pairs)
    cookie = "; ".join(f"{key}={value}" for key, value in pairs.items())
    try:
        session_uid(cookie)
    except ConfigError as error:
        raise ConfigError(f"Session_id найден, но не удалось извлечь uid: {error}") from error
    return cookie, pairs


def convert(text: str) -> tuple[str, OrderedDict[str, str]]:
    """Return ``(cookie_header, ordered_pairs)`` or raise :class:`ConfigError`."""
    if not text or not text.strip():
        raise ConfigError("Пустой ввод: вставьте Cookie или таблицу Name/Value")

    # If the input is already a .env line, take only its value.
    env_line = re.search(r"(?im)^\s*(?:export\s+)?TELEMOST_COOKIE\s*=\s*(.+)$", text)
    if env_line:
        text = _clean(env_line.group(1))

    # 1) cURL / raw header. The captured tail may contain the closing quote and
    #    a line continuation, so take the first line and trim quotes/backslashes.
    match = re.search(r"(?i)\bcookie:\s*(.+)", text)
    if match:
        header = match.group(1).splitlines()[0].rstrip("'\" \\")
        pairs = parse_cookie_header(header)
        if pairs:
            return _finish(pairs)

    # 2) JSON from DevTools ("Copy all as JSON").
    pairs = _parse_json(text)
    if pairs:
        return _finish(pairs)

    # 3) A single Cookie header line.
    if ";" in text and "=" in text:
        pairs = parse_cookie_header(text)
        if pairs:
            return _finish(pairs)

    # 4) Name/Value table (tabs, two spaces, one space, colon or equals).
    pairs = _parse_table(text)
    if not pairs:
        raise ConfigError(
            "Не удалось разобрать Cookie. Поддерживаются таблица Name/Value, "
            "заголовок Cookie, cURL с -H 'Cookie: ...' и JSON."
        )
    return _finish(pairs)


def read_pasted(stdin: TextIO, prompt: TextIO) -> str:
    """Read a pasted block interactively or all of stdin when piped."""
    if not getattr(stdin, "isatty", lambda: False)():
        return stdin.read()
    print("Вставьте Cookie из DevTools (таблицу, Cookie-заголовок или cURL).", file=prompt)
    print("Пустая строка завершает ввод.", file=prompt)
    lines: list[str] = []
    while True:
        line = stdin.readline()
        if not line:
            break
        if not line.strip():
            if lines:
                break
            continue
        lines.append(line.rstrip("\n"))
    return "\n".join(lines)


def write_env(path: str | Path, cookie: str) -> Path:
    """Write/replace ``TELEMOST_COOKIE`` in an env file, preserving other keys."""
    target = Path(path).expanduser()
    if target.exists() and target.is_dir():
        raise ConfigError(f"Путь указывает на каталог: {target}")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lines: list[str] = []
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if ENV_KEY_RE.match(line):
                continue
            lines.append(line)
    lines.append(f"TELEMOST_COOKIE={cookie}")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    target.chmod(0o600)
    return target
