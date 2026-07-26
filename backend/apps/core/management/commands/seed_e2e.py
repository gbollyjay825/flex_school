from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, date, datetime
from uuid import UUID

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.academics.models import (
    AcademicYear,
    AcademicYearStatus,
    AnnualEnrolment,
    EnrolmentStatus,
    Gender,
    Guardian,
    RelationshipType,
    SchoolClass,
    Student,
    StudentGuardianRelationship,
    StudentStatus,
    Term,
    YearGroup,
)
from apps.billing.documents import canonical_json, checksum
from apps.billing.models import (
    BatchRecipientStatus,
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
from apps.billing.tokens import payment_link_token_digest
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
    SchoolContact,
    SchoolStatus,
    SettlementReadiness,
    User,
    UserStatus,
)
from apps.rbac.models import Role, RoleAssignment, RoleCode
from apps.rbac.services import bootstrap_catalog

OWNER_ID = UUID("00000000-0000-4000-8000-000000000001")
OWNER_MEMBERSHIP_ID = UUID("00000000-0000-4000-8000-000000000002")
SCHOOL_ID = UUID("00000000-0000-4000-8000-000000000003")
READ_ONLY_USER_ID = UUID("00000000-0000-4000-8000-000000000004")
READ_ONLY_MEMBERSHIP_ID = UUID("00000000-0000-4000-8000-000000000005")
OWNER_ROLE_ASSIGNMENT_ID = UUID("00000000-0000-4000-8000-000000000006")
READ_ONLY_ROLE_ASSIGNMENT_ID = UUID("00000000-0000-4000-8000-000000000007")
SCHOOL_CONTACT_ID = UUID("00000000-0000-4000-8000-000000000008")
ADMIN_SUPER_USER_ID = UUID("00000000-0000-4000-8000-000000000101")
ADMIN_SUPPORT_USER_ID = UUID("00000000-0000-4000-8000-000000000102")
ADMIN_SUPER_ROLE_ASSIGNMENT_ID = UUID("00000000-0000-4000-8000-000000000103")
ADMIN_SUPPORT_ROLE_ASSIGNMENT_ID = UUID("00000000-0000-4000-8000-000000000104")

ACADEMIC_YEAR_ID = UUID("10000000-0000-4000-8000-000000000001")
TERM_ID = UUID("10000000-0000-4000-8000-000000000002")
YEAR_GROUP_ID = UUID("10000000-0000-4000-8000-000000000003")
CLASS_ID = UUID("10000000-0000-4000-8000-000000000004")
STUDENT_ID = UUID("10000000-0000-4000-8000-000000000005")
GUARDIAN_ID = UUID("10000000-0000-4000-8000-000000000006")
RELATIONSHIP_ID = UUID("10000000-0000-4000-8000-000000000007")
ENROLMENT_ID = UUID("10000000-0000-4000-8000-000000000008")

FEE_SCHEDULE_ID = UUID("20000000-0000-4000-8000-000000000001")
FEE_FAMILY_ID = UUID("20000000-0000-4000-8000-000000000002")
FEE_ITEM_ID = UUID("20000000-0000-4000-8000-000000000003")
INVOICE_BATCH_ID = UUID("20000000-0000-4000-8000-000000000004")
BATCH_RECIPIENT_ID = UUID("20000000-0000-4000-8000-000000000005")
INVOICE_ID = UUID("20000000-0000-4000-8000-000000000006")
PAYMENT_LINK_ID = UUID("20000000-0000-4000-8000-000000000007")

MESSAGE_TEMPLATE_ID = UUID("30000000-0000-4000-8000-000000000001")
MESSAGE_TEMPLATE_FAMILY_ID = UUID("30000000-0000-4000-8000-000000000002")

OWNER_SUBJECT = "auth0|portal-e2e"
READ_ONLY_SUBJECT = "auth0|portal-e2e-read-only"
ADMIN_SUPER_SUBJECT = "auth0|admin-e2e-super"
ADMIN_SUPPORT_SUBJECT = "auth0|admin-e2e-support"
PUBLIC_PAYMENT_TOKEN = "e2e" + ("0" * 61)


