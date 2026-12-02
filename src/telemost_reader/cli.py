"""Command-line interface for telemost-reader."""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TextIO

import httpx

from . import __version__, style
from .auth import DEFAULT_ENV, cookie_permissions_warning
from .client import TelemostClient
from .cookie_convert import convert, read_pasted, write_env
from .errors import ConfigError, TelemostError
from .export import collect, count_messages, render_data
from .models import Message
from .render import (
    render_chats,
    render_messages,
    render_search,
    render_thread,
    render_tree,
    render_whoami,
)
from .selection import resolve_chat, select_chats
from .store import Store, default_db_path
from .sync import sync
from .timeutil import now_mcs, to_mcs
from .views import thread_parent_prefix, thread_prefix
from .watch import watch
from .watchlist import read_watchlist, resolve_watchlist, watch_file_path

LIVE_COMMANDS = {"whoami", "chats", "read", "thread", "info", "sync", "search", "watch", "send"}


def _add_common(parser: argparse.ArgumentParser, *, defaults: bool) -> None:
    """Let global flags also appear after the subcommand."""
    suppress = argparse.SUPPRESS
    parser.add_argument(
        "--db",
        default=str(default_db_path()) if defaults else suppress,
        metavar="PATH",
        help="Путь к архиву SQLite (по умолчанию ~/.local/share/telemost-reader/archive.db).",
    )
    parser.add_argument(
        "--env",
        default=None if defaults else suppress,
        metavar="PATH",
        help="Env-файл с TELEMOST_COOKIE (по умолчанию ~/.config/telemost-reader/.env).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=False if defaults else suppress,
        help="Машинный вывод JSON (для watch — JSONL).",
    )
    parser.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default="auto" if defaults else suppress,
        help="Цветной вывод: auto (только в терминале), always, never.",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="telemost-reader",
        description=(
            "Чтение и отправка сообщений в чатах Яндекс Телемоста от имени пользователя, "
            "с локальным архивом и экспортом."
        ),
        epilog=(
            "Примеры:\n"
            "  telemost-reader chats\n"
            '  telemost-reader read "Релизы" --limit 100\n'
            "  telemost-reader sync --days 30\n"
            '  telemost-reader search "PROJ-123"\n'
            '  telemost-reader export --chat "Релизы" --format md -o релизы.md\n'
            '  telemost-reader send "Релизы" "Выкатили 2026.12" --dry-run'
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    _add_common(parser, defaults=True)
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="КОМАНДА")

    whoami = subparsers.add_parser("whoami", help="Показать текущего пользователя.")
    _add_common(whoami, defaults=False)
    whoami.set_defaults(handler="whoami")

    cookie = subparsers.add_parser(
        "cookie-convert",
        aliases=["cookie"],
        help="Интерактивно преобразовать Cookie из DevTools в TELEMOST_COOKIE.",
    )
    cookie.add_argument(
        "--write",
        metavar="PATH",
        help="Записать TELEMOST_COOKIE в env-файл (например, .env) с правами 600.",
    )
    cookie.add_argument(
        "--input",
        metavar="PATH",
        help="Прочитать вставку из файла вместо интерактивного ввода.",
    )
    cookie.set_defaults(handler="cookie-convert")

    chats = subparsers.add_parser("chats", help="Список групповых чатов.")
    _add_common(chats, defaults=False)
    chats.add_argument("-q", "--query", help="Подстрока названия без учёта регистра.")
    chats.add_argument("-a", "--all", action="store_true", help="Показать и личные диалоги.")
    chats.add_argument("-n", "--limit", type=int, default=50, help="Сколько чатов показать (по умолчанию 50).")
    chats.add_argument(
        "--archive", action="store_true", help="Читать список из локального архива, без обращения к API."
    )
    chats.add_argument("--threads", action="store_true", help="С --archive: показать и треды.")
    chats.set_defaults(handler="chats")

    read = subparsers.add_parser("read", help="Прочитать последние сообщения чата (live).")
    _add_common(read, defaults=False)
    read.add_argument("chat", help="chat_id или часть названия.")
    read.add_argument("-n", "--limit", type=int, default=50, help="Размер страницы (по умолчанию 50).")
    read.add_argument("--before", help="Листать назад: ts_mcs самого старого сообщения или ISO 8601.")
    read.add_argument("--no-threads", action="store_true", help="Не подгружать ответы в тредах.")
    read.add_argument("--flat", action="store_true", help="Плоский хронологический список вместо дерева ответов.")
    read.add_argument("--archive", action="store_true", help="Читать из локального архива, без обращения к API.")
    read.set_defaults(handler="read")

    send_cmd = subparsers.add_parser("send", help="Отправить текстовое сообщение в чат (live).")
    _add_common(send_cmd, defaults=False)
    send_cmd.add_argument("chat", help="chat_id или часть названия.")
    send_cmd.add_argument("text", nargs="+", metavar="ТЕКСТ", help="Текст сообщения.")
    send_cmd.add_argument("--important", action="store_true", help="Пометить сообщение как важное.")
    send_cmd.add_argument("--dry-run", action="store_true", help="Показать, что будет отправлено, и выйти.")
    send_cmd.add_argument("-y", "--yes", action="store_true", help="Не спрашивать подтверждение.")
    send_cmd.add_argument("--no-archive", action="store_true", help="Не сохранять отправленное в локальный архив.")
    send_cmd.set_defaults(handler="send")

    thread = subparsers.add_parser("thread", help="Прочитать тред по thread_id.")
    _add_common(thread, defaults=False)
    thread.add_argument("thread_id", help="thread.id из сообщения.")
    thread.add_argument("-n", "--limit", type=int, default=50, help="Размер страницы (по умолчанию 50).")
    thread.add_argument("--before", help="Листать назад: ts_mcs самого старого ответа или ISO 8601.")
    thread.set_defaults(handler="thread")

    info = subparsers.add_parser("info", help="Участники и описание чата (live).")
    _add_common(info, defaults=False)
    info.add_argument("chat", help="chat_id или часть названия.")
    info.set_defaults(handler="info")

    sync_cmd = subparsers.add_parser("sync", help="Загрузить переписку в локальный архив.")
    _add_common(sync_cmd, defaults=False)
    sync_cmd.add_argument(
        "-d", "--days", type=int, default=14, help="Глубина в днях; 0 — вся история (по умолчанию 14)."
    )
    sync_cmd.add_argument("-c", "--chat", help="Только один чат: chat_id или часть названия.")
    sync_cmd.add_argument("-a", "--all", action="store_true", help="Включить личные диалоги.")
    sync_cmd.add_argument("--no-threads", action="store_true", help="Не загружать ответы в тредах.")
    sync_cmd.set_defaults(handler="sync")

    search = subparsers.add_parser("search", help="Поиск по архиву или на сервере.")
    _add_common(search, defaults=False)
    search.add_argument("query", help="Слова запроса; в архиве ищутся как префиксы.")
    search.add_argument("-c", "--chat", help="Ограничить одним чатом (id или часть названия).")
    search.add_argument("-n", "--limit", type=int, default=50, help="Сколько совпадений вернуть.")
    search.add_argument("--remote", action="store_true", help="Искать на сервере, а не в архиве.")
    search.set_defaults(handler="search")

    export = subparsers.add_parser("export", help="Выгрузить архив в Markdown, JSONL, JSON или CSV.")
    _add_common(export, defaults=False)
    export.add_argument("-c", "--chat", help="Чат или тред; без него выгружаются все группы.")
    export.add_argument("-f", "--format", choices=("md", "jsonl", "json", "csv"), default="md", help="Формат.")
    export.add_argument("-o", "--out", default="-", help="Файл назначения; - означает stdout (по умолчанию).")
    export.add_argument("-d", "--days", type=int, default=0, help="Только последние N дней; 0 — всё (по умолчанию).")
    export.add_argument("-a", "--all", action="store_true", help="Включить личные диалоги.")
    export.add_argument("--no-threads", action="store_true", help="Не включать ответы в тредах.")
    export.set_defaults(handler="export")

    watch_cmd = subparsers.add_parser("watch", help="Следить за новыми сообщениями и писать их в архив.")
    _add_common(watch_cmd, defaults=False)
    watch_cmd.add_argument("-c", "--chat", help="Только один чат: chat_id или часть названия.")
    watch_cmd.add_argument("-i", "--interval", type=float, default=30, help="Период опроса в секундах.")
    watch_cmd.add_argument("--once", action="store_true", help="Один проход и выход.")
    watch_cmd.add_argument("-n", "--limit", type=int, default=50, help="Размер первой страницы.")
    watch_cmd.add_argument("-a", "--all", action="store_true", help="Включить личные диалоги.")
    watch_cmd.add_argument("--no-threads", action="store_true", help="Не следить за тредами.")
    watch_cmd.add_argument(
        "--retry-delay",
        type=float,
        default=5.0,
        metavar="SEC",
        help="Начальная пауза перед повтором после сетевой ошибки (по умолчанию 5).",
    )
    watch_cmd.add_argument(
        "--max-retry-delay",
        type=float,
        default=60.0,
        metavar="SEC",
        help="Максимальная пауза между повторами (по умолчанию 60).",
    )
    watch_cmd.add_argument(
        "-g",
        "--groups-file",
        metavar="PATH",
        help="Файл со списком групп (по строке на чат); пустой — все группы.",
    )
    watch_cmd.set_defaults(handler="watch")

    stats = subparsers.add_parser("stats", help="Показать размер и период архива.")
    _add_common(stats, defaults=False)
    stats.set_defaults(handler="stats")

    prune = subparsers.add_parser("prune", help="Удалить из архива сообщения старше N дней.")
    _add_common(prune, defaults=False)
    prune.add_argument("-d", "--days", type=int, default=30, help="Срок хранения в днях (по умолчанию 30).")
    prune.add_argument("--dry-run", action="store_true", help="Только посчитать, ничего не удалять.")
    prune.set_defaults(handler="prune")

    return parser


