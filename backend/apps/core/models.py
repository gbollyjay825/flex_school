from __future__ import annotations

import uuid

from django.db import models


class UUIDModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimeStampedUUIDModel(UUIDModel):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SchoolScopedModel(TimeStampedUUIDModel):
    school_id = models.UUIDField(db_index=True)

    class Meta:
        abstract = True


class IdempotencyRecord(UUIDModel):
    """A durable replay record scoped to principal, tenant, method, and route."""

    principal_id = models.UUIDField()
    school_id = models.UUIDField(null=True, blank=True)
    key_digest = models.CharField(max_length=64)
    request_digest = models.CharField(max_length=64)
    request_method = models.CharField(max_length=10)
    canonical_route = models.CharField(max_length=255)
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "core_idempotency_records"
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "principal_id",
                    "school_id",
                    "request_method",
                    "canonical_route",
                    "key_digest",
                ],
                name="uq_idempotency_scope_key",
                nulls_distinct=False,
            )
        ]
        indexes = [
            models.Index(fields=["expires_at"], name="idx_idempotency_expiry"),
        ]

    def __str__(self) -> str:
        return f"{self.request_method} {self.canonical_route}:{self.key_digest[:8]}"
