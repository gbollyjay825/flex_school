from __future__ import annotations

import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies: list[tuple[str, str]] = []

    operations = [
        migrations.CreateModel(
            name="IdempotencyRecord",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("principal_id", models.UUIDField()),
                ("school_id", models.UUIDField(blank=True, null=True)),
                ("key_digest", models.CharField(max_length=64)),
                ("request_digest", models.CharField(max_length=64)),
                ("request_method", models.CharField(max_length=10)),
                ("canonical_route", models.CharField(max_length=255)),
                ("response_status", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("response_body", models.JSONField(blank=True, null=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("expires_at", models.DateTimeField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "db_table": "core_idempotency_records",
                "indexes": [
                    models.Index(fields=["expires_at"], name="idx_idempotency_expiry"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=(
                            "principal_id",
                            "school_id",
                            "request_method",
                            "canonical_route",
                            "key_digest",
                        ),
                        name="uq_idempotency_scope_key",
                        nulls_distinct=False,
                    ),
                ],
            },
        ),
    ]
