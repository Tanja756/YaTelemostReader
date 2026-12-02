"""Plain data objects shared by the client, store, exporter and CLI."""

from __future__ import annotations

from dataclasses import dataclass, field

from .timeutil import iso
from .util import compact


@dataclass(slots=True)
class ReplyRef:
    """The message a message replies to (Telemost encodes it as a forwarded payload)."""

    ts_mcs: int
    author: str | None = None
    author_guid: str | None = None
    text: str | None = None
    files: list[str] = field(default_factory=list)
    seq_no: int | None = None
    chat_id: str | None = None

    @property
    def ts(self) -> str | None:
        return iso(self.ts_mcs)

    def to_dict(self) -> dict:
        return compact(
            {
                "ts": self.ts,
                "ts_mcs": self.ts_mcs,
                "author": self.author,
                "author_guid": self.author_guid,
                "text": self.text,
                "files": self.files,
                "seq_no": self.seq_no,
                "chat_id": self.chat_id,
            }
        )


@dataclass(slots=True)
class Message:
    """One message, normalized from a ``ServerMessage`` payload."""

    chat_id: str
    ts_mcs: int
    author: str | None = None
    author_guid: str | None = None
    text: str | None = None
    files: list[str] = field(default_factory=list)
    quotes: list[str] = field(default_factory=list)
    forwarded: list[str] = field(default_factory=list)
    system: str | None = None
    deleted: bool = False
    is_important: bool = False
    reply_to: ReplyRef | None = None
    thread_id: str | None = None
    reply_count: int | None = None
    last_reply_mcs: int | None = None
    # The original ServerMessage payload: every field the API returned, kept for analysis.
    raw: dict | None = None
    # Filled in by ``read``/``thread`` for display only; never persisted.
    replies: list[Message] | None = None

    @property
    def ts(self) -> str | None:
        return iso(self.ts_mcs)

    @property
    def last_reply_at(self) -> str | None:
        return iso(self.last_reply_mcs)

    @property
    def body(self) -> str:
        """Everything searchable: text, attachments, quotes, forwards and system notes."""
        return "\n".join(
            part
            for part in [
                self.text,
                *self.files,
                *self.quotes,
                *self.forwarded,
                self.system,
                self.reply_to.text if self.reply_to else None,
            ]
            if part
        )

    def to_dict(self) -> dict:
        data = compact(
            {
                "chat_id": self.chat_id,
                "ts": self.ts,
                "ts_mcs": self.ts_mcs,
                "author": self.author,
                "author_guid": self.author_guid,
                "text": self.text,
                "files": self.files,
                "quotes": self.quotes,
                "forwarded": self.forwarded,
                "system": self.system,
                "deleted": self.deleted,
                "important": self.is_important,
            }
        )
        if self.reply_to:
            data["reply_to"] = self.reply_to.to_dict()
        if self.thread_id:
            data["thread"] = compact(
                {
                    "id": self.thread_id,
                    "replies": self.reply_count,
                    "last_reply_at": self.last_reply_at,
                }
            )
        if self.replies is not None:
            data["replies"] = [reply.to_dict() for reply in self.replies]
        if self.raw is not None:
            data["raw"] = self.raw
        return data


@dataclass(slots=True)
class Chat:
    """A group chat, a private dialog, or a thread stored next to its parent."""

    chat_id: str
    name: str
    kind: str = "group"  # group | private | thread
    description: str | None = None
    members: int | None = None
    unread: int | None = None
    muted: bool = False
    last_activity_mcs: int | None = None
    parent_id: str | None = None  # thread -> group chat id

    @property
    def last_activity(self) -> str | None:
        return iso(self.last_activity_mcs)

    @property
    def is_group(self) -> bool:
        return self.kind == "group"

    def to_dict(self) -> dict:
        return compact(
            {
                "chat_id": self.chat_id,
                "name": self.name,
                "kind": self.kind,
                "description": self.description,
                "members": self.members,
                "unread": self.unread,
                "muted": self.muted,
                "last_activity": self.last_activity,
                "last_activity_mcs": self.last_activity_mcs,
                "parent_id": self.parent_id,
            }
        )


@dataclass(slots=True)
class SendResult:
    """The server's acknowledgement of a ``push`` write (send, delete, edit)."""

    chat_id: str
    ts_mcs: int
    seq_no: int | None = None
    version: int | None = None
    status: int = 1
    # The whole reply, kept out of repr: it is useful for debugging but noisy.
    raw: dict | None = field(default=None, repr=False)

    @property
    def ts(self) -> str | None:
        return iso(self.ts_mcs)

    def to_dict(self) -> dict:
        return compact(
            {
                "chat_id": self.chat_id,
                "ts": self.ts,
                "ts_mcs": self.ts_mcs,
                "seq_no": self.seq_no,
                "version": self.version,
                "status": self.status,
            }
        )


@dataclass(slots=True)
class ThreadRef:
    """A thread that received messages, returned by the ``Threads`` history query."""

    thread_id: str
    last_ts_mcs: int = 0
