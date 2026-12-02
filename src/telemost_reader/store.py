"""SQLite archive with FTS5 prefix search.

Messages are stored per conversation: a group chat, a private dialog, or a thread
(``kind='thread'`` with ``parent_id`` pointing at its group). Writes are idempotent on
``(conversation_id, ts_mcs)``, so syncing the same window twice does not duplicate rows.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from .errors import AmbiguousChatError, ConfigError, NotFoundError
from .models import Chat, Message, ReplyRef
from .timeutil import iso, now_mcs
from .util import compact

SCHEMA_VERSION = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'group',
    name TEXT NOT NULL,
    parent_id TEXT,
    description TEXT,
    members INTEGER,
    unread INTEGER,
    muted INTEGER NOT NULL DEFAULT 0,
    last_activity_mcs INTEGER,
    updated_at_mcs INTEGER
);
CREATE TABLE IF NOT EXISTS messages(
    conversation_id TEXT NOT NULL,
    ts_mcs INTEGER NOT NULL,
    author TEXT,
    author_guid TEXT,
    text TEXT,
    files TEXT NOT NULL DEFAULT '[]',
    quotes TEXT NOT NULL DEFAULT '[]',
    forwarded TEXT NOT NULL DEFAULT '[]',
    system TEXT,
    deleted INTEGER NOT NULL DEFAULT 0,
    is_important INTEGER NOT NULL DEFAULT 0,
    thread_id TEXT,
    reply_count INTEGER,
    last_reply_mcs INTEGER,
    reply_to_ts_mcs INTEGER,
    reply_to_author TEXT,
    reply_to_guid TEXT,
    reply_to_text TEXT,
    reply_to_files TEXT NOT NULL DEFAULT '[]',
    reply_to_seq INTEGER,
    reply_to_chat_id TEXT,
    raw TEXT,
    body TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (conversation_id, ts_mcs)
);
CREATE INDEX IF NOT EXISTS messages_ts ON messages(ts_mcs);
CREATE INDEX IF NOT EXISTS messages_thread ON messages(thread_id);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    body, author, content='messages', content_rowid='rowid'
);
CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, body, author) VALUES (new.rowid, new.body, new.author);
END;
CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, body, author)
        VALUES ('delete', old.rowid, old.body, old.author);
    INSERT INTO messages_fts(rowid, body, author) VALUES (new.rowid, new.body, new.author);
END;
CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, body, author)
        VALUES ('delete', old.rowid, old.body, old.author);
END;
"""


def _prepare_file(path: Path) -> None:
    """Create the archive owner-only before SQLite opens it."""
    if path.exists() and path.is_dir():
        raise ConfigError(f"Путь к базе указывает на каталог: {path}")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        descriptor = os.open(path, os.O_CREAT | os.O_RDONLY, 0o600)
        os.close(descriptor)
    path.chmod(0o600)


def default_db_path() -> Path:
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base).expanduser() if base else Path("~/.local/share").expanduser()
    return root / "telemost-reader" / "archive.db"


def _reply_from_row(row: sqlite3.Row) -> ReplyRef | None:
    if not row["reply_to_ts_mcs"]:
        return None
    return ReplyRef(
        ts_mcs=row["reply_to_ts_mcs"],
        author=row["reply_to_author"],
        author_guid=row["reply_to_guid"],
        text=row["reply_to_text"],
        files=json.loads(row["reply_to_files"] or "[]"),
        seq_no=row["reply_to_seq"],
        chat_id=row["reply_to_chat_id"],
    )


def _message_from_row(row: sqlite3.Row) -> Message:
    return Message(
        chat_id=row["conversation_id"],
        ts_mcs=row["ts_mcs"],
        author=row["author"],
        author_guid=row["author_guid"],
        text=row["text"],
        files=json.loads(row["files"] or "[]"),
        quotes=json.loads(row["quotes"] or "[]"),
        forwarded=json.loads(row["forwarded"] or "[]"),
        system=row["system"],
        deleted=bool(row["deleted"]),
        is_important=bool(row["is_important"]),
        reply_to=_reply_from_row(row),
        raw=json.loads(row["raw"]) if row["raw"] else None,
        thread_id=row["thread_id"],
        reply_count=row["reply_count"],
        last_reply_mcs=row["last_reply_mcs"],
    )


