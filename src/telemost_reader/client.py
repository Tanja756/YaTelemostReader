"""Async client for the private API behind telemost.360.yandex.ru.

The web client uses two channels with the same Yandex session:

* ``POST https://messenger.360.yandex.ru/api/`` — search, chat and user information;
* a Xiva WebSocket at ``wss://push.yandex.ru`` — ``whoami`` and message history.

A Xiva frame is msgpack value ``1``, msgpack ``[service_index, request_id, method]``,
a 12-byte payload header, then a JSON body. Responses use the same request id.

The protocol is unofficial (reconstructed from web client 211.3.0). Yandex may change it.
Reads use ``history``; writes (``send_message``, ``delete_message``) use the same Xiva
socket with the ``push`` method and ``ClientMessage.Plain`` inside.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import secrets
import uuid
from contextlib import suppress
from typing import Any
from urllib.parse import urlencode

import httpx
import msgpack
import websockets
from websockets.exceptions import ConnectionClosed

from .auth import load_cookie, session_uid
from .errors import AuthError, NotFoundError, PushError, TelemostError
from .models import Chat, Message, SendResult, ThreadRef
from .views import chat_from_history, message_from_server, thread_ref_from_history, user_view

ORIGIN = "https://telemost.360.yandex.ru"
API_URL = "https://messenger.360.yandex.ru/api/"
XIVA_URL = "wss://ws.push.yandex.ru/v2/subscribe/websocket"
XIVA_SERVICE = "messenger-prod:version5*common+version5*main"
# PushStatus values the web client treats as a successful write:
# committed, duplicate and postprocessed.
PUSH_SUCCESS = frozenset({1, 8, 9})
USER_AGENT = "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:161.0) Gecko/20100101 Firefox/161.0"
API_HEADERS = {
    "X-Application-Id": "Yamb-web",
    "X-Origin-Service-ID": "27",
    "X-Version": "5",
    "Origin": ORIGIN,
    "Referer": ORIGIN + "/",
    "User-Agent": USER_AGENT,
}
PAYLOAD_HEADER = b"\x05" + bytes(11)
DATA, PROXY_STATUS = 1, 2
PAGE = 50
MAX_PAGES = 2000


class Xiva:
    """One Xiva WebSocket; matches responses to requests by request id."""

    def __init__(self, cookie: str, uid: int, *, url: str = XIVA_URL):
        self.cookie = cookie
        self.uid = uid
        self.url = url
        self.pending: dict[int, asyncio.Future] = {}
        self.request_ids = itertools.count(1)
        self.ws: Any = None
        self.reader: asyncio.Task | None = None

    async def connect(self) -> None:
        # The browser uses a UUID-like 4-4-4-4 hex session id.
        session = "-".join(secrets.token_hex(2) for _ in range(4))
        query = urlencode(
            {"service": XIVA_SERVICE, "session": session, "client": "web_main", "user": self.uid},
            safe="*",
        )
        url = f"{self.url}?{query}"
        try:
            self.ws = await websockets.connect(
                url,
                additional_headers={"Cookie": self.cookie, "Origin": ORIGIN, "User-Agent": USER_AGENT},
                max_size=None,
                open_timeout=15,
            )
        except Exception as error:  # noqa: BLE001 - surface a readable protocol error
            raise TelemostError(f"Не удалось подключиться к Xiva: {error}") from error

        try:
            async with asyncio.timeout(15):
                async for frame in self.ws:
                    if not isinstance(frame, str):
                        continue
                    try:
                        operation = json.loads(frame).get("operation")
                    except json.JSONDecodeError:
                        continue
                    if operation == "subscribed":
                        break
                    if operation == "xivaws-error":
                        raise TelemostError(f"Xiva отклонил подключение: {frame}")
                else:
                    raise TelemostError("Xiva закрыл соединение до подтверждения подписки")
        except TimeoutError as error:
            await self.close()
            raise TelemostError("Xiva не подтвердил подписку за 15 секунд") from error
        except (ConnectionClosed, EOFError, OSError) as error:
            await self.close()
            raise TelemostError(f"Xiva закрыл соединение при подписке: {error}") from error

        self.reader = asyncio.create_task(self._read(), name="xiva-reader")

    @property
    def alive(self) -> bool:
        return self.reader is not None and not self.reader.done()

    async def _read(self) -> None:
        try:
            async for frame in self.ws:
                if isinstance(frame, str):
                    continue  # pings and service operations
                try:
                    kind, header, payload = parse_frame(frame)
                except Exception:  # noqa: BLE001 - one malformed frame must not orphan requests
                    continue
                if kind == DATA:
                    self.resolve(int(header[1]), payload)
                elif kind == PROXY_STATUS:
                    self.resolve(int(header[0]), TelemostError(f"Ошибка Xiva proxy: {header[1]}"))
        except (ConnectionClosed, EOFError, OSError):
            pass  # the server dropped the connection; pending futures are resolved below
        finally:
            for request_id in list(self.pending):
                self.resolve(request_id, TelemostError("Соединение Xiva закрыто"))

    def resolve(self, request_id: int, result: Any) -> None:
        future = self.pending.pop(request_id, None)
        if future is None or future.done():
            return
        if isinstance(result, Exception):
            future.set_exception(result)
        else:
            future.set_result(result)

    async def call(self, method: str, body: dict, timeout: float = 30) -> dict:
        if not self.alive or self.ws is None:
            raise TelemostError("Соединение Xiva не готово")
        request_id = next(self.request_ids)
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        payload = json.dumps({"RequestId": str(uuid.uuid4()), **body}).encode()
        frame = msgpack.packb(DATA) + msgpack.packb([0, request_id, method]) + PAYLOAD_HEADER + payload
        try:
            await self.ws.send(frame)
            return await asyncio.wait_for(future, timeout)
        except TimeoutError as error:
            raise TelemostError(f"Xiva не ответил на {method} за {timeout:g} с") from error
        except (ConnectionClosed, EOFError, OSError) as error:
            raise TelemostError("Соединение Xiva закрыто") from error
        finally:
            self.pending.pop(request_id, None)

    async def close(self) -> None:
        if self.reader:
            self.reader.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self.reader
            self.reader = None
        if self.ws is not None:
            with suppress(Exception):
                await self.ws.close()
            self.ws = None


def parse_frame(frame: bytes) -> tuple[int, list, dict | None]:
    """Split a binary Xiva frame into ``(kind, header, json_body)``."""
    unpacker = msgpack.Unpacker(raw=False, strict_map_key=False)
    unpacker.feed(frame)
    kind = int(unpacker.unpack())
    header = unpacker.unpack()
    offset = unpacker.tell()
    if kind == DATA:
        if offset + len(PAYLOAD_HEADER) > len(frame):
            raise TelemostError("Короткий кадр Xiva")
        return kind, header, json.loads(frame[offset + len(PAYLOAD_HEADER) :])
    return kind, header, None


class TelemostClient:
    """Session facade: HTTP calls plus a lazily connected (and reconnected) Xiva socket.

    ``cookie`` is used verbatim when passed. Otherwise the cookie is re-read from the env
    file before every connection and HTTP request, so re-pasting it does not need a restart.
    """

    def __init__(
        self,
        cookie: str | None = None,
        *,
        env_file: str | None = None,
        api_url: str = API_URL,
        xiva_url: str = XIVA_URL,
    ):
        self._explicit_cookie = cookie
        self._env_file = env_file
        self.api_url = api_url
        self.xiva_url = xiva_url
        self._me: dict | None = None
        self._xiva: Xiva | None = None
        self._http: httpx.AsyncClient | None = None
        self._login_lock = asyncio.Lock()

    # -- session ---------------------------------------------------------

    def _cookie(self) -> str:
        return self._explicit_cookie or load_cookie(self._env_file)

    @property
    def me(self) -> dict | None:
        return self._me

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(headers=API_HEADERS, timeout=30, follow_redirects=True)
        return self._http

    async def __aenter__(self) -> TelemostClient:
        await self.ensure_login()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._xiva:
            with suppress(Exception):
                await self._xiva.close()
            self._xiva = None
        if self._http:
            with suppress(Exception):
                await self._http.aclose()
            self._http = None
        self._me = None

    async def ensure_login(self, *, force: bool = False) -> None:
        cookie = self._cookie()
        if (
            not force
            and self._me is not None
            and self._xiva is not None
            and self._xiva.alive
            and self._xiva.cookie == cookie
        ):
            return
        async with self._login_lock:
            if (
                not force
                and self._me is not None
                and self._xiva is not None
                and self._xiva.alive
                and self._xiva.cookie == cookie
            ):
                return
            uid = session_uid(cookie)
            if self._xiva:
                await self._xiva.close()
            xiva = Xiva(cookie, uid, url=self.xiva_url)
            await xiva.connect()
            try:
                info = (await xiva.call("whoami", {}))["UserInfo"]
            except Exception:
                await xiva.close()
                raise
            organizations = info.get("OrganizationInfos") or [{}]
            self._xiva = xiva
            self._me = {
                "uid": info.get("Uid"),
                "guid": info.get("Guid"),
                "name": info.get("DisplayName"),
                "email": info.get("Email"),
                "organization_id": organizations[0].get("OrganizationId", 0),
                "organization": organizations[0].get("OrganizationName"),
            }

    # -- transports ------------------------------------------------------

    async def fanout(self, method: str, body: dict, timeout: float = 30) -> dict:
        """Call a Xiva method, reconnecting once if the socket died."""
        await self.ensure_login()
        assert self._xiva is not None
        xiva = self._xiva
        try:
            return await xiva.call(method, body, timeout=timeout)
        except TelemostError:
            if xiva.alive:
                raise
            await self.ensure_login(force=True)
            assert self._xiva is not None
            return await self._xiva.call(method, body, timeout=timeout)

    async def api(self, method: str, **params: Any) -> dict:
        """Call the HTTP API with the documented form field ``request``."""
        await self.ensure_login()
        headers = {
            "X-Request-Id": str(uuid.uuid4()),
            "X-Request-Attempt": "0",
            "Cookie": self._cookie(),
        }
        if self._me:
            headers["X-Uid"] = str(self._me["uid"])
            headers["X-Ya-Organization-Id"] = str(self._me["organization_id"])
        request = json.dumps({"method": method, "params": params})
        response = await self.http.post(self.api_url, files={"request": (None, request)}, headers=headers)
        if response.status_code in (401, 403):
            raise AuthError(
                f"Яндекс отклонил сессию (HTTP {response.status_code}). Cookie истёк — обновите его в env-файле."
            )
        response.raise_for_status()
        body = response.json()
        if body.get("status") != "ok":
            raise TelemostError(f"{method}: {body}")
        return body.get("data") or {}

    # -- read methods ---------------------------------------------------

    async def whoami(self) -> dict:
        await self.ensure_login()
        return dict(self._me or {})

    async def chats(self) -> list[Chat]:
        """All root chats (groups and private dialogs), newest activity first."""
        data = await self.fanout("history", {"Limit": 1, "ChatDataFilter": {}, "MinTimestamp": 0})
        chats = [chat_from_history(record) for record in data.get("Chats") or []]
        return sorted(chats, key=lambda chat: chat.last_activity_mcs or 0, reverse=True)

    async def history(
        self,
        conversation_id: str,
        *,
        limit: int = PAGE,
        before: int | None = None,
        is_thread: bool = False,
    ) -> list[Message]:
        """One page of a chat or thread, oldest first."""
        body: dict[str, Any] = {"ChatId": conversation_id, "Limit": max(int(limit), 1)}
        if before:
            body["MaxTimestamp"] = int(before)
        data = await self.fanout("history", body)
        record = next(iter(data.get("Chats") or []), {})
        messages = [
            message_from_server(item["ServerMessage"], conversation_id, is_thread=is_thread)
            for item in record.get("Messages") or []
            if item.get("ServerMessage")
        ]
        return sorted(messages, key=lambda message: message.ts_mcs)

    async def history_since(
        self,
        conversation_id: str,
        since_mcs: int,
        *,
        page: int = PAGE,
        is_thread: bool = False,
    ) -> list[Message]:
        """Every message at or after ``since_mcs``, paging backwards until the window is covered."""
        found: dict[int, Message] = {}
        before: int | None = None
        previous_oldest: int | None = None
        for _ in range(MAX_PAGES):
            batch = await self.history(conversation_id, limit=page, before=before, is_thread=is_thread)
            if not batch:
                break
            for message in batch:
                if message.ts_mcs >= since_mcs:
                    found[message.ts_mcs] = message
            oldest = batch[0].ts_mcs
            if oldest <= since_mcs:
                break
            if previous_oldest is not None and oldest >= previous_oldest:
                break  # server ignored the cursor; do not loop forever
            previous_oldest = oldest
            before = oldest - 1
        else:
            raise TelemostError(f"Слишком длинная история для {conversation_id}: превышен лимит страниц")
        return [found[ts] for ts in sorted(found)]

    async def message_at(self, conversation_id: str, ts_mcs: int) -> Message | None:
        """Fetch one message by its exact timestamp (used to attach a reply to an older parent)."""
        messages = await self.history(conversation_id, limit=2, before=ts_mcs + 1)
        return next((message for message in messages if message.ts_mcs == ts_mcs), None)

    async def thread(
        self, thread_id: str, *, limit: int = PAGE, before: int | None = None
    ) -> tuple[Message | None, list[Message]]:
        """The parent message (when the server returns it) and replies, oldest first."""
        body: dict[str, Any] = {"ChatId": thread_id, "Limit": max(int(limit), 1)}
        if before:
            body["MaxTimestamp"] = int(before)
        data = await self.fanout("history", body)
        record = next(iter(data.get("Chats") or []), {})
        parent_raw = record.get("ThreadParentMessage")
        parent = message_from_server(parent_raw) if parent_raw else None
        replies = [
            message_from_server(item["ServerMessage"], thread_id, is_thread=True)
            for item in record.get("Messages") or []
            if item.get("ServerMessage")
        ]
        return parent, sorted(replies, key=lambda message: message.ts_mcs)

    async def active_threads(self, since_mcs: int) -> list[ThreadRef]:
        """Threads with activity at or after ``since_mcs`` (a late reply does not move the chat)."""
        data = await self.fanout(
            "history", {"Threads": True, "Limit": 0, "ChatDataFilter": {}, "MinTimestamp": int(since_mcs)}
        )
        return [thread_ref_from_history(record) for record in data.get("Chats") or []]

    async def chat_info(self, chat_id: str) -> dict:
        data = await self.api("get_chats_info", chat_ids=[chat_id])
        chats = data.get("chats") or []
        if not chats:
            raise NotFoundError(f"Чат {chat_id} не найден")
        chat = chats[0]
        guids = (chat.get("members") or [])[:200]
        members = await self.users(guids) if guids else []
        return {
            "chat_id": chat_id,
            "name": chat.get("name"),
            "description": chat.get("description"),
            "my_role": chat.get("role"),
            "members_count": chat.get("members_count"),
            "members": members,
        }

    async def users(self, guids: list[str]) -> list[dict]:
        """Employee cards, requested in chunks to stay under the API limit."""
        users: list[dict] = []
        for start in range(0, len(guids), 200):
            data = await self.api("get_users_data", guids=guids[start : start + 200])
            users.extend(user_view(user) for user in data.get("users") or [])
        return users

    async def search_messages(self, query: str, *, chat_id: str | None = None, limit: int = 50) -> list[Message]:
        """Server-side search. Words match only in the exact form given."""
        params: dict[str, Any] = {"query": query, "limit": int(limit), "entities": ["messages"]}
        if chat_id:
            params["chat_id"] = chat_id
        data = await self.api("search", **params)
        items = (data.get("messages") or {}).get("items") or []
        return [message_from_server(item["data"]) for item in items if item.get("data")]

    # -- write methods --------------------------------------------------

    async def send_message(
        self,
        chat_id: str,
        text: str,
        *,
        important: bool = False,
        payload_id: str | None = None,
    ) -> SendResult:
        """Send a text message to a chat or thread. Returns the server timestamp and seqno.

        ``payload_id`` is the client-side message id used for deduplication. The server
        answers ``DUPLICATE`` if the same id is sent twice, so a retry must reuse it.
        """
        if not text or not text.strip():
            raise TelemostError("Текст сообщения пуст")
        plain: dict[str, Any] = {
            "ChatId": chat_id,
            "PayloadId": payload_id or str(uuid.uuid4()),
            "Text": {"MessageText": text},
        }
        if important:
            plain["IsImportant"] = True
        response = await self._push(plain)
        return self._send_result(chat_id, response)

    async def delete_message(self, chat_id: str, ts_mcs: int) -> SendResult:
        """Delete a message by its timestamp. Only the author or a chat admin can do it."""
        response = await self._push({"ChatId": chat_id, "Timestamp": int(ts_mcs)})
        return self._send_result(chat_id, response, fallback_ts=ts_mcs)

    async def _push(self, plain: dict[str, Any]) -> dict:
        """Call the Xiva ``push`` method and raise :class:`PushError` on a non-success status."""
        response = await self.fanout(
            "push",
            {"ClientMessage": {"Plain": plain}, "Meta": {"Origin": 0}},
        )
        status = int(response.get("Status", 1))
        if status not in PUSH_SUCCESS:
            raise PushError(status, response)
        return response

    @staticmethod
    def _send_result(chat_id: str, response: dict, *, fallback_ts: int | None = None) -> SendResult:
        info = response.get("MessageInfo") or {}
        ts_mcs = info.get("TimestampMcs") or fallback_ts
        if not ts_mcs:
            raise TelemostError("Сервер не вернул TimestampMcs записанного сообщения")
        return SendResult(
            chat_id=chat_id,
            ts_mcs=int(ts_mcs),
            seq_no=info.get("SeqNo"),
            version=info.get("Version"),
            status=int(response.get("Status", 1)),
            raw=response,
        )
