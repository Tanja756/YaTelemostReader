from __future__ import annotations

import asyncio

import pytest

from telemost_reader.client import TelemostClient
from telemost_reader.errors import PushError, TelemostError


def _client(response: dict, calls: list[tuple[str, dict]]) -> TelemostClient:
    client = TelemostClient(cookie="Session_id=x|1.")

    async def fanout(method: str, body: dict, timeout: float = 30) -> dict:
        calls.append((method, body))
        return response

    client.fanout = fanout
    return client


def _ok(ts: int = 123, seq_no: int = 4, version: int = 1) -> dict:
    return {"Status": 1, "MessageInfo": {"TimestampMcs": ts, "SeqNo": seq_no, "Version": version}}


def test_send_message_builds_plain_payload():
    calls: list[tuple[str, dict]] = []
    result = asyncio.run(_client(_ok(), calls).send_message("chat-1", "Привет"))

    method, body = calls[0]
    assert method == "push"
    plain = body["ClientMessage"]["Plain"]
    assert plain["ChatId"] == "chat-1"
    assert plain["Text"] == {"MessageText": "Привет"}
    assert plain["PayloadId"]
    assert "IsImportant" not in plain
    assert body["Meta"] == {"Origin": 0}
    assert result.ts_mcs == 123
    assert result.seq_no == 4
    assert result.version == 1


def test_send_message_marks_important_and_reuses_payload_id():
    calls: list[tuple[str, dict]] = []
    client = _client(_ok(), calls)
    asyncio.run(client.send_message("chat-1", "Важно", important=True, payload_id="payload-1"))

    plain = calls[0][1]["ClientMessage"]["Plain"]
    assert plain["IsImportant"] is True
    assert plain["PayloadId"] == "payload-1"


def test_send_message_rejects_blank_text():
    calls: list[tuple[str, dict]] = []
    with pytest.raises(TelemostError, match="пуст"):
        asyncio.run(_client(_ok(), calls).send_message("chat-1", "   "))
    assert calls == []


def test_send_message_raises_push_error_on_bad_status():
    calls: list[tuple[str, dict]] = []
    response = {"Status": 7, "MessageInfo": {}}
    with pytest.raises(PushError) as info:
        asyncio.run(_client(response, calls).send_message("chat-1", "Привет"))
    assert info.value.status == 7
    assert "SENDER_NOT_IN_CHAT" in str(info.value)
    assert "не участник" in str(info.value)


def test_send_message_requires_timestamp():
    calls: list[tuple[str, dict]] = []
    with pytest.raises(TelemostError, match="TimestampMcs"):
        asyncio.run(_client({"Status": 1, "MessageInfo": {}}, calls).send_message("chat-1", "Привет"))


def test_delete_message_builds_payload_and_uses_fallback_timestamp():
    calls: list[tuple[str, dict]] = []
    result = asyncio.run(_client({"Status": 1, "MessageInfo": {}}, calls).delete_message("chat-1", 555))

    plain = calls[0][1]["ClientMessage"]["Plain"]
    assert plain == {"ChatId": "chat-1", "Timestamp": 555}
    assert result.ts_mcs == 555
    assert result.chat_id == "chat-1"


def test_postprocessed_status_is_accepted():
    calls: list[tuple[str, dict]] = []
    response = {"Status": 9, "MessageInfo": {"TimestampMcs": 777, "Version": 1}}
    result = asyncio.run(_client(response, calls).send_message("chat-1", "Привет"))
    assert result.status == 9
    assert result.ts_mcs == 777
