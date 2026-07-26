from __future__ import annotations

import socket
import struct
from dataclasses import dataclass

from apps.jobs.errors import JobError
from apps.jobs.providers.base import (
    ProviderConfigurationError,
    ProviderReadiness,
    provider_mode,
)
from apps.payments.config import (
    PaymentsConfig,
    validate_clamav_configuration,
)

MAX_RESPONSE_BYTES = 4096
STREAM_CHUNK_BYTES = 64 * 1024


@dataclass(frozen=True)
class ScanResult:
    clean: bool
    signature: str = ""


class ClamAVAdapter:
    """Minimal ClamAV clamd INSTREAM client with a bounded response."""

    provider = "clamav"

    def __init__(self, *, config: PaymentsConfig | None = None) -> None:
        self.config = config

    def validate_configuration(self) -> PaymentsConfig:
        if self.config is not None:
            config = self.config
            if not config.clamav_host:
                raise ProviderConfigurationError("clamav", "host is required.")
            if config.clamav_port < 1 or config.clamav_port > 65535:
                raise ProviderConfigurationError("clamav", "port is invalid.")
            return config
        return validate_clamav_configuration()

    def readiness(self, *, probe: bool = False) -> ProviderReadiness:
        configured = False
        try:
            config = self.validate_configuration()
            configured = bool(config.clamav_host)
            if probe:
                self.probe()
        except JobError as exc:
            return ProviderReadiness(
                provider=self.provider,
                configured=configured,
                ready=False,
                mode=provider_mode(),
                reason=exc.safe_message,
            )
        return ProviderReadiness(
            provider=self.provider,
            configured=bool(config.clamav_host),
            ready=True,
            mode=provider_mode(),
            reason="configured and reachable" if probe else "configured",
        )

    def _command(self, command: bytes) -> str:
        config = self.validate_configuration()
        response = bytearray()
        try:
            with socket.create_connection(
                (config.clamav_host, config.clamav_port),
                timeout=config.clamav_timeout_seconds,
            ) as client:
                client.settimeout(config.clamav_timeout_seconds)
                client.sendall(command)
                while len(response) < MAX_RESPONSE_BYTES:
                    chunk = client.recv(min(1024, MAX_RESPONSE_BYTES - len(response)))
                    if not chunk:
                        break
                    response.extend(chunk)
                    if b"\0" in chunk or b"\n" in chunk:
                        break
        except (OSError, TimeoutError) as exc:
            raise JobError(
                code="clamav_unavailable",
                message="The malware scanner is unavailable.",
                retryable=True,
            ) from exc
        return bytes(response).rstrip(b"\0\r\n").decode("utf-8", errors="replace")

    def probe(self) -> bool:
        if self._command(b"zPING\0") != "PONG":
            raise JobError(
                code="clamav_invalid_response",
                message="The malware scanner did not respond to its readiness probe.",
                retryable=True,
            )
        version = self._command(b"zVERSION\0")
        if not version.startswith("ClamAV "):
            raise JobError(
                code="clamav_invalid_response",
                message="The malware scanner returned an invalid version.",
                retryable=True,
            )
        return True

    def scan(self, content: bytes) -> ScanResult:
        config = self.validate_configuration()
        if not content or len(content) > config.max_receipt_bytes:
            raise ValueError("Receipt content is empty or exceeds the configured maximum.")
        response = bytearray()
        try:
            with socket.create_connection(
                (config.clamav_host, config.clamav_port),
                timeout=config.clamav_timeout_seconds,
            ) as client:
                client.settimeout(config.clamav_timeout_seconds)
                client.sendall(b"zINSTREAM\0")
                for offset in range(0, len(content), STREAM_CHUNK_BYTES):
                    chunk = content[offset : offset + STREAM_CHUNK_BYTES]
                    client.sendall(struct.pack("!I", len(chunk)))
                    client.sendall(chunk)
                client.sendall(struct.pack("!I", 0))
                while len(response) < MAX_RESPONSE_BYTES:
                    chunk = client.recv(min(1024, MAX_RESPONSE_BYTES - len(response)))
                    if not chunk:
                        break
                    response.extend(chunk)
                    if b"\0" in chunk or b"\n" in chunk:
                        break
        except (OSError, TimeoutError) as exc:
            raise JobError(
                code="clamav_unavailable",
                message="The malware scanner is unavailable.",
                retryable=True,
            ) from exc
        line = bytes(response).rstrip(b"\0\r\n").decode("utf-8", errors="replace")
        if line.endswith(" OK"):
            return ScanResult(clean=True)
        if line.endswith(" FOUND"):
            prefix = line.rsplit(" FOUND", 1)[0]
            signature = prefix.split(": ", 1)[-1][:120]
            return ScanResult(clean=False, signature=signature)
        if line.endswith(" ERROR"):
            raise JobError(
                code="clamav_scan_error",
                message="The malware scanner could not inspect the receipt.",
                retryable=True,
            )
        raise JobError(
            code="clamav_invalid_response",
            message="The malware scanner returned an invalid response.",
            retryable=True,
        )
