from __future__ import annotations

import json
import os
import re
import stat
import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.core.validators import validate_email
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.academics.models import (
    Guardian,
    RelationshipType,
    Student,
    StudentGuardianRelationship,
    StudentStatus,
)
from apps.billing.documents import canonical_json, checksum
from apps.billing.models import (
    BatchRecipientStatus,
    BillingDocumentType,
    FeeSchedule,
    FeeScheduleItem,
    FeeScheduleScope,
    FeeScheduleStatus,
    Invoice,
    InvoiceBatch,
    InvoiceBatchRecipient,
    InvoiceBatchStatus,
    InvoiceState,
    PublicPaymentLink,
)
from apps.billing.services import generate_invoice_document
from apps.billing.tokens import payment_link_token, payment_link_token_digest
from apps.communications.models import (
    MessageChannel,
    MessageTemplate,
    TemplatePurpose,
    TemplateStatus,
)
from apps.core.tenant import set_platform_context
from apps.identity.models import (
    Membership,
    MembershipStatus,
    School,
    SchoolStatus,
    User,
    UserStatus,
)
from apps.payments.paystack import link_school_subaccount
from apps.rbac.models import (
    AuditEvent,
    Role,
    RoleAssignment,
    RoleCode,
    effective_role_assignment_q,
)
from apps.rbac.services import record_audit_event

CONFIG_MODE_ALLOWLIST = frozenset({0o400, 0o600})
RELEASE_SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
AUTH0_SUBJECT_PATTERN = re.compile(r"^[^\s\x00-\x1f]{3,255}$")
PAYSTACK_SUBACCOUNT_PATTERN = re.compile(r"^ACCT_[A-Za-z0-9_-]{4,115}$")
PLACEHOLDER_EMAIL_DOMAINS = frozenset(
    {
        "example.com",
        "example.net",
        "example.org",
        "example.invalid",
        "localhost",
    }
)
SMOKE_NAMESPACE = UUID("b6599d2c-9063-49d4-9c8d-a6d52207655a")
SMOKE_SCHOOL_SLUG = "flexschools-release-verification"
OTHER_SCHOOL_SLUG = "flexschools-release-cross-tenant"
CONTROLLED_AMOUNT_KOBO = 10_000


def _is_root_owned(path: Path) -> bool:
    return path.stat().st_uid == 0


@dataclass(frozen=True)
class SmokeIdentity:
    email: str
    auth0_subject: str
    full_name: str


@dataclass(frozen=True)
class SmokeConfiguration:
    release_sha: str
    school_admin: SmokeIdentity
    support_admin: SmokeIdentity
    parent: SmokeIdentity
    paystack_subaccount_code: str
    school_id: UUID
    other_school_id: UUID
    parent_invoice_id: UUID
    unrelated_invoice_id: UUID
    billing_document_id: UUID
    message_template_id: UUID
    payment_link_id: UUID


