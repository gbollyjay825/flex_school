from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from django.db.models import QuerySet

from apps.academics.models import (
    AnnualEnrolment,
    EnrolmentStatus,
    Guardian,
    SchoolClass,
    Student,
    StudentGuardianRelationship,
)
from apps.billing.models import Invoice, InvoiceState
from apps.communications.models import AudienceKind, MessageChannel, MessageTemplate
from apps.communications.privacy import destination_digest
from apps.communications.templates import validate_recipient_context
from apps.core.errors import NotFoundError, UnprocessableEntityError
from apps.identity.models import School

E164_PATTERN = re.compile(r"^\+[1-9]\d{7,14}$")
OUTSTANDING_STATES = (
    InvoiceState.ISSUED,
    InvoiceState.PART_PAID,
    InvoiceState.OVERDUE,
    InvoiceState.DELIVERY_FAILED,
)


@dataclass(frozen=True)
class AudienceRecipient:
    guardian_id: UUID | None
    student_id: UUID | None
    invoice_id: UUID | None
    destination: str
    recipient_name: str
    context: dict[str, str | int]

    def destination_digest(self, channel: str) -> str:
        return destination_digest(channel, self.destination)

    def checksum(self, channel: str) -> str:
        encoded = json.dumps(
            {
                "guardian_id": str(self.guardian_id) if self.guardian_id else None,
                "student_id": str(self.student_id) if self.student_id else None,
                "invoice_id": str(self.invoice_id) if self.invoice_id else None,
                "channel": channel,
                "destination": self.destination,
                "recipient_name": self.recipient_name,
                "context": self.context,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
        return hashlib.sha256(encoded).hexdigest()


def validate_audience_selector(kind: str, target_id: UUID | None) -> None:
    targeted = {
        AudienceKind.CLASS_GUARDIANS,
        AudienceKind.STUDENT_GUARDIANS,
        AudienceKind.INVOICE_GUARDIAN,
    }
    if kind not in AudienceKind.values:
        raise UnprocessableEntityError(
            code="unsupported_audience",
            message="The requested audience is not supported.",
            details={"audience_kind": kind},
        )
    if kind in targeted and target_id is None:
        raise UnprocessableEntityError(details={"target_id": "This audience requires a target_id."})
    if kind not in targeted and target_id is not None:
        raise UnprocessableEntityError(
            details={"target_id": "This audience does not accept a target_id."}
        )


def _destination(guardian: Guardian, channel: str) -> str:
    if channel == MessageChannel.EMAIL:
        return guardian.normalized_email.strip().lower()
    phone = guardian.normalized_phone.strip()
    return phone if E164_PATTERN.fullmatch(phone) else ""


def _guardian_candidates(
    *,
    school: School,
    template: MessageTemplate,
    relationships: QuerySet[StudentGuardianRelationship] | None = None,
) -> list[AudienceRecipient]:
    if relationships is None:
        guardians = Guardian.objects.filter(
            school=school,
            archived_at__isnull=True,
        ).order_by("id")
        linked: dict[UUID, tuple[UUID | None, str]] = {}
    else:
        rows = list(
            relationships.select_related("guardian", "student").order_by(
                "guardian_id",
                "-is_billing_contact",
                "-is_primary_contact",
                "created_at",
                "id",
            )
        )
        guardian_map: dict[UUID, Guardian] = {}
        linked = {}
        for row in rows:
            guardian_map.setdefault(row.guardian_id, row.guardian)
            linked.setdefault(row.guardian_id, (row.student_id, row.student.full_name))
        guardians = Guardian.objects.filter(id__in=guardian_map)
    recipients: list[AudienceRecipient] = []
    for guardian in guardians:
        destination = _destination(guardian, template.channel)
        if not destination:
            continue
        student_id, student_name = linked.get(guardian.id, (None, ""))
        context: dict[str, str | int] = {
            "recipient_name": guardian.full_name,
            "school_name": school.name,
            "student_name": student_name,
        }
        validate_recipient_context(template, context)
        recipients.append(
            AudienceRecipient(
                guardian_id=guardian.id,
                student_id=student_id,
                invoice_id=None,
                destination=destination,
                recipient_name=guardian.full_name,
                context=context,
            )
        )
    return recipients


def _relationship_queryset(
    *,
    school_id: UUID,
    student_ids: QuerySet[Any] | list[UUID],
) -> QuerySet[StudentGuardianRelationship]:
    return StudentGuardianRelationship.objects.filter(
        school_id=school_id,
        student_id__in=student_ids,
        archived_at__isnull=True,
        guardian__archived_at__isnull=True,
    )


def _invoice_candidates(
    *,
    school: School,
    template: MessageTemplate,
    invoices: QuerySet[Invoice],
    single: bool,
) -> list[AudienceRecipient]:
    grouped: dict[str, dict[str, Any]] = {}
    for invoice in invoices.order_by("id"):
        snapshot = invoice.recipient_snapshot
        destination = str(
            snapshot.get(
                "guardian_email" if template.channel == MessageChannel.EMAIL else "guardian_phone",
                "",
            )
        ).strip()
        if template.channel == MessageChannel.EMAIL:
            destination = destination.lower()
        elif not E164_PATTERN.fullmatch(destination):
            destination = ""
        if not destination:
            continue
        current = grouped.setdefault(
            destination,
            {
                "guardian_id": snapshot.get("guardian_id"),
                "student_id": invoice.student_id,
                "invoice_id": invoice.id if single else None,
                "recipient_name": str(snapshot.get("guardian_name", "")).strip()
                or "Parent or guardian",
                "student_name": str(snapshot.get("student_name", "")).strip(),
                "invoice_number": invoice.invoice_number if single else "",
                "invoice_count": 0,
                "outstanding_amount_kobo": 0,
            },
        )
        current["invoice_count"] += 1
        current["outstanding_amount_kobo"] += invoice.balance_kobo
    recipients: list[AudienceRecipient] = []
    for destination, value in grouped.items():
        guardian_value = value["guardian_id"]
        try:
            guardian_id = UUID(str(guardian_value)) if guardian_value else None
        except ValueError:
            guardian_id = None
        context: dict[str, str | int] = {
            "recipient_name": str(value["recipient_name"]),
            "school_name": school.name,
            "student_name": str(value["student_name"]) if single else "",
            "invoice_number": str(value["invoice_number"]),
            "invoice_count": int(value["invoice_count"]),
            "outstanding_amount_kobo": int(value["outstanding_amount_kobo"]),
            "currency": "NGN",
        }
        validate_recipient_context(template, context)
        recipients.append(
            AudienceRecipient(
                guardian_id=guardian_id,
                student_id=value["student_id"],
                invoice_id=value["invoice_id"],
                destination=destination,
                recipient_name=str(value["recipient_name"]),
                context=context,
            )
        )
    return recipients


def resolve_audience(
    *,
    school_id: UUID,
    template: MessageTemplate,
    audience_kind: str,
    target_id: UUID | None,
) -> list[AudienceRecipient]:
    validate_audience_selector(audience_kind, target_id)
    try:
        school = School.objects.get(id=school_id)
    except School.DoesNotExist as exc:
        raise NotFoundError(message="School was not found.") from exc
    if audience_kind == AudienceKind.ALL_GUARDIANS:
        recipients = _guardian_candidates(school=school, template=template)
    elif audience_kind == AudienceKind.CLASS_GUARDIANS:
        required_target = cast(UUID, target_id)
        if not SchoolClass.objects.filter(
            id=required_target,
            school_id=school_id,
            archived_at__isnull=True,
        ).exists():
            raise NotFoundError(message="Class was not found.")
        student_ids = AnnualEnrolment.objects.filter(
            school_id=school_id,
            school_class_id=required_target,
            status=EnrolmentStatus.ENROLLED,
            archived_at__isnull=True,
        ).values("student_id")
        recipients = _guardian_candidates(
            school=school,
            template=template,
            relationships=_relationship_queryset(
                school_id=school_id,
                student_ids=student_ids,
            ),
        )
    elif audience_kind == AudienceKind.STUDENT_GUARDIANS:
        required_target = cast(UUID, target_id)
        if not Student.objects.filter(
            id=required_target,
            school_id=school_id,
            archived_at__isnull=True,
        ).exists():
            raise NotFoundError(message="Student was not found.")
        recipients = _guardian_candidates(
            school=school,
            template=template,
            relationships=_relationship_queryset(
                school_id=school_id,
                student_ids=[required_target],
            ),
        )
    elif audience_kind == AudienceKind.OUTSTANDING_INVOICE_GUARDIANS:
        recipients = _invoice_candidates(
            school=school,
            template=template,
            invoices=Invoice.objects.filter(
                school_id=school_id,
                state__in=OUTSTANDING_STATES,
                balance_kobo__gt=0,
            ),
            single=False,
        )
    else:
        required_target = cast(UUID, target_id)
        invoices = Invoice.objects.filter(
            id=required_target,
            school_id=school_id,
            state__in=OUTSTANDING_STATES,
            balance_kobo__gt=0,
        )
        if not invoices.exists():
            raise NotFoundError(message="Outstanding invoice was not found.")
        recipients = _invoice_candidates(
            school=school,
            template=template,
            invoices=invoices,
            single=True,
        )
    unique: dict[str, AudienceRecipient] = {}
    for recipient in recipients:
        unique.setdefault(recipient.destination_digest(template.channel), recipient)
    if not unique:
        raise UnprocessableEntityError(
            code="audience_empty",
            message="The selected audience has no deliverable recipients for this channel.",
        )
    return list(unique.values())


def audience_checksum(recipients: list[AudienceRecipient], channel: str) -> str:
    encoded = json.dumps(
        sorted(recipient.checksum(channel) for recipient in recipients),
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(encoded).hexdigest()