def _emit(text: str, out: TextIO) -> None:
    print(text, file=out)


def _emit_json(value: object, out: TextIO) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2), file=out)


def _warn_permissions(env_file: str | None, err: TextIO) -> None:
    warning = cookie_permissions_warning(Path(env_file).expanduser() if env_file else DEFAULT_ENV)
    if warning:
        print(f"Предупреждение: {warning}", file=err)


async def _with_live_parents(client: TelemostClient, conversation_id: str, messages) -> list:
    """Fetch parents older than the live page so a reply still renders inside its tree."""
    seen = {message.ts_mcs for message in messages}
    missing: list[tuple[str, int]] = []
    for message in messages:
        reply = message.reply_to
        if reply is not None and reply.ts_mcs not in seen and reply.ts_mcs != message.ts_mcs:
            missing.append((reply.chat_id or conversation_id, reply.ts_mcs))
    if not missing:
        return messages
    unique = list(dict.fromkeys(missing))[:20]
    parents = await asyncio.gather(*(client.message_at(chat_id, ts_mcs) for chat_id, ts_mcs in unique))
    extra = [parent for parent in parents if parent is not None]
    return sorted([*messages, *extra], key=lambda item: item.ts_mcs)


async def _run(
    args: argparse.Namespace,
    out: TextIO,
    err: TextIO,
    stdin: TextIO,
    factory: Callable[[], TelemostClient],
) -> int:
    handler = args.handler
    color = bool(getattr(args, "color_enabled", False))

    if handler == "cookie-convert":
        return _run_cookie_convert(args, out, err)

    if (
        handler in {"stats", "prune", "export"}
        or (handler == "chats" and args.archive)
        or (handler == "read" and args.archive)
        or (handler == "search" and not args.remote)
    ):
        return _run_archive(args, out, err)

    if handler in LIVE_COMMANDS:
        _warn_permissions(args.env, err)

    async with factory() as client:
        if handler == "whoami":
            me = await client.whoami()
            _emit_json(me, out) if args.json else _emit(render_whoami(me), out)
            return 0

        if handler == "chats":
            chats = select_chats(await client.chats(), include_private=args.all)
            if args.query:
                chats = [chat for chat in chats if args.query.casefold() in chat.name.casefold()]
            chats = chats[: max(args.limit, 1)]
            _emit_json([chat.to_dict() for chat in chats], out) if args.json else _emit(
                render_chats(chats, color=color), out
            )
            return 0

        if handler == "read":
            chats = await client.chats()
            chat = resolve_chat(chats, args.chat)
            before = int(to_mcs(args.before)) if args.before else None
            messages = await client.history(chat.chat_id, limit=args.limit, before=before)
            if not args.no_threads:
                starters = [message for message in messages if message.thread_id]
                loaded = await asyncio.gather(*(client.thread(item.thread_id, limit=50) for item in starters))
                for message, (_parent, replies) in zip(starters, loaded, strict=True):
                    message.replies = replies
            if not args.json and not args.flat:
                messages = await _with_live_parents(client, chat.chat_id, messages)
            if args.json:
                _emit_json([message.to_dict() for message in messages], out)
            else:
                renderer = render_messages if args.flat else render_tree
                title = style.group(f"{chat.name} ({chat.chat_id})", color)
                _emit(renderer(messages, title=title, color=color), out)
            return 0

        if handler == "send":
            chat = resolve_chat(await client.chats(), args.chat)
            text = " ".join(args.text).strip()
            if not text:
                raise ConfigError("Текст сообщения пуст")
            important = bool(args.important)
            if args.dry_run:
                if args.json:
                    _emit_json(
                        {
                            "dry_run": True,
                            "chat_id": chat.chat_id,
                            "name": chat.name,
                            "text": text,
                            "important": important,
                        },
                        out,
                    )
                else:
                    _emit(
                        f"Будет отправлено в «{chat.name}» ({chat.chat_id}):\n"
                        f"  {text}\n\nНичего не отправлено (--dry-run).",
                        out,
                    )
                return 0
            if not args.yes:
                print(f"Отправить в «{chat.name}» ({chat.chat_id})?", file=err)
                print(f"  {text}", file=err)
                err.write("Подтвердить [y/N]: ")
                err.flush()
                answer = (stdin.readline() or "").strip().casefold()
                if answer not in {"y", "yes", "д", "да"}:
                    print("Отменено.", file=err)
                    return 0

            store = None if args.no_archive else Store(args.db)
            saved = False
            archive_error: str | None = None
            try:
                result = await client.send_message(chat.chat_id, text, important=important)
                if store is not None:
                    try:
                        store.upsert_conversation(chat)
                        message = None
                        try:
                            message = await client.message_at(chat.chat_id, result.ts_mcs)
                        except TelemostError:
                            message = None
                        if message is None:
                            me = client.me or {}
                            message = Message(
                                chat_id=chat.chat_id,
                                ts_mcs=result.ts_mcs,
                                author=me.get("name"),
                                author_guid=me.get("guid"),
                                text=text,
                                is_important=important,
                                raw={"Source": "telemost-reader", "PushResponse": result.raw},
                            )
                        store.upsert_messages([message])
                        saved = True
                    except (OSError, sqlite3.Error) as error:
                        archive_error = str(error)
            finally:
                if store is not None:
                    store.close()

            if archive_error:
                print(
                    f"Предупреждение: сообщение отправлено, но не сохранено в архив: {archive_error}",
                    file=err,
                )
            if args.json:
                _emit_json(
                    result.to_dict() | {"name": chat.name, "important": important, "archived": saved},
                    out,
                )
            else:
                suffix = " Сохранено в архив." if saved else ""
                _emit(f"Отправлено в «{chat.name}»: {result.ts} (ts_mcs={result.ts_mcs}).{suffix}", out)
            return 0

        if handler == "thread":
            before = int(to_mcs(args.before)) if args.before else None
            parent, replies = await client.thread(args.thread_id, limit=args.limit, before=before)
            if args.json:
                _emit_json(
                    {
                        "parent": parent.to_dict() if parent else None,
                        "replies": [reply.to_dict() for reply in replies],
                    },
                    out,
                )
            else:
                _emit(render_thread(parent, replies, color=color), out)
            return 0

        if handler == "info":
            chat = resolve_chat(await client.chats(), args.chat)
            info = await client.chat_info(chat.chat_id)
            if args.json:
                _emit_json(info, out)
                return 0
            members = info.pop("members", [])
            lines = [f"{info.get('name')} ({info.get('chat_id')})"]
            if info.get("description"):
                lines.append(f"  {info['description']}")
            if info.get("my_role"):
                lines.append(f"  роль: {info['my_role']}")
            lines.append(f"  участников: {info.get('members_count') or len(members)}")
            lines.append("")
            for user in members:
                details = (
                    " — " + ", ".join(part for part in [user.get("position"), user.get("department")] if part)
                    if user.get("position") or user.get("department")
                    else ""
                )
                contact = f" <{user['email']}>" if user.get("email") else ""
                lines.append(f"  • {user.get('name')}{details}{contact}")
            _emit("\n".join(lines), out)
            return 0

        if handler == "sync":
            store = Store(args.db)
            try:
                report = await sync(
                    client,
                    store,
                    days=max(args.days, 0),
                    chat=args.chat,
                    include_private=args.all,
                    include_threads=not args.no_threads,
                    progress=lambda message: print(f"  {message}", file=err),
                )
            finally:
                store.close()
            if args.json:
                _emit_json(report.to_dict(), out)
            else:
                lines = [
                    f"Период: {report.to_dict()['since']}",
                    f"Чатов: {report.chats} · тредов: {report.threads} · сообщений: {report.messages}",
                ]
                for name, count in list(report.per_chat.items())[:30]:
                    lines.append(f"  {name}: {count}")
                if len(report.per_chat) > 30:
                    lines.append(f"  … и ещё {len(report.per_chat) - 30}")
                for error in report.errors:
                    lines.append(f"Ошибка: {error}")
                _emit("\n".join(lines), out)
            return 0

        if handler == "search":
            chats = await client.chats()
            chat = resolve_chat(chats, args.chat) if args.chat else None
            messages = await client.search_messages(
                args.query, chat_id=chat.chat_id if chat else None, limit=max(args.limit, 1)
            )
            if args.json:
                _emit_json([message.to_dict() for message in messages], out)
            else:
                names = {item.chat_id: item.name for item in chats}
                prefixes = {thread_prefix(item.chat_id): item.name for item in chats if item.kind == "group"}

                def label(conversation_id: str) -> str:
                    if conversation_id in names:
                        return names[conversation_id]
                    return prefixes.get(thread_parent_prefix(conversation_id), conversation_id)

                hits = [
                    {
                        "chat": label(message.chat_id),
                        "ts": message.ts,
                        "author": message.author,
                        "snippet": message.text,
                        "important": message.is_important,
                    }
                    for message in messages
                ]
                _emit(render_search(hits, color=color), out)
            return 0

        if handler == "watch":
            all_chats = await client.chats()
            path, required = watch_file_path(args.groups_file)
            if required and not path.is_file():
                raise ConfigError(f"Файл групп не найден: {path}")
            entries = read_watchlist(path) if path.is_file() else []
            if args.chat:
                chats = select_chats(all_chats, include_private=args.all, chat=args.chat)
                if entries:
                    print(f"Файл групп {path} игнорируется: выбран --chat.", file=err)
            elif entries:
                chats = resolve_watchlist(all_chats, entries)
                print(f"Мониторинг {len(chats)} групп(ы) из {path}", file=err)
            else:
                chats = select_chats(all_chats, include_private=args.all)
                note = f" (файл {path} пуст)" if path.is_file() else ""
                print(f"Мониторинг всех групп: {len(chats)}{note}", file=err)
            store = Store(args.db)
            try:
                await watch(
                    client,
                    store,
                    chats,
                    interval=max(args.interval, 1),
                    once=args.once,
                    include_threads=not args.no_threads,
                    limit=args.limit,
                    json_mode=args.json,
                    color=color,
                    retry_delay=args.retry_delay,
                    max_retry_delay=args.max_retry_delay,
                    out=out,
                    err=err,
                )
            finally:
                store.close()
            return 0

    raise ConfigError(f"Неизвестная команда: {handler}")


