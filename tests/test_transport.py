from __future__ import annotations

import asyncio

import httpx
from fixtures import BASE, history_record, server_message

from telemost_reader.client import TelemostClient


def test_api_sends_multipart_request_and_uid_headers():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = request.headers
        captured["body"] = request.content.decode("utf-8", "replace")
        return httpx.Response(200, json={"status": "ok", "data": {"chats": []}})

    async def scenario():
        client = TelemostClient(cookie="Session_id=x|1.")

        async def skip_login():
            return None

        client.ensure_login = skip_login  # type: ignore[method-assign]
        client._me = {"uid": 42, "organization_id": 7}
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            return await client.api("get_chats_info", chat_ids=["3/0/1"])
        finally:
            await client.close()

    result = asyncio.run(scenario())
    assert result == {"chats": []}
    assert captured["headers"]["x-uid"] == "42"
    assert captured["headers"]["x-ya-organization-id"] == "7"
    assert 'name="request"' in captured["body"]
    assert "get_chats_info" in captured["body"]


def test_history_normalizes_and_sorts_messages():
    client = TelemostClient(cookie="Session_id=x|1.")
    calls: list[dict] = []

    async def fake_fanout(method: str, body: dict, timeout: float = 30):
        calls.append(body)
        return {
            "Chats": [
                history_record(
                    "3/0/100",
                    [
                        server_message(BASE + 100, "второе"),
                        server_message(BASE, "первое", replies=2),
                    ],
                )
            ]
        }

    client.fanout = fake_fanout  # type: ignore[method-assign]
    messages = asyncio.run(client.history("3/0/100", limit=10, before=BASE + 500))

    assert [message.text for message in messages] == ["первое", "второе"]
    assert messages[0].thread_id
    assert calls == [{"ChatId": "3/0/100", "Limit": 10, "MaxTimestamp": BASE + 500}]
