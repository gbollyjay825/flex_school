from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from rest_framework.request import Request

from apps.core.idempotency import IdempotencyResult, acquire, complete


@dataclass(frozen=True)
class CommunicationMutation:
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

    def complete(self, *, status_code: int, response_body: Any) -> None:
        complete(
            self.result.record,
            status_code=status_code,
            response_body=response_body,
        )


def begin_communication_mutation(
    *,
    request: Request,
    school_id: UUID,
    canonical_route: str,
) -> CommunicationMutation:
    return CommunicationMutation(
        acquire(
            principal_id=cast(UUID, request.user.id),
            school_id=school_id,
            key=request.headers.get("Idempotency-Key", ""),
            request_body=request.body,
            method=str(request.method),
            canonical_route=canonical_route,
        )
    )