def _chat_from_row(row: sqlite3.Row) -> Chat:
    return Chat(
        chat_id=row["id"],
        name=row["name"],
        kind=row["kind"],
        description=row["description"],
        members=row["members"],
        unread=row["unread"],
        muted=bool(row["muted"]),
        last_activity_mcs=row["last_activity_mcs"],
        parent_id=row["parent_id"],
    )


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path).expanduser() if path else None
        if self.path:
            _prepare_file(self.path)
        self.db = sqlite3.connect(str(self.path) if self.path else ":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=5000")
        self._migrate()

    def _migrate(self) -> None:
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            self.db.executescript(SCHEMA)
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            self.db.commit()
        elif version < SCHEMA_VERSION:
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(messages)")}
            additions = {
                "is_important": "INTEGER NOT NULL DEFAULT 0",
                "reply_to_ts_mcs": "INTEGER",
                "reply_to_author": "TEXT",
                "reply_to_guid": "TEXT",
                "reply_to_text": "TEXT",
                "reply_to_files": "TEXT NOT NULL DEFAULT '[]'",
                "reply_to_seq": "INTEGER",
                "reply_to_chat_id": "TEXT",
                "raw": "TEXT",
            }
            for name, kind in additions.items():
                if name not in columns:
                    self.db.execute(f"ALTER TABLE messages ADD COLUMN {name} {kind}")
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            self.db.commit()
        elif version > SCHEMA_VERSION:
            raise ConfigError(
                f"База создана более новой версией ({version} > {SCHEMA_VERSION}). Обновите telemost-reader."
            )

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- conversations ---------------------------------------------------

    def upsert_conversation(self, chat: Chat) -> None:
        self.db.execute(
            """
            INSERT INTO conversations(
                id, kind, name, parent_id, description, members, unread, muted,
                last_activity_mcs, updated_at_mcs
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                kind = excluded.kind,
                name = excluded.name,
                parent_id = COALESCE(excluded.parent_id, conversations.parent_id),
                description = COALESCE(excluded.description, conversations.description),
                members = COALESCE(excluded.members, conversations.members),
                unread = COALESCE(excluded.unread, conversations.unread),
                muted = excluded.muted,
                last_activity_mcs = MAX(
                    COALESCE(conversations.last_activity_mcs, 0),
                    COALESCE(excluded.last_activity_mcs, 0)
                ),
                updated_at_mcs = excluded.updated_at_mcs
            """,
            (
                chat.chat_id,
                chat.kind,
                chat.name,
                chat.parent_id,
                chat.description,
                chat.members,
                chat.unread,
                int(chat.muted),
                chat.last_activity_mcs,
                now_mcs(),
            ),
        )
        self.db.commit()

    def conversation(self, conversation_id: str) -> Chat | None:
        row = self.db.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        return _chat_from_row(row) if row else None

    def conversations(self, *, kind: str | None = None, include_threads: bool = True) -> list[Chat]:
        clauses, args = [], []
        if kind:
            clauses.append("kind = ?")
            args.append(kind)
        elif not include_threads:
            clauses.append("kind != 'thread'")
        sql = "SELECT * FROM conversations"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY COALESCE(last_activity_mcs, 0) DESC, name COLLATE NOCASE"
        return [_chat_from_row(row) for row in self.db.execute(sql, args)]

    def threads_of(self, parent_id: str) -> list[Chat]:
        rows = self.db.execute(
            "SELECT * FROM conversations WHERE parent_id = ? ORDER BY COALESCE(last_activity_mcs, 0)",
            (parent_id,),
        )
        return [_chat_from_row(row) for row in rows]

    def find(self, reference: str, *, include_threads: bool = True) -> Chat:
        """Resolve an exact id, an exact name, or a unique case-insensitive substring."""
        reference = reference.strip()
        if not reference:
            raise NotFoundError("Пустая ссылка на чат")
        if chat := self.conversation(reference):
            return chat
        chats = self.conversations(include_threads=include_threads)
        lowered = reference.casefold()
        exact = [chat for chat in chats if chat.name.casefold() == lowered]
        if len(exact) == 1:
            return exact[0]
        matches = [chat for chat in chats if lowered in chat.name.casefold()]
        if len(matches) == 1:
            return matches[0]
        roots = [chat for chat in matches if chat.kind != "thread"]
        if len(roots) == 1:
            return roots[0]
        if not matches:
            raise NotFoundError(
                f"Чат «{reference}» не найден в архиве. Посмотрите список: telemost-reader chats --archive"
            )
        raise AmbiguousChatError(reference, [f"{chat.name} — {chat.chat_id}" for chat in matches])

    # -- messages --------------------------------------------------------

    def upsert_messages(self, messages: list[Message], *, replace_since: int | None = None) -> int:
        """Insert or update messages. With ``replace_since``, drop that conversation's newer rows first."""
        if not messages:
            return 0
        by_chat: dict[str, list[Message]] = {}
        for message in messages:
            by_chat.setdefault(message.chat_id, []).append(message)
        stamp = now_mcs()
        with self.db:
            for chat_id, batch in by_chat.items():
                if replace_since is not None:
                    self.db.execute(
                        "DELETE FROM messages WHERE conversation_id = ? AND ts_mcs >= ?",
                        (chat_id, replace_since),
                    )
                newest = max(message.ts_mcs for message in batch)
                self.db.executemany(
                    """
                    INSERT INTO messages(
                        conversation_id, ts_mcs, author, author_guid, text, files, quotes,
                        forwarded, system, deleted, is_important, thread_id, reply_count, last_reply_mcs,
                        reply_to_ts_mcs, reply_to_author, reply_to_guid, reply_to_text,
                        reply_to_files, reply_to_seq, reply_to_chat_id, raw, body
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(conversation_id, ts_mcs) DO UPDATE SET
                        author = excluded.author,
                        author_guid = excluded.author_guid,
                        text = excluded.text,
                        files = excluded.files,
                        quotes = excluded.quotes,
                        forwarded = excluded.forwarded,
                        system = excluded.system,
                        deleted = excluded.deleted,
                        is_important = excluded.is_important,
                        thread_id = excluded.thread_id,
                        reply_count = excluded.reply_count,
                        last_reply_mcs = excluded.last_reply_mcs,
                        reply_to_ts_mcs = excluded.reply_to_ts_mcs,
                        reply_to_author = excluded.reply_to_author,
                        reply_to_guid = excluded.reply_to_guid,
                        reply_to_text = excluded.reply_to_text,
                        reply_to_files = excluded.reply_to_files,
                        reply_to_seq = excluded.reply_to_seq,
                        reply_to_chat_id = excluded.reply_to_chat_id,
                        raw = excluded.raw,
                        body = excluded.body
                    """,
                    [
                        (
                            message.chat_id,
                            message.ts_mcs,
                            message.author,
                            message.author_guid,
                            message.text,
                            json.dumps(message.files, ensure_ascii=False),
                            json.dumps(message.quotes, ensure_ascii=False),
                            json.dumps(message.forwarded, ensure_ascii=False),
                            message.system,
                            int(message.deleted),
                            int(message.is_important),
                            message.thread_id,
                            message.reply_count,
                            message.last_reply_mcs,
                            message.reply_to.ts_mcs if message.reply_to else None,
                            message.reply_to.author if message.reply_to else None,
                            message.reply_to.author_guid if message.reply_to else None,
                            message.reply_to.text if message.reply_to else None,
                            json.dumps(message.reply_to.files, ensure_ascii=False) if message.reply_to else "[]",
                            message.reply_to.seq_no if message.reply_to else None,
                            message.reply_to.chat_id if message.reply_to else None,
                            json.dumps(message.raw, ensure_ascii=False) if message.raw is not None else None,
                            message.body,
                        )
                        for message in batch
                    ],
                )
                self.db.execute(
                    """
                    UPDATE conversations
                    SET last_activity_mcs = MAX(COALESCE(last_activity_mcs, 0), ?), updated_at_mcs = ?
                    WHERE id = ?
                    """,
                    (newest, stamp, chat_id),
                )
        return len(messages)

    def replace_conversation(self, conversation_id: str, since_mcs: int, messages: list[Message]) -> int:
        """Replace the conversation's window from ``since_mcs`` on, so remote deletions disappear."""
        for message in messages:
            message.chat_id = conversation_id
        if not messages:
            with self.db:
                self.db.execute(
                    "DELETE FROM messages WHERE conversation_id = ? AND ts_mcs >= ?",
                    (conversation_id, since_mcs),
                )
            return 0
        return self.upsert_messages(messages, replace_since=since_mcs)

    def messages(
        self,
        conversation_id: str,
        *,
        since_mcs: int | None = None,
        until_mcs: int | None = None,
        limit: int | None = None,
    ) -> list[Message]:
        clauses = ["conversation_id = ?"]
        args: list[int | str] = [conversation_id]
        if since_mcs is not None:
            clauses.append("ts_mcs >= ?")
            args.append(since_mcs)
        if until_mcs is not None:
            clauses.append("ts_mcs <= ?")
            args.append(until_mcs)
        sql = f"SELECT * FROM messages WHERE {' AND '.join(clauses)} ORDER BY ts_mcs"
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        return [_message_from_row(row) for row in self.db.execute(sql, args)]

    def message_at(self, conversation_id: str, ts_mcs: int) -> Message | None:
        row = self.db.execute(
            "SELECT * FROM messages WHERE conversation_id = ? AND ts_mcs = ?",
            (conversation_id, ts_mcs),
        ).fetchone()
        return _message_from_row(row) if row else None

    def max_ts(self, conversation_id: str) -> int | None:
        row = self.db.execute(
            "SELECT MAX(ts_mcs) AS newest FROM messages WHERE conversation_id = ?", (conversation_id,)
        ).fetchone()
        return row["newest"]

    def search(
        self,
        query: str,
        *,
        chat_id: str | None = None,
        include_threads: bool = True,
        limit: int = 50,
    ) -> list[dict]:
        words = [word.replace('"', "").replace("*", "") for word in query.split()]
        words = [word for word in words if word]
        if not words:
            raise ConfigError("Поисковый запрос пуст")
        match = " ".join(f'"{word}"*' for word in words)

        clauses = ["messages_fts MATCH ?"]
        args: list[object] = [match]
        if chat_id:
            chat = self.conversation(chat_id)
            if chat is None:
                raise NotFoundError(f"Чат {chat_id} не найден в архиве")
            ids = [chat.chat_id]
            if chat.kind == "group" and include_threads:
                ids += [thread.chat_id for thread in self.threads_of(chat.chat_id)]
            placeholders = ",".join("?" for _ in ids)
            clauses.append(f"m.conversation_id IN ({placeholders})")
            args.extend(ids)
        args.append(limit)

        sql = f"""
            SELECT m.conversation_id, c.name AS chat, c.kind, m.ts_mcs, m.author, m.is_important, m.raw,
                   snippet(messages_fts, 0, '«', '»', '…', 16) AS snippet
            FROM messages_fts f
            JOIN messages m ON m.rowid = f.rowid
            LEFT JOIN conversations c ON c.id = m.conversation_id
            WHERE {" AND ".join(clauses)}
            ORDER BY m.ts_mcs DESC
            LIMIT ?
        """
        rows = self.db.execute(sql, args)
        return [
            compact(
                {
                    "chat": row["chat"] or row["conversation_id"],
                    "conversation_id": row["conversation_id"],
                    "kind": row["kind"],
                    "ts": iso(row["ts_mcs"]),
                    "ts_mcs": row["ts_mcs"],
                    "author": row["author"],
                    "snippet": row["snippet"],
                    "important": bool(row["is_important"]),
                    "raw": json.loads(row["raw"]) if row["raw"] else None,
                }
            )
            for row in rows
        ]

    # -- maintenance -----------------------------------------------------

    def stats(self) -> dict:
        row = self.db.execute(
            "SELECT COUNT(*) AS messages, COUNT(DISTINCT conversation_id) AS conversations, "
            "MIN(ts_mcs) AS oldest, MAX(ts_mcs) AS newest FROM messages"
        ).fetchone()
        kinds = {
            kind: count for kind, count in self.db.execute("SELECT kind, COUNT(*) FROM conversations GROUP BY kind")
        }
        return {
            "path": str(self.path) if self.path else ":memory:",
            "messages": row["messages"],
            "conversations": row["conversations"],
            "kinds": kinds,
            "oldest": iso(row["oldest"]),
            "newest": iso(row["newest"]),
        }

    def prune(self, days: int, *, dry_run: bool = False) -> dict:
        if days < 0:
            raise ConfigError("Срок хранения не может быть отрицательным")
        cutoff = now_mcs() - days * 86400 * 1_000_000
        count = self.db.execute("SELECT COUNT(*) FROM messages WHERE ts_mcs < ?", (cutoff,)).fetchone()[0]
        if dry_run:
            return {"cutoff": iso(cutoff), "messages": count, "deleted": 0, "dry_run": True}
        with self.db:
            self.db.execute("DELETE FROM messages WHERE ts_mcs < ?", (cutoff,))
            self.db.execute(
                "DELETE FROM conversations WHERE kind = 'thread' "
                "AND id NOT IN (SELECT DISTINCT conversation_id FROM messages)"
            )
        return {"cutoff": iso(cutoff), "messages": count, "deleted": count, "dry_run": False}
