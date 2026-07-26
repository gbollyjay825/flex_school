from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from rest_framework.request import Request

from apps.core.idempotency import IdempotencyResult, acquire, complete, digest


@dataclass(frozen=True)
class PaymentMutation:
    result: IdempotencyResult

    @property
    def is_replay(self) -> bool:
        return self.result.is_replay

    @property
    def replay_status(self) -> int:
        return self.result.replay_status or 200

    @property
    def replay_body(self) -> Any:
        return self.result.replay_body

    @property
    def key_digest(self) -> str:
        return self.result.record.key_digest

    def complete(self, *, status_code: int, response_body: Any) -> None:
        complete(
            self.result.record,
            status_code=status_code,
            response_body=response_body,
        )


def begin_payment_mutation(
    *,
    request: Request,
    school_id: UUID,
    canonical_route: str,
) -> PaymentMutation:
    return PaymentMutation(
        acquire(
            principal_id=cast(UUID, request.user.id),
            school_id=school_id,
            key=request.headers.get("Idempotency-Key", ""),
            request_body=request.body,
            method=request.method or "",
            canonical_route=canonical_route,
        )
    )


def key_digest(key: str) -> str:
    return digest(key.encode("utf-8"))