def _role_assignment(
    *,
    assignment_id: UUID,
    user: User,
    role_code: str,
    school: School,
) -> RoleAssignment:
    existing = RoleAssignment.objects.filter(
        user=user,
        role__code=role_code,
        school=school,
        revoked_at__isnull=True,
    ).first()
    if existing:
        return existing
    return RoleAssignment.objects.create(
        id=assignment_id,
        user=user,
        role=Role.objects.get(code=role_code),
        school=school,
        assigned_by=user,
        assignment_reason="Deterministic E2E test identity",
    )


def _platform_role_assignment(
    *,
    assignment_id: UUID,
    user: User,
    role_code: str,
    assigned_by: User,
) -> RoleAssignment:
    existing = RoleAssignment.objects.filter(
        user=user,
        role__code=role_code,
        school__isnull=True,
        revoked_at__isnull=True,
    ).first()
    if existing:
        return existing
    return RoleAssignment.objects.create(
        id=assignment_id,
        user=user,
        role=Role.objects.get(code=role_code),
        school=None,
        assigned_by=assigned_by,
        assignment_reason="Deterministic admin E2E test identity",
    )


class Command(BaseCommand):
    help = "Seed deterministic, test-only data for the real Django/Next Playwright stack."

    def add_arguments(self, parser: object) -> None:
        parser.add_argument("--manifest", default="")  # type: ignore[attr-defined]

    @transaction.atomic
    def handle(self, *args: object, **options: object) -> None:
        if settings.ENVIRONMENT != "test":
            raise CommandError("seed_e2e is restricted to FLEXSCHOOLS_ENVIRONMENT=test.")
        if not settings.AUTH_TEST_BYPASS_ENABLED:
            raise CommandError("seed_e2e requires the test authentication bypass.")
        if connection.vendor == "postgresql":
            database_name = str(connection.settings_dict.get("NAME", "")).lower()
            allowed = os.getenv("FLEXSCHOOLS_E2E_ALLOW_POSTGRES") == "1"
            if not allowed or not any(marker in database_name for marker in ("e2e", "test")):
                raise CommandError(
                    "PostgreSQL seeding requires FLEXSCHOOLS_E2E_ALLOW_POSTGRES=1 "
                    "and an E2E/test-named database."
                )
        elif connection.vendor != "sqlite":
            raise CommandError("seed_e2e supports only ephemeral SQLite or PostgreSQL.")

        set_platform_context()
        now = timezone.now()
        school, _ = School.objects.update_or_create(
            id=SCHOOL_ID,
            defaults={
                "name": "Greenfield Model College",
                "slug": "greenfield-model-college",
                "legal_name": "Greenfield Model College Limited",
                "registration_number": "E2E-RC-001",
                "contact_email": "accounts@greenfield.invalid",
                "contact_phone": "+2348010000000",
                "address": "1 Learning Avenue",
                "city": "Lagos",
                "state": "Lagos",
                "country_code": "NG",
                "timezone": "Africa/Lagos",
                "plan_code": "standard",
                "status": SchoolStatus.ACTIVE,
                "onboarding_step": "complete",
                "onboarding_completed_at": now,
                "activated_at": now,
                "settlement_readiness": SettlementReadiness.READY,
                "payment_subaccount_reference": "ACCT_E2E_GREENFIELD",
            },
        )
        SchoolContact.objects.update_or_create(
            id=SCHOOL_CONTACT_ID,
            defaults={
                "school": school,
                "name": "Portal E2E Owner",
                "email": "portal.e2e@example.invalid",
                "phone": "+2348010000000",
                "job_title": "School owner",
                "is_primary": True,
            },
        )
        owner, _ = User.objects.update_or_create(
            id=OWNER_ID,
            defaults={
                "email": "portal.e2e@example.invalid",
                "auth0_subject": OWNER_SUBJECT,
                "full_name": "Portal E2E Owner",
                "status": UserStatus.ACTIVE,
            },
        )
        read_only, _ = User.objects.update_or_create(
            id=READ_ONLY_USER_ID,
            defaults={
                "email": "portal.readonly.e2e@example.invalid",
                "auth0_subject": READ_ONLY_SUBJECT,
                "full_name": "Portal E2E Read Only",
                "status": UserStatus.ACTIVE,
            },
        )
        admin_super, _ = User.objects.update_or_create(
            id=ADMIN_SUPER_USER_ID,
            defaults={
                "email": "admin.super.e2e@example.invalid",
                "auth0_subject": ADMIN_SUPER_SUBJECT,
                "full_name": "Admin E2E Super",
                "status": UserStatus.ACTIVE,
            },
        )
        admin_support, _ = User.objects.update_or_create(
            id=ADMIN_SUPPORT_USER_ID,
            defaults={
                "email": "admin.support.e2e@example.invalid",
                "auth0_subject": ADMIN_SUPPORT_SUBJECT,
                "full_name": "Admin E2E Support",
                "status": UserStatus.ACTIVE,
            },
        )
        Membership.objects.update_or_create(
            id=OWNER_MEMBERSHIP_ID,
            defaults={
                "school": school,
                "user": owner,
                "status": MembershipStatus.ACTIVE,
                "title": "Owner",
                "activated_at": now,
            },
        )
        Membership.objects.update_or_create(
            id=READ_ONLY_MEMBERSHIP_ID,
            defaults={
                "school": school,
                "user": read_only,
                "status": MembershipStatus.ACTIVE,
                "title": "Teacher",
                "activated_at": now,
            },
        )
        bootstrap_catalog()
        _role_assignment(
            assignment_id=OWNER_ROLE_ASSIGNMENT_ID,
            user=owner,
            role_code=RoleCode.SCHOOL_OWNER,
            school=school,
        )
        _role_assignment(
            assignment_id=READ_ONLY_ROLE_ASSIGNMENT_ID,
            user=read_only,
            role_code=RoleCode.TEACHER,
            school=school,
        )
        _platform_role_assignment(
            assignment_id=ADMIN_SUPER_ROLE_ASSIGNMENT_ID,
            user=admin_super,
            role_code=RoleCode.PLATFORM_SUPER_ADMIN,
            assigned_by=admin_super,
        )
        _platform_role_assignment(
            assignment_id=ADMIN_SUPPORT_ROLE_ASSIGNMENT_ID,
            user=admin_support,
            role_code=RoleCode.SUPPORT_ADMIN,
            assigned_by=admin_super,
        )

        academic_year, _ = AcademicYear.objects.update_or_create(
            id=ACADEMIC_YEAR_ID,
            defaults={
                "school": school,
                "name": "2026/27",
                "starts_on": date(2026, 9, 1),
                "ends_on": date(2027, 7, 31),
                "status": AcademicYearStatus.ACTIVE,
            },
        )
        Term.objects.update_or_create(
            id=TERM_ID,
            defaults={
                "school": school,
                "academic_year": academic_year,
                "name": "First Term",
                "code": "first-term",
                "sequence": 1,
                "starts_on": date(2026, 9, 1),
                "ends_on": date(2026, 12, 18),
            },
        )
        year_group, _ = YearGroup.objects.update_or_create(
            id=YEAR_GROUP_ID,
            defaults={
                "school": school,
                "name": "JSS 1",
                "code": "jss-1",
                "sequence": 7,
            },
        )
        school_class, _ = SchoolClass.objects.update_or_create(
            id=CLASS_ID,
            defaults={
                "school": school,
                "academic_year": academic_year,
                "year_group": year_group,
                "name": "JSS 1 Gold",
                "code": "jss-1-gold",
                "capacity": 35,
            },
        )
        student, _ = Student.objects.update_or_create(
            id=STUDENT_ID,
            defaults={
                "school": school,
                "student_number": "GMC-E2E-001",
                "first_name": "Adaeze",
                "middle_name": "",
                "last_name": "Nwosu",
                "date_of_birth": date(2014, 4, 18),
                "gender": Gender.FEMALE,
                "status": StudentStatus.ACTIVE,
            },
        )
        guardian, _ = Guardian.objects.update_or_create(
            id=GUARDIAN_ID,
            defaults={
                "school": school,
                "full_name": "Chiamaka Nwosu",
                "email": "chiamaka.nwosu@example.invalid",
                "normalized_email": "chiamaka.nwosu@example.invalid",
                "phone": "+2348012345678",
                "normalized_phone": "+2348012345678",
            },
        )
        StudentGuardianRelationship.objects.update_or_create(
            id=RELATIONSHIP_ID,
            defaults={
                "school": school,
                "student": student,
                "guardian": guardian,
                "relationship_type": RelationshipType.MOTHER,
                "is_primary_contact": True,
                "is_billing_contact": True,
                "is_pickup_authorized": True,
            },
        )
        AnnualEnrolment.objects.update_or_create(
            id=ENROLMENT_ID,
            defaults={
                "school": school,
                "student": student,
                "academic_year": academic_year,
                "school_class": school_class,
                "status": EnrolmentStatus.ENROLLED,
                "enrolled_on": date(2026, 9, 1),
            },
        )

        fee_item_snapshot = {
            "item_id": str(FEE_ITEM_ID),
            "code": "tuition",
            "name": "Tuition",
            "description": "First term tuition",
            "amount_kobo": 25_000_000,
            "mandatory": True,
            "sort_order": 1,
        }
        fee_snapshot = [fee_item_snapshot]
        fee_checksum = checksum(canonical_json(fee_snapshot))
        schedule = FeeSchedule.objects.filter(id=FEE_SCHEDULE_ID).first()
        if schedule is None:
            schedule = FeeSchedule.objects.create(
                id=FEE_SCHEDULE_ID,
                school=school,
                family_id=FEE_FAMILY_ID,
                version=1,
                name="2026/27 First Term Fees",
                description="Published E2E fee schedule",
                scope=FeeScheduleScope.SCHOOL,
                academic_year_id=ACADEMIC_YEAR_ID,
                term_id=TERM_ID,
                status=FeeScheduleStatus.DRAFT,
                effective_from=date(2026, 9, 1),
                effective_to=date(2026, 12, 18),
                created_by=owner,
            )
            FeeScheduleItem.objects.create(
                id=FEE_ITEM_ID,
                school=school,
                schedule=schedule,
                code="tuition",
                name="Tuition",
                description="First term tuition",
                amount_kobo=25_000_000,
                mandatory=True,
                sort_order=1,
            )
            schedule.status = FeeScheduleStatus.PUBLISHED
            schedule.published_at = now
            schedule.published_by = owner
            schedule.save()

        recipient_snapshot = {
            "student_id": str(student.id),
            "student_number": student.student_number,
            "student_name": student.full_name,
            "guardian_id": str(guardian.id),
            "guardian_name": guardian.full_name,
            "guardian_email": guardian.normalized_email,
            "guardian_phone": guardian.normalized_phone,
        }
        recipient_checksum = checksum(canonical_json(recipient_snapshot))
        batch, _ = InvoiceBatch.objects.get_or_create(
            id=INVOICE_BATCH_ID,
            defaults={
                "school": school,
                "fee_schedule": schedule,
                "name": "Seeded first term invoices",
                "due_date": date(2027, 1, 31),
                "notes": "Deterministic E2E invoice",
                "status": InvoiceBatchStatus.COMPLETED,
                "fee_schedule_version": 1,
                "fee_snapshot": fee_snapshot,
                "fee_snapshot_checksum": fee_checksum,
                "subtotal_kobo": 25_000_000,
                "recipient_snapshot_checksum": recipient_checksum,
                "total_recipients": 1,
                "processed_recipients": 1,
                "issued_recipients": 1,
                "failed_recipients": 0,
                "previewed_at": now,
                "queued_at": now,
                "completed_at": now,
                "created_by": owner,
            },
        )
        batch_recipient, _ = InvoiceBatchRecipient.objects.get_or_create(
            id=BATCH_RECIPIENT_ID,
            defaults={
                "school": school,
                "batch": batch,
                "student_id": student.id,
                "recipient_snapshot": recipient_snapshot,
                "recipient_snapshot_checksum": recipient_checksum,
                "status": BatchRecipientStatus.ISSUED,
                "attempt_count": 1,
            },
        )
        Invoice.objects.get_or_create(
            id=INVOICE_ID,
            defaults={
                "school": school,
                "batch": batch,
                "batch_recipient": batch_recipient,
                "invoice_number": "INV-GMC-E2E-0001",
                "student_id": student.id,
                "recipient_snapshot": recipient_snapshot,
                "recipient_snapshot_checksum": recipient_checksum,
                "fee_schedule_id_snapshot": schedule.id,
                "fee_schedule_version": 1,
                "fee_snapshot": fee_snapshot,
                "fee_snapshot_checksum": fee_checksum,
                "original_amount_kobo": 25_000_000,
                "paid_amount_kobo": 0,
                "balance_kobo": 25_000_000,
                "due_date": date(2027, 1, 31),
                "notes_snapshot": "Deterministic E2E invoice",
                "state": InvoiceState.ISSUED,
                "issued_at": now,
            },
        )
        invoice = Invoice.objects.get(id=INVOICE_ID)
        PublicPaymentLink.objects.get_or_create(
            id=PAYMENT_LINK_ID,
            defaults={
                "school": school,
                "invoice": invoice,
                "token_digest": payment_link_token_digest(PUBLIC_PAYMENT_TOKEN),
                "expires_at": datetime(
                    2027,
                    7,
                    25,
                    23,
                    59,
                    59,
                    tzinfo=UTC,
                ),
                "created_by": owner,
            },
        )
        MessageTemplate.objects.get_or_create(
            id=MESSAGE_TEMPLATE_ID,
            defaults={
                "school": school,
                "family_id": MESSAGE_TEMPLATE_FAMILY_ID,
                "version": 1,
                "code": "payment-reminder",
                "name": "Payment reminder",
                "channel": MessageChannel.EMAIL,
                "purpose": TemplatePurpose.GENERAL,
                "subject": "School fee reminder",
                "body_text": (
                    "Hello {{recipient_name}}, {{student_name}} has an outstanding school invoice."
                ),
                "body_html": "",
                "provider_template_name": "",
                "provider_language_code": "en",
                "variable_names": ["recipient_name", "student_name"],
                "status": TemplateStatus.APPROVED,
                "created_by": owner,
                "approved_by": owner,
                "approved_at": now,
            },
        )

        manifest = {
            "admin_super_subject": ADMIN_SUPER_SUBJECT,
            "admin_support_subject": ADMIN_SUPPORT_SUBJECT,
            "api_subject": OWNER_SUBJECT,
            "invoice_id": str(INVOICE_ID),
            "public_payment_token": PUBLIC_PAYMENT_TOKEN,
            "read_only_subject": READ_ONLY_SUBJECT,
            "school_id": str(SCHOOL_ID),
        }
        manifest_path = str(options["manifest"]).strip()
        if manifest_path:
            with open(manifest_path, "w", encoding="utf-8") as output:  # noqa: PTH123
                json.dump(manifest, output, sort_keys=True)
                output.write("\n")
        self.stdout.write(
            self.style.SUCCESS(
                "Seeded deterministic E2E tenant "
                f"{SCHOOL_ID}; manifest_sha256="
                f"{hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()}"
            )
        )
