from __future__ import annotations

import json

import msgpack

from telemost_reader.client import DATA, PAYLOAD_HEADER, parse_frame


def test_parse_data_frame():
    payload = json.dumps({"UserInfo": {"Uid": 1}}).encode()
    frame = msgpack.packb(DATA) + msgpack.packb([0, 7, "whoami"]) + PAYLOAD_HEADER + payload
    kind, header, body = parse_frame(frame)
    assert kind == DATA
    assert header == [0, 7, "whoami"]
    assert body == {"UserInfo": {"Uid": 1}}


def test_parse_proxy_status_frame():
    frame = msgpack.packb(2) + msgpack.packb([7, 503])
    kind, header, body = parse_frame(frame)
    assert kind == 2
    assert header == [7, 503]
    assert body is None
