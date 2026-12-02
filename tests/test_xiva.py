from __future__ import annotations

import asyncio
import json

import msgpack
import websockets

from telemost_reader.client import DATA, PAYLOAD_HEADER, Xiva, parse_frame


def test_xiva_handshake_and_call():
    async def handler(socket):
        await socket.send(json.dumps({"operation": "subscribed"}))
        async for frame in socket:
            if isinstance(frame, str):
                continue
            kind, header, _body = parse_frame(frame)
            assert kind == DATA
            reply = json.dumps({"UserInfo": {"Uid": 1, "DisplayName": "Тест"}}).encode()
            await socket.send(msgpack.packb(DATA) + msgpack.packb([0, header[1], header[2]]) + PAYLOAD_HEADER + reply)

    async def scenario():
        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            xiva = Xiva("Session_id=x|1.", 1, url=f"ws://127.0.0.1:{port}/v2/subscribe/websocket")
            await xiva.connect()
            try:
                return await xiva.call("whoami", {})
            finally:
                await xiva.close()

    result = asyncio.run(scenario())
    assert result["UserInfo"]["DisplayName"] == "Тест"


def test_close_survives_dropped_connection():
    from websockets.exceptions import ConnectionClosedError

    class BrokenSocket:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise ConnectionClosedError(None, None)

        async def close(self):
            return None

    async def scenario():
        xiva = Xiva("Session_id=x|1.", 1)
        xiva.ws = BrokenSocket()
        xiva.reader = asyncio.create_task(xiva._read())
        await xiva.reader
        await xiva.close()

    asyncio.run(scenario())