def _run_cookie_convert(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    if args.input:
        text = Path(args.input).expanduser().read_text(encoding="utf-8")
    else:
        text = read_pasted(sys.stdin, err)
    cookie, pairs = convert(text)
    print(f"Куки: {len(pairs)} · Session_id: есть", file=err)
    if args.write:
        path = write_env(args.write, cookie)
        print(f"Записано: {path}", file=err)
    else:
        print(f"TELEMOST_COOKIE={cookie}", file=out)
    return 0


def _with_reply_parents(store: Store, conversation_id: str, messages) -> list:
    """For a tree view, pull parents that are older than the current page from the archive."""
    seen = {message.ts_mcs for message in messages}
    queue = list(messages)
    extra = []
    while queue and len(extra) < 200:
        message = queue.pop()
        reply = message.reply_to
        if reply is None or reply.ts_mcs in seen or reply.ts_mcs == message.ts_mcs:
            continue
        parent = store.message_at(reply.chat_id or conversation_id, reply.ts_mcs)
        if parent is None:
            continue
        seen.add(parent.ts_mcs)
        extra.append(parent)
        queue.append(parent)
    return sorted([*messages, *extra], key=lambda item: item.ts_mcs)


def _run_archive(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    store = Store(args.db)
    try:
        if args.handler == "stats":
            stats = store.stats()
            if args.json:
                _emit_json(stats, out)
            else:
                kinds = ", ".join(f"{kind}: {count}" for kind, count in stats["kinds"].items()) or "пусто"
                _emit(
                    "\n".join(
                        [
                            f"Архив: {stats['path']}",
                            f"Сообщений: {stats['messages']} · диалогов и тредов: {stats['conversations']} ({kinds})",
                            (f"Период: {stats['oldest']} — {stats['newest']}" if stats["messages"] else "Период: —"),
                        ]
                    ),
                    out,
                )
            return 0

        if args.handler == "prune":
            result = store.prune(args.days, dry_run=args.dry_run)
            if args.json:
                _emit_json(result, out)
            else:
                action = "Будет удалено" if args.dry_run else "Удалено"
                _emit(f"{action}: {result['deleted'] or result['messages']} сообщений старше {result['cutoff']}", out)
            return 0

        if args.handler == "read":
            color = bool(getattr(args, "color_enabled", False))
            chat = store.find(args.chat)
            before = to_mcs(args.before) if args.before else None
            messages = store.messages(chat.chat_id, until_mcs=before - 1 if before else None)
            messages = messages[-max(args.limit, 1) :]
            if not args.flat:
                messages = _with_reply_parents(store, chat.chat_id, messages)
            if not args.no_threads:
                for message in messages:
                    if message.thread_id:
                        message.replies = store.messages(message.thread_id)[-50:]
            if args.json:
                _emit_json([message.to_dict() for message in messages], out)
            else:
                renderer = render_messages if args.flat else render_tree
                title = style.group(f"{chat.name} ({chat.chat_id})", color)
                _emit(renderer(messages, title=title, color=color), out)
            return 0

        if args.handler == "chats":
            if args.all:
                chats = store.conversations(include_threads=args.threads)
            elif args.threads:
                chats = [chat for chat in store.conversations() if chat.kind in {"group", "thread"}]
            else:
                chats = store.conversations(kind="group")
            if args.query:
                chats = [chat for chat in chats if args.query.casefold() in chat.name.casefold()]
            chats = chats[: max(args.limit, 1)]
            _emit_json([chat.to_dict() for chat in chats], out) if args.json else _emit(
                render_chats(chats, color=bool(getattr(args, "color_enabled", False))), out
            )
            return 0

        if args.handler == "search":
            chat = store.find(args.chat) if args.chat else None
            hits = store.search(args.query, chat_id=chat.chat_id if chat else None, limit=max(args.limit, 1))
            _emit_json(hits, out) if args.json else _emit(
                render_search(hits, color=bool(getattr(args, "color_enabled", False))), out
            )
            return 0

        if args.handler == "export":
            if args.chat:
                chats = [store.find(args.chat)]
            else:
                chats = store.conversations(include_threads=False)
                if not args.all:
                    chats = [chat for chat in chats if chat.kind == "group"]
            if not chats:
                raise ConfigError("В архиве нет чатов. Сначала выполните: telemost-reader sync --days 30")
            since = now_mcs() - max(args.days, 0) * 86400 * 1_000_000 if args.days > 0 else None
            data = collect(store, chats, since_mcs=since, include_threads=not args.no_threads)
            text = render_data(data, args.format)
            count = count_messages(data)
            if args.out == "-":
                out.write(text)
                out.flush()
            else:
                path = Path(args.out).expanduser()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
                path.chmod(0o600)
                print(f"Записано {count} сообщений: {path}", file=err)
            return 0
    finally:
        store.close()

    raise ConfigError(f"Неизвестная команда: {args.handler}")


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    stdin: TextIO | None = None,
    client_factory: Callable[[], TelemostClient] | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    inp = stdin or sys.stdin
    style.init()
    args.color_enabled = style.enabled(out, getattr(args, "color", "auto")) and not getattr(args, "json", False)
    factory = client_factory or (lambda: TelemostClient(env_file=args.env))
    try:
        return asyncio.run(_run(args, out, err, inp, factory))
    except KeyboardInterrupt:
        print("Остановлено.", file=err)
        return 130
    except BrokenPipeError:
        return 0
    except (TelemostError, httpx.HTTPError, OSError, ValueError, sqlite3.Error) as error:
        print(f"Ошибка: {error}", file=err)
        return 1


def entrypoint() -> None:
    raise SystemExit(main())