def _required_text(document: dict[str, Any], field: str, *, maximum: int = 320) -> str:
    value = document.get(field)
    if not isinstance(value, str):
        raise CommandError(f"Release smoke configuration field {field} must be text.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > maximum or any(character in cleaned for character in "\r\n"):
        raise CommandError(f"Release smoke configuration field {field} is invalid.")
    return cleaned


def _required_uuid(document: dict[str, Any], field: str) -> UUID:
    raw = _required_text(document, field, maximum=36)
    try:
        value = UUID(raw)
    except ValueError as exc:
        raise CommandError(f"Release smoke configuration field {field} must be a UUID.") from exc
    if value.int == 0:
        raise CommandError(f"Release smoke configuration field {field} cannot be nil.")
    return value


def _identity(document: dict[str, Any], prefix: str) -> SmokeIdentity:
    email = _required_text(document, f"{prefix}_email").lower()
    try:
        validate_email(email)
    except ValidationError as exc:
        raise CommandError(f"Release smoke {prefix} email is invalid.") from exc
    domain = email.rsplit("@", maxsplit=1)[1]
    if domain in PLACEHOLDER_EMAIL_DOMAINS or domain.endswith(".invalid"):
        raise CommandError(f"Release smoke {prefix} email cannot use a placeholder domain.")
    subject = _required_text(document, f"{prefix}_auth0_subject", maximum=255)
    if AUTH0_SUBJECT_PATTERN.fullmatch(subject) is None:
        raise CommandError(f"Release smoke {prefix} Auth0 subject is invalid.")
    full_name = _required_text(document, f"{prefix}_full_name", maximum=200)
    return SmokeIdentity(email=email, auth0_subject=subject, full_name=full_name)


def load_configuration(path: Path) -> SmokeConfiguration:
    if not path.is_file() or path.is_symlink():
        raise CommandError("Release smoke configuration must be a regular, non-symlink file.")
    if stat.S_IMODE(path.stat().st_mode) not in CONFIG_MODE_ALLOWLIST:
        raise CommandError("Release smoke configuration mode must be 0400 or 0600.")
    try:
        raw_document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CommandError(f"Release smoke configuration is invalid JSON: {exc}") from exc
    if not isinstance(raw_document, dict):
        raise CommandError("Release smoke configuration must be a JSON object.")
    document = raw_document
    release_sha = _required_text(document, "release_sha", maximum=40)
    if RELEASE_SHA_PATTERN.fullmatch(release_sha) is None:
        raise CommandError("Release smoke configuration requires a full lowercase Git SHA.")
    identities = (
        _identity(document, "school_admin"),
        _identity(document, "support_admin"),
        _identity(document, "parent"),
    )
    if len({identity.email for identity in identities}) != len(identities):
        raise CommandError("Release smoke identities must use distinct email addresses.")
    if len({identity.auth0_subject for identity in identities}) != len(identities):
        raise CommandError("Release smoke identities must use distinct Auth0 subjects.")
    subaccount = _required_text(document, "paystack_subaccount_code", maximum=120)
    if PAYSTACK_SUBACCOUNT_PATTERN.fullmatch(subaccount) is None:
        raise CommandError("Release smoke Paystack subaccount code is invalid.")
    if (
        _required_text(document, "paystack_subaccount_purpose", maximum=40)
        != "release_verification"
    ):
        raise CommandError(
            "Release smoke requires an explicitly dedicated verification subaccount."
        )
    identifiers = {
        field: _required_uuid(document, field)
        for field in (
            "school_id",
            "other_school_id",
            "parent_invoice_id",
            "unrelated_invoice_id",
            "billing_document_id",
            "message_template_id",
            "payment_link_id",
        )
    }
    if len(set(identifiers.values())) != len(identifiers):
        raise CommandError("Release smoke UUID fields must be distinct.")
    return SmokeConfiguration(
        release_sha=release_sha,
        school_admin=identities[0],
        support_admin=identities[1],
        parent=identities[2],
        paystack_subaccount_code=subaccount,
        school_id=identifiers["school_id"],
        other_school_id=identifiers["other_school_id"],
        parent_invoice_id=identifiers["parent_invoice_id"],
        unrelated_invoice_id=identifiers["unrelated_invoice_id"],
        billing_document_id=identifiers["billing_document_id"],
        message_template_id=identifiers["message_template_id"],
        payment_link_id=identifiers["payment_link_id"],
    )


def _derived_id(config: SmokeConfiguration, name: str) -> UUID:
    return uuid.uuid5(
        SMOKE_NAMESPACE,
        f"{config.release_sha}:{config.school_id}:{name}",
    )


def _reject_bootstrap_admin_overlap(config: SmokeConfiguration) -> None:
    bootstrap_email = os.getenv("FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
    bootstrap_subject = os.getenv("FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT", "").strip()
    if not bootstrap_email or not bootstrap_subject:
        raise CommandError(
            "The first platform-admin identity must be configured before release "
            "smoke provisioning."
        )
    for identity in (
        config.school_admin,
        config.support_admin,
        config.parent,
    ):
        if identity.email == bootstrap_email or identity.auth0_subject == bootstrap_subject:
            raise CommandError(
                "Release smoke identities must not overlap the first platform admin."
            )


def _stable_school_id(config: SmokeConfiguration, name: str) -> UUID:
    return uuid.uuid5(
        SMOKE_NAMESPACE,
        f"{config.school_id}:{name}",
    )


def _exact_user(identity: SmokeIdentity) -> User:
    matches = list(
        User.objects.filter(
            Q(email__iexact=identity.email) | Q(auth0_subject=identity.auth0_subject)
        ).order_by("id")[:2]
    )
    if len(matches) > 1:
        raise CommandError("Release smoke identity email and Auth0 subject are split across users.")
    if matches:
        user = matches[0]
        if (
            user.email != identity.email
            or user.auth0_subject != identity.auth0_subject
            or user.full_name != identity.full_name
            or user.status != UserStatus.ACTIVE
        ):
            raise CommandError(
                "An existing release smoke identity does not exactly match the configuration."
            )
        return user
    return User.objects.create_user(
        email=identity.email,
        auth0_subject=identity.auth0_subject,
        full_name=identity.full_name,
        status=UserStatus.ACTIVE,
    )


def _exact_school(
    *,
    school_id: UUID,
    slug: str,
    name: str,
    contact_email: str,
    allowed_statuses: frozenset[str],
    initial_status: str,
) -> School:
    matches = list(School.objects.filter(Q(id=school_id) | Q(slug=slug)).order_by("id")[:2])
    if len(matches) > 1:
        raise CommandError("Release smoke school UUID and slug are split across records.")
    if matches:
        school = matches[0]
        if (
            school.id != school_id
            or school.slug != slug
            or school.name != name
            or school.legal_name != name
            or school.contact_email != contact_email
            or school.country_code != "NG"
            or school.timezone != "Africa/Lagos"
            or school.plan_code != "internal-release-verification"
            or school.status not in allowed_statuses
            or school.metadata.get("release_smoke_fixture") is not True
        ):
            raise CommandError(
                "An existing school collides with the isolated release smoke tenant."
            )
        return school
    now = timezone.now()
    return School.objects.create(
        id=school_id,
        name=name,
        slug=slug,
        legal_name=name,
        contact_email=contact_email,
        country_code="NG",
        timezone="Africa/Lagos",
        plan_code="internal-release-verification",
        status=initial_status,
        onboarding_step=(
            "payment_account" if initial_status != SchoolStatus.ACTIVE else "complete"
        ),
        onboarding_completed_at=now if initial_status == SchoolStatus.ACTIVE else None,
        activated_at=now if initial_status == SchoolStatus.ACTIVE else None,
        metadata={"release_smoke_fixture": True},
    )


def _exact_membership(user: User, school: School, title: str) -> Membership:
    membership, created = Membership.objects.get_or_create(
        user=user,
        school=school,
        defaults={
            "status": MembershipStatus.ACTIVE,
            "title": title,
            "activated_at": timezone.now(),
        },
    )
    if not created and (
        membership.status != MembershipStatus.ACTIVE
        or membership.title != title
        or membership.activated_at is None
        or membership.suspended_at is not None
        or membership.revoked_at is not None
    ):
        raise CommandError("An existing release smoke membership does not exactly match.")
    return membership


def _exact_role_assignment(
    *,
    user: User,
    role_code: str,
    school: School | None,
    assigned_by: User,
) -> RoleAssignment:
    try:
        role = Role.objects.get(code=role_code)
    except Role.DoesNotExist as exc:
        raise CommandError("The required RBAC catalog has not been bootstrapped.") from exc
    assignment = RoleAssignment.objects.filter(
        user=user,
        role=role,
        school=school,
        revoked_at__isnull=True,
    ).first()
    if assignment is not None:
        if (
            assignment.assigned_by != assigned_by
            or assignment.assignment_reason != "Production release verification identity"
        ):
            raise CommandError("An existing release smoke role assignment does not exactly match.")
        return assignment
    return RoleAssignment.objects.create(
        user=user,
        role=role,
        school=school,
        assigned_by=assigned_by,
        assignment_reason="Production release verification identity",
    )


def _assert_exact_instance(
    instance: Any,
    expected: dict[str, Any],
    *,
    label: str,
) -> None:
    mismatches = [field for field, value in expected.items() if getattr(instance, field) != value]
    if mismatches:
        raise CommandError(
            f"Existing {label} does not match the release fixture: {', '.join(mismatches)}."
        )


def _validate_effective_scopes(
    *,
    school: School,
    school_admin: User,
    support_admin: User,
    parent: User,
    parent_student: Student,
) -> None:
    expected_assignments = {
        school_admin.id: {(RoleCode.SCHOOL_ADMIN, school.id)},
        support_admin.id: {(RoleCode.SUPPORT_ADMIN, None)},
        parent.id: {(RoleCode.PARENT, school.id)},
    }
    for user in (school_admin, support_admin, parent):
        assignments = set(
            RoleAssignment.objects.filter(
                effective_role_assignment_q(),
                user=user,
                revoked_at__isnull=True,
            ).values_list("role__code", "school_id")
        )
        if assignments != expected_assignments[user.id]:
            raise CommandError(
                f"Release smoke identity {user.email} has unexpected effective roles."
            )
    for user in (school_admin, parent):
        active_school_ids = set(
            Membership.objects.filter(
                user=user,
                status=MembershipStatus.ACTIVE,
            ).values_list("school_id", flat=True)
        )
        if active_school_ids != {school.id}:
            raise CommandError(
                f"Release smoke identity {user.email} has unexpected active memberships."
            )
    if Membership.objects.filter(
        user=support_admin,
        status=MembershipStatus.ACTIVE,
    ).exists():
        raise CommandError(
            "The release support identity must not have an active school membership."
        )
    parent_relationships = set(
        StudentGuardianRelationship.objects.filter(
            school=school,
            guardian__user=parent,
            guardian__archived_at__isnull=True,
            archived_at__isnull=True,
        ).values_list("student_id", flat=True)
    )
    if parent_relationships != {parent_student.id}:
        raise CommandError(
            "The release parent identity has unexpected active student relationships."
        )


def _create_base_records(
    config: SmokeConfiguration,
) -> tuple[School, User, User, User, Student, Student, Guardian]:
    with transaction.atomic():
        set_platform_context()
        school_admin = _exact_user(config.school_admin)
        support_admin = _exact_user(config.support_admin)
        parent = _exact_user(config.parent)
        school = _exact_school(
            school_id=config.school_id,
            slug=SMOKE_SCHOOL_SLUG,
            name="FlexSchools Release Verification School",
            contact_email=school_admin.email,
            allowed_statuses=frozenset({SchoolStatus.ONBOARDING, SchoolStatus.ACTIVE}),
            initial_status=SchoolStatus.ONBOARDING,
        )
        _exact_school(
            school_id=config.other_school_id,
            slug=OTHER_SCHOOL_SLUG,
            name="FlexSchools Cross-Tenant Verification School",
            contact_email=support_admin.email,
            allowed_statuses=frozenset({SchoolStatus.ACTIVE}),
            initial_status=SchoolStatus.ACTIVE,
        )
        _exact_membership(school_admin, school, "Release verification administrator")
        _exact_membership(parent, school, "Release verification parent")
        _exact_role_assignment(
            user=school_admin,
            role_code=RoleCode.SCHOOL_ADMIN,
            school=school,
            assigned_by=support_admin,
        )
        _exact_role_assignment(
            user=parent,
            role_code=RoleCode.PARENT,
            school=school,
            assigned_by=support_admin,
        )
        _exact_role_assignment(
            user=support_admin,
            role_code=RoleCode.SUPPORT_ADMIN,
            school=None,
            assigned_by=support_admin,
        )
        parent_student_id = _derived_id(config, "parent-student")
        unrelated_student_id = _derived_id(config, "unrelated-student")
        parent_student, _ = Student.objects.get_or_create(
            id=parent_student_id,
            defaults={
                "school": school,
                "student_number": f"REL-{config.release_sha[:8]}-PARENT",
                "first_name": "Release",
                "middle_name": "",
                "last_name": "Verification",
                "status": StudentStatus.ACTIVE,
            },
        )
        _assert_exact_instance(
            parent_student,
            {
                "school_id": school.id,
                "student_number": f"REL-{config.release_sha[:8]}-PARENT",
                "first_name": "Release",
                "middle_name": "",
                "last_name": "Verification",
                "status": StudentStatus.ACTIVE,
                "archived_at": None,
            },
            label="parent-scoped student",
        )
        unrelated_student, _ = Student.objects.get_or_create(
            id=unrelated_student_id,
            defaults={
                "school": school,
                "student_number": f"REL-{config.release_sha[:8]}-OTHER",
                "first_name": "Cross-Scope",
                "middle_name": "",
                "last_name": "Verification",
                "status": StudentStatus.ACTIVE,
            },
        )
        _assert_exact_instance(
            unrelated_student,
            {
                "school_id": school.id,
                "student_number": f"REL-{config.release_sha[:8]}-OTHER",
                "first_name": "Cross-Scope",
                "middle_name": "",
                "last_name": "Verification",
                "status": StudentStatus.ACTIVE,
                "archived_at": None,
            },
            label="unrelated student",
        )
        guardian, _ = Guardian.objects.get_or_create(
            id=_stable_school_id(config, "parent-guardian"),
            defaults={
                "school": school,
                "user": parent,
                "full_name": parent.full_name,
                "email": parent.email,
                "normalized_email": parent.email,
                "phone": "",
                "normalized_phone": "",
            },
        )
        _assert_exact_instance(
            guardian,
            {
                "school_id": school.id,
                "user_id": parent.id,
                "full_name": parent.full_name,
                "email": parent.email,
                "normalized_email": parent.email,
                "phone": "",
                "normalized_phone": "",
                "archived_at": None,
            },
            label="parent guardian",
        )
        relationship, _ = StudentGuardianRelationship.objects.get_or_create(
            id=_derived_id(config, "parent-relationship"),
            defaults={
                "school": school,
                "student": parent_student,
                "guardian": guardian,
                "relationship_type": RelationshipType.GUARDIAN,
                "is_primary_contact": True,
                "is_billing_contact": True,
                "is_pickup_authorized": False,
            },
        )
        _assert_exact_instance(
            relationship,
            {
                "school_id": school.id,
                "student_id": parent_student.id,
                "guardian_id": guardian.id,
                "relationship_type": RelationshipType.GUARDIAN,
                "is_primary_contact": True,
                "is_billing_contact": True,
                "is_pickup_authorized": False,
                "archived_at": None,
            },
            label="parent relationship",
        )
        _validate_effective_scopes(
            school=school,
            school_admin=school_admin,
            support_admin=support_admin,
            parent=parent,
            parent_student=parent_student,
        )
    return (
        school,
        school_admin,
        support_admin,
        parent,
        parent_student,
        unrelated_student,
        guardian,
    )


def _activate_provider_backed_school(
    config: SmokeConfiguration,
    school: School,
    support_admin: User,
) -> School:
    account, readiness = link_school_subaccount(
        school_id=school.id,
        subaccount_code=config.paystack_subaccount_code,
        reason=f"Production release verification for {config.release_sha}",
        actor=support_admin,
        request_id=f"release-smoke-{config.release_sha}",
        ip_address=None,
    )
    if (
        not readiness.settlement_ready
        or readiness.provider_reference != config.paystack_subaccount_code
        or not readiness.active
        or not readiness.is_verified
        or readiness.currency != "NGN"
    ):
        raise CommandError("The configured Paystack subaccount is not settlement-ready.")
    if (
        account.provider != "paystack"
        or account.provider_reference != config.paystack_subaccount_code
        or not account.provider_id
        or not account.active
        or not account.is_verified
        or account.currency != "NGN"
        or re.fullmatch(r"[0-9a-f]{64}", account.response_digest) is None
    ):
        raise CommandError(
            "The configured Paystack subaccount did not satisfy the live account invariants."
        )
    with transaction.atomic():
        set_platform_context()
        school = School.objects.select_for_update().get(id=school.id)
        if not school.payment_account_ready:
            raise CommandError("Provider verification did not make the smoke school ready.")
        if school.status not in {SchoolStatus.ONBOARDING, SchoolStatus.ACTIVE}:
            raise CommandError("The smoke school is not eligible for activation.")
        if school.status != SchoolStatus.ACTIVE:
            now = timezone.now()
            school.status = SchoolStatus.ACTIVE
            school.onboarding_step = "complete"
            school.onboarding_completed_at = now
            school.activated_at = now
            school.save(
                update_fields=[
                    "status",
                    "onboarding_step",
                    "onboarding_completed_at",
                    "activated_at",
                    "updated_at",
                ]
            )
    return school


def _recipient_snapshot(
    *,
    student: Student,
    guardian_id: UUID,
    guardian_name: str,
    guardian_email: str,
) -> dict[str, Any]:
    return {
        "student_id": str(student.id),
        "student_number": student.student_number,
        "student_name": student.full_name,
        "guardian_id": str(guardian_id),
        "guardian_name": guardian_name,
        "guardian_email": guardian_email,
        "guardian_phone": "",
    }


def _create_billing_records(
    *,
    config: SmokeConfiguration,
    school: School,
    school_admin: User,
    parent_student: Student,
    unrelated_student: Student,
    guardian: Guardian,
) -> tuple[Invoice, Invoice, MessageTemplate]:
    now = timezone.now()
    due_date = timezone.localdate() + timedelta(days=30)
    schedule_id = _derived_id(config, "fee-schedule")
    fee_item_id = _derived_id(config, "fee-item")
    fee_snapshot = [
        {
            "item_id": str(fee_item_id),
            "code": "release-verification",
            "name": "Release verification fee",
            "description": "Controlled low-value production release payment",
            "amount_kobo": CONTROLLED_AMOUNT_KOBO,
            "mandatory": True,
            "sort_order": 0,
        }
    ]
    fee_digest = checksum(canonical_json(fee_snapshot))
    parent_snapshot = _recipient_snapshot(
        student=parent_student,
        guardian_id=guardian.id,
        guardian_name=guardian.full_name,
        guardian_email=guardian.normalized_email,
    )
    unrelated_snapshot = _recipient_snapshot(
        student=unrelated_student,
        guardian_id=_derived_id(config, "unrelated-guardian"),
        guardian_name="Cross-Scope Verification Recipient",
        guardian_email="",
    )
    with transaction.atomic():
        set_platform_context()
        schedule = FeeSchedule.objects.filter(id=schedule_id).first()
        if schedule is None:
            schedule = FeeSchedule.objects.create(
                id=schedule_id,
                school=school,
                family_id=_derived_id(config, "fee-family"),
                version=1,
                name=f"Release verification {config.release_sha[:12]}",
                description="Isolated production release verification schedule",
                scope=FeeScheduleScope.SCHOOL,
                status=FeeScheduleStatus.DRAFT,
                effective_from=timezone.localdate(),
                effective_to=due_date,
                created_by=school_admin,
            )
            FeeScheduleItem.objects.create(
                id=fee_item_id,
                school=school,
                schedule=schedule,
                code="release-verification",
                name="Release verification fee",
                description="Controlled low-value production release payment",
                amount_kobo=CONTROLLED_AMOUNT_KOBO,
                mandatory=True,
                sort_order=0,
            )
            schedule.status = FeeScheduleStatus.PUBLISHED
            schedule.published_at = now
            schedule.published_by = school_admin
            schedule.save(update_fields=["status", "published_at", "published_by", "updated_at"])
        _assert_exact_instance(
            schedule,
            {
                "school_id": school.id,
                "family_id": _derived_id(config, "fee-family"),
                "status": FeeScheduleStatus.PUBLISHED,
                "version": 1,
                "name": f"Release verification {config.release_sha[:12]}",
                "description": "Isolated production release verification schedule",
                "scope": FeeScheduleScope.SCHOOL,
                "created_by_id": school_admin.id,
            },
            label="fee schedule",
        )
        item = FeeScheduleItem.objects.get(id=fee_item_id, schedule=schedule)
        _assert_exact_instance(
            item,
            {
                "school_id": school.id,
                "amount_kobo": CONTROLLED_AMOUNT_KOBO,
                "code": "release-verification",
                "name": "Release verification fee",
                "description": "Controlled low-value production release payment",
                "mandatory": True,
                "sort_order": 0,
            },
            label="fee schedule item",
        )
        batch, _ = InvoiceBatch.objects.get_or_create(
            id=_derived_id(config, "invoice-batch"),
            defaults={
                "school": school,
                "fee_schedule": schedule,
                "name": f"Release verification {config.release_sha[:12]}",
                "due_date": due_date,
                "notes": "Isolated controlled production release verification",
                "status": InvoiceBatchStatus.COMPLETED,
                "fee_schedule_version": 1,
                "fee_snapshot": fee_snapshot,
                "fee_snapshot_checksum": fee_digest,
                "subtotal_kobo": CONTROLLED_AMOUNT_KOBO,
                "recipient_snapshot_checksum": checksum(
                    canonical_json([parent_snapshot, unrelated_snapshot])
                ),
                "total_recipients": 2,
                "processed_recipients": 2,
                "issued_recipients": 2,
                "failed_recipients": 0,
                "previewed_at": now,
                "queued_at": now,
                "completed_at": now,
                "created_by": school_admin,
            },
        )
        _assert_exact_instance(
            batch,
            {
                "school_id": school.id,
                "fee_schedule_id": schedule.id,
                "name": f"Release verification {config.release_sha[:12]}",
                "notes": "Isolated controlled production release verification",
                "status": InvoiceBatchStatus.COMPLETED,
                "fee_schedule_version": 1,
                "fee_snapshot": fee_snapshot,
                "fee_snapshot_checksum": fee_digest,
                "subtotal_kobo": CONTROLLED_AMOUNT_KOBO,
                "recipient_snapshot_checksum": checksum(
                    canonical_json([parent_snapshot, unrelated_snapshot])
                ),
                "total_recipients": 2,
                "processed_recipients": 2,
                "issued_recipients": 2,
                "failed_recipients": 0,
                "created_by_id": school_admin.id,
            },
            label="invoice batch",
        )
        parent_recipient, _ = InvoiceBatchRecipient.objects.get_or_create(
            id=_derived_id(config, "parent-recipient"),
            defaults={
                "school": school,
                "batch": batch,
                "student_id": parent_student.id,
                "recipient_snapshot": parent_snapshot,
                "recipient_snapshot_checksum": checksum(canonical_json(parent_snapshot)),
                "status": BatchRecipientStatus.ISSUED,
                "attempt_count": 1,
            },
        )
        unrelated_recipient, _ = InvoiceBatchRecipient.objects.get_or_create(
            id=_derived_id(config, "unrelated-recipient"),
            defaults={
                "school": school,
                "batch": batch,
                "student_id": unrelated_student.id,
                "recipient_snapshot": unrelated_snapshot,
                "recipient_snapshot_checksum": checksum(canonical_json(unrelated_snapshot)),
                "status": BatchRecipientStatus.ISSUED,
                "attempt_count": 1,
            },
        )
        for recipient, student, snapshot, label in (
            (parent_recipient, parent_student, parent_snapshot, "parent recipient"),
            (
                unrelated_recipient,
                unrelated_student,
                unrelated_snapshot,
                "unrelated recipient",
            ),
        ):
            _assert_exact_instance(
                recipient,
                {
                    "school_id": school.id,
                    "batch_id": batch.id,
                    "student_id": student.id,
                    "recipient_snapshot": snapshot,
                    "recipient_snapshot_checksum": checksum(canonical_json(snapshot)),
                    "status": BatchRecipientStatus.ISSUED,
                    "attempt_count": 1,
                },
                label=label,
            )
        parent_invoice, _ = Invoice.objects.get_or_create(
            id=config.parent_invoice_id,
            defaults={
                "school": school,
                "batch": batch,
                "batch_recipient": parent_recipient,
                "invoice_number": f"REL-{config.release_sha[:12]}-PARENT",
                "student_id": parent_student.id,
                "recipient_snapshot": parent_snapshot,
                "recipient_snapshot_checksum": parent_recipient.recipient_snapshot_checksum,
                "fee_schedule_id_snapshot": schedule.id,
                "fee_schedule_version": 1,
                "fee_snapshot": fee_snapshot,
                "fee_snapshot_checksum": fee_digest,
                "original_amount_kobo": CONTROLLED_AMOUNT_KOBO,
                "paid_amount_kobo": 0,
                "balance_kobo": CONTROLLED_AMOUNT_KOBO,
                "due_date": due_date,
                "notes_snapshot": "Controlled production release verification",
                "state": InvoiceState.ISSUED,
                "issued_at": now,
            },
        )
        unrelated_invoice, _ = Invoice.objects.get_or_create(
            id=config.unrelated_invoice_id,
            defaults={
                "school": school,
                "batch": batch,
                "batch_recipient": unrelated_recipient,
                "invoice_number": f"REL-{config.release_sha[:12]}-OTHER",
                "student_id": unrelated_student.id,
                "recipient_snapshot": unrelated_snapshot,
                "recipient_snapshot_checksum": unrelated_recipient.recipient_snapshot_checksum,
                "fee_schedule_id_snapshot": schedule.id,
                "fee_schedule_version": 1,
                "fee_snapshot": fee_snapshot,
                "fee_snapshot_checksum": fee_digest,
                "original_amount_kobo": CONTROLLED_AMOUNT_KOBO,
                "paid_amount_kobo": 0,
                "balance_kobo": CONTROLLED_AMOUNT_KOBO,
                "due_date": due_date,
                "notes_snapshot": "Cross-scope production release verification",
                "state": InvoiceState.ISSUED,
                "issued_at": now,
            },
        )
        for invoice, recipient, student, recipient_snapshot, label in (
            (
                parent_invoice,
                parent_recipient,
                parent_student,
                parent_snapshot,
                "parent invoice",
            ),
            (
                unrelated_invoice,
                unrelated_recipient,
                unrelated_student,
                unrelated_snapshot,
                "unrelated invoice",
            ),
        ):
            is_parent_invoice = invoice.id == config.parent_invoice_id
            _assert_exact_instance(
                invoice,
                {
                    "school_id": school.id,
                    "batch_id": batch.id,
                    "batch_recipient_id": recipient.id,
                    "invoice_number": (
                        f"REL-{config.release_sha[:12]}-PARENT"
                        if is_parent_invoice
                        else f"REL-{config.release_sha[:12]}-OTHER"
                    ),
                    "student_id": student.id,
                    "recipient_snapshot": recipient_snapshot,
                    "recipient_snapshot_checksum": recipient.recipient_snapshot_checksum,
                    "fee_schedule_id_snapshot": schedule.id,
                    "fee_schedule_version": 1,
                    "fee_snapshot": fee_snapshot,
                    "fee_snapshot_checksum": fee_digest,
                    "currency": "NGN",
                    "original_amount_kobo": CONTROLLED_AMOUNT_KOBO,
                    "adjustment_total_kobo": 0,
                    "paid_amount_kobo": 0,
                    "balance_kobo": CONTROLLED_AMOUNT_KOBO,
                    "due_date": batch.due_date,
                    "notes_snapshot": (
                        "Controlled production release verification"
                        if is_parent_invoice
                        else "Cross-scope production release verification"
                    ),
                    "state": InvoiceState.ISSUED,
                },
                label=label,
            )
        template, _ = MessageTemplate.objects.get_or_create(
            id=config.message_template_id,
            defaults={
                "school": school,
                "family_id": _derived_id(config, "message-template-family"),
                "version": 1,
                "code": f"release-verification-{config.release_sha[:12]}",
                "name": "Production release delivery verification",
                "channel": MessageChannel.EMAIL,
                "purpose": TemplatePurpose.GENERAL,
                "subject": "FlexSchools production release verification",
                "body_text": (
                    "Hello {{recipient_name}}, this is an authorised FlexSchools "
                    "production release verification for {{student_name}}."
                ),
                "body_html": "",
                "provider_template_name": "",
                "provider_language_code": "en",
                "variable_names": ["recipient_name", "student_name"],
                "status": TemplateStatus.APPROVED,
                "created_by": school_admin,
                "approved_by": school_admin,
                "approved_at": now,
            },
        )
        _assert_exact_instance(
            template,
            {
                "school_id": school.id,
                "family_id": _derived_id(config, "message-template-family"),
                "version": 1,
                "code": f"release-verification-{config.release_sha[:12]}",
                "name": "Production release delivery verification",
                "status": TemplateStatus.APPROVED,
                "channel": MessageChannel.EMAIL,
                "purpose": TemplatePurpose.GENERAL,
                "subject": "FlexSchools production release verification",
                "body_text": (
                    "Hello {{recipient_name}}, this is an authorised FlexSchools "
                    "production release verification for {{student_name}}."
                ),
                "body_html": "",
                "provider_template_name": "",
                "provider_language_code": "en",
                "variable_names": ["recipient_name", "student_name"],
                "created_by_id": school_admin.id,
                "approved_by_id": school_admin.id,
            },
            label="message template",
        )
    return parent_invoice, unrelated_invoice, template


def _create_document_and_link(
    *,
    config: SmokeConfiguration,
    school: School,
    school_admin: User,
    parent_invoice: Invoice,
) -> str:
    with transaction.atomic():
        set_platform_context()
        document = generate_invoice_document(
            school_id=school.id,
            invoice_id=parent_invoice.id,
            actor=school_admin,
            document_id=config.billing_document_id,
        )
    if document.id != config.billing_document_id:
        raise CommandError("The configured billing document UUID collides with an existing PDF.")
    _assert_exact_instance(
        document,
        {
            "school_id": school.id,
            "invoice_id": parent_invoice.id,
            "document_type": BillingDocumentType.INVOICE,
            "generated_by_id": school_admin.id,
        },
        label="immutable invoice PDF",
    )
    if (
        document.source_snapshot.get("invoice_id") != str(parent_invoice.id)
        or document.source_snapshot.get("balance_kobo") != CONTROLLED_AMOUNT_KOBO
        or document.source_snapshot.get("original_amount_kobo") != CONTROLLED_AMOUNT_KOBO
        or re.fullmatch(r"[0-9a-f]{64}", document.checksum_sha256) is None
        or document.byte_size < 500
    ):
        raise CommandError(
            "The immutable invoice PDF does not match the controlled release invoice."
        )
    with transaction.atomic():
        set_platform_context()
        existing_link = PublicPaymentLink.objects.filter(id=config.payment_link_id).first()
    expected_token = payment_link_token(config.payment_link_id)
    if existing_link is None:
        with transaction.atomic():
            set_platform_context()
            PublicPaymentLink.objects.create(
                id=config.payment_link_id,
                school=school,
                invoice=parent_invoice,
                token_digest=payment_link_token_digest(expected_token),
                expires_at=timezone.now() + timedelta(days=30),
                created_by=school_admin,
            )
    else:
        _assert_exact_instance(
            existing_link,
            {
                "school_id": school.id,
                "invoice_id": parent_invoice.id,
                "token_digest": payment_link_token_digest(expected_token),
                "revoked_at": None,
                "created_by_id": school_admin.id,
            },
            label="public payment link",
        )
        now = timezone.now()
        if not now < existing_link.expires_at <= now + timedelta(days=31):
            raise CommandError(
                "The release smoke public payment link expiry is outside its safe window."
            )
    return expected_token


def _write_token(path: Path, token: str) -> None:
    if not path.is_absolute():
        raise CommandError("Payment token output path must be absolute.")
    if not path.parent.is_dir() or path.parent.is_symlink():
        raise CommandError("Payment token output parent must be a regular directory.")
    parent_stat = path.parent.stat()
    if not _is_root_owned(path.parent) or stat.S_IMODE(parent_stat.st_mode) & 0o077:
        raise CommandError(
            "Payment token output parent must be root-owned and inaccessible "
            "to group and other users."
        )
    if path.exists() or path.is_symlink():
        raise CommandError("Payment token output already exists; refusing to overwrite it.")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write(token)
        output.write("\n")


class Command(BaseCommand):
    help = (
        "Provision an isolated, provider-backed production release verification tenant. "
        "This command is intentionally unavailable outside the production PostgreSQL runtime."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--config", required=True)
        parser.add_argument("--payment-token-output", required=True)

    def handle(self, *args: Any, **options: Any) -> None:
        del args
        if os.geteuid() != 0:
            raise CommandError("Release smoke provisioning must run as root.")
        if settings.ENVIRONMENT != "production":
            raise CommandError("Release smoke provisioning is restricted to production.")
        if settings.AUTH_TEST_BYPASS_ENABLED:
            raise CommandError("Release smoke provisioning forbids the authentication bypass.")
        if settings.PROVIDER_MODE != "live":
            raise CommandError("Release smoke provisioning requires live provider adapters.")
        if connection.vendor != "postgresql":
            raise CommandError("Release smoke provisioning requires PostgreSQL.")
        config_path = Path(str(options["config"]))
        if not config_path.is_absolute():
            raise CommandError("Release smoke configuration path must be absolute.")
        config = load_configuration(config_path)
        if not _is_root_owned(config_path):
            raise CommandError("Release smoke configuration must be owned by root.")
        _reject_bootstrap_admin_overlap(config)
        if config.release_sha != settings.RELEASE_SHA:
            raise CommandError("Release smoke configuration does not match the running image SHA.")
        output_path = Path(str(options["payment_token_output"]))
        if output_path.exists() or output_path.is_symlink():
            raise CommandError("Payment token output already exists; refusing to overwrite it.")

        (
            school,
            school_admin,
            support_admin,
            _parent,
            parent_student,
            unrelated_student,
            guardian,
        ) = _create_base_records(config)
        school = _activate_provider_backed_school(
            config,
            school,
            support_admin,
        )
        parent_invoice, unrelated_invoice, template = _create_billing_records(
            config=config,
            school=school,
            school_admin=school_admin,
            parent_student=parent_student,
            unrelated_student=unrelated_student,
            guardian=guardian,
        )
        token = _create_document_and_link(
            config=config,
            school=school,
            school_admin=school_admin,
            parent_invoice=parent_invoice,
        )
        with transaction.atomic():
            set_platform_context()
            existing_audit_events = list(
                AuditEvent.objects.filter(
                    action="release_smoke.provisioned",
                    request_id=f"release-smoke-{config.release_sha}",
                ).order_by("id")[:2]
            )
            if len(existing_audit_events) > 1:
                raise CommandError("Duplicate release smoke provisioning audit events exist.")
            expected_audit_metadata = {
                "parent_invoice_id": str(parent_invoice.id),
                "unrelated_invoice_id": str(unrelated_invoice.id),
                "billing_document_id": str(config.billing_document_id),
                "message_template_id": str(template.id),
                "payment_link_id": str(config.payment_link_id),
                "provider": "paystack",
            }
            if existing_audit_events:
                _assert_exact_instance(
                    existing_audit_events[0],
                    {
                        "school_id": school.id,
                        "actor_user_id": support_admin.id,
                        "target_type": "release",
                        "target_id": config.release_sha,
                        "event_metadata": expected_audit_metadata,
                    },
                    label="release smoke provisioning audit event",
                )
            else:
                record_audit_event(
                    actor=support_admin,
                    school=school,
                    action="release_smoke.provisioned",
                    target_type="release",
                    target_id=config.release_sha,
                    metadata=expected_audit_metadata,
                    request_id=f"release-smoke-{config.release_sha}",
                    ip_address=None,
                )
        _write_token(output_path, token)
        self.stdout.write(
            self.style.SUCCESS(
                "Provisioned the isolated production release verification tenant "
                f"for {config.release_sha}."
            )
        )
