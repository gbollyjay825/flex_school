from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from apps.payments.clamav import ClamAVAdapter
from apps.payments.config import PaymentsConfig


class FakeSocket:
    def __init__(self, response: bytes) -> None:
        self.response = response
        self.sent = bytearray()
        self.read = False

    def __enter__(self) -> FakeSocket:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def settimeout(self, value: float) -> None:
        assert value == 2

    def sendall(self, value: bytes) -> None:
        self.sent.extend(value)

    def recv(self, maximum: int) -> bytes:
        if self.read:
            return b""
        self.read = True
        return self.response[:maximum]


def _config() -> PaymentsConfig:
    return PaymentsConfig(
        callback_url="https://flexschools.invalid/payments/callback",
        clamav_host="clamav",
        clamav_port=3310,
        clamav_timeout_seconds=2,
        max_receipt_bytes=10 * 1024 * 1024,
    )


def test_clamav_instream_and_readiness_probe(monkeypatch: Any) -> None:
    responses: Iterator[bytes] = iter(
        (
            b"stream: OK\0",
            b"PONG\0",
            b"ClamAV 1.4.3/12345/Sat Jul 26 00:00:00 2026\0",
        )
    )
    sockets: list[FakeSocket] = []

    def connect(*args: object, **kwargs: object) -> FakeSocket:
        del args, kwargs
        client = FakeSocket(next(responses))
        sockets.append(client)
        return client

    monkeypatch.setattr("apps.payments.clamav.socket.create_connection", connect)
    adapter = ClamAVAdapter(config=_config())
    assert adapter.scan(b"safe image bytes").clean is True
    assert sockets[0].sent.startswith(b"zINSTREAM\0")
    assert sockets[0].sent.endswith(b"\x00\x00\x00\x00")
    assert adapter.probe() is True
