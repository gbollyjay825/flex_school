from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.errors import ConflictError
from apps.core.models import IdempotencyRecord


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


@dataclass(frozen=True)
class IdempotencyResult:
    record: IdempotencyRecord
    replay_status: int | None
    replay_body: Any

    @property
    def is_replay(self) -> bool:
        return self.replay_status is not None


@transaction.atomic
def acquire(
    *,
    principal_id: UUID,
    school_id: UUID | None,
    key: str,
    request_body: bytes,
    method: str,
    canonical_route: str,
    ttl: timedelta = timedelta(hours=24),
) -> IdempotencyResult:
    if not key or len(key) > 200:
        raise ConflictError(
            code="idempotency_key_required",
            message="A valid Idempotency-Key header is required.",
        )
    key_digest = digest(key.encode())
    request_digest = digest(request_body)
    scope = {
        "principal_id": principal_id,
        "school_id": school_id,
        "request_method": method.upper(),
        "canonical_route": canonical_route,
        "key_digest": key_digest,
    }
    try:
        record, created = IdempotencyRecord.objects.select_for_update().get_or_create(
            **scope,
            defaults={
                "request_digest": request_digest,
                "expires_at": timezone.now() + ttl,
            },
        )
    except IntegrityError:
        record = IdempotencyRecord.objects.select_for_update().get(**scope)
        created = False
    if not created and record.request_digest != request_digest:
        raise ConflictError(
            code="idempotency_key_reused",
            message="This Idempotency-Key was already used for a different request.",
        )
    if not created and record.completed_at is None:
        raise ConflictError(
            code="idempotency_request_in_progress",
            message="A request with this Idempotency-Key is still in progress.",
        )
    return IdempotencyResult(record, record.response_status, record.response_body)


def complete(record: IdempotencyRecord, *, status_code: int, response_body: Any) -> None:
    if record.completed_at is not None:
        return
    IdempotencyRecord.objects.filter(id=record.id, completed_at__isnull=True).update(
        response_status=status_code,
        response_body=response_body,
        completed_at=timezone.now(),
    )
