from __future__ import annotations

from typing import Any

from django.db import models

from apps.core.models import UUIDModel

FLEXFEES_DESTINATION = "https://flexfees.lsq.app/"


class FlexFeesHandoffEvent(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="flexfees_handoff_events",
    )
    invoice = models.ForeignKey(
        "billing.Invoice",
        on_delete=models.PROTECT,
        related_name="flexfees_handoff_events",
    )
    payment_link = models.ForeignKey(
        "billing.PublicPaymentLink",
        on_delete=models.PROTECT,
        related_name="flexfees_handoff_events",
    )
    destination_url = models.URLField(
        max_length=200,
        default=FLEXFEES_DESTINATION,
        editable=False,
    )
    actor_context = models.CharField(
        max_length=32,
        default="public_payment_link",
        editable=False,
    )
    idempotency_key_digest = models.CharField(max_length=64)
    request_id = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "lending_flexfees_handoff_events"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["payment_link", "idempotency_key_digest"],
                name="uq_flexfees_handoff_link_key",
            ),
            models.CheckConstraint(
                condition=models.Q(destination_url=FLEXFEES_DESTINATION),
                name="ck_flexfees_handoff_exact_destination",
            ),
            models.CheckConstraint(
                condition=models.Q(actor_context="public_payment_link"),
                name="ck_flexfees_handoff_actor_context",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "created_at"],
                name="idx_flexfees_handoff_school",
            ),
            models.Index(
                fields=["invoice", "created_at"],
                name="idx_flexfees_handoff_invoice",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("FlexFees handoff events are append-only")
        if self.destination_url != FLEXFEES_DESTINATION:
            raise RuntimeError("FlexFees destination is fixed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("FlexFees handoff events cannot be deleted")
