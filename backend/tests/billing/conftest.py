from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from uuid import UUID, uuid4

import pytest
from rest_framework.test import APIClient

from apps.academics.models import (
    AcademicYear,
    AnnualEnrolment,
    Guardian,
    SchoolClass,
    Student,
    StudentGuardianRelationship,
    YearGroup,
)
from apps.billing.models import (
    FeeSchedule,
    FeeScheduleItem,
    FeeScheduleScope,
    InvoiceBatch,
)
from apps.billing.services import preview_invoice_batch, publish_fee_schedule
from apps.core.metrics import REQUEST_COUNT, REQUEST_LATENCY
from apps.identity.models import School, User
from apps.rbac.models import RoleCode
from tests.conftest import (
    assign_role,
    authenticate,
    create_membership,
    create_school,
    create_user,
)


@dataclass(frozen=True)
class BillingContext:
    user: User
    school: School
    year: AcademicYear
    school_class: SchoolClass
    student: Student
    guardian: Guardian


@pytest.fixture(autouse=True)
def reset_request_metrics_after_billing_test() -> Iterator[None]:
    yield
    REQUEST_COUNT.clear()
    REQUEST_LATENCY.clear()


@pytest.fixture
def billing_context(api_client: APIClient) -> BillingContext:
    user = create_user(
        email="bursar@example.invalid",
        subject="auth0|billing-bursar",
        full_name="Billing Bursar",
    )
    school = create_school(slug=f"billing-{uuid4()}")
    create_membership(user=user, school=school)
    assign_role(user=user, role_code=RoleCode.BURSAR, school=school)
    authenticate(api_client, user)
    year = AcademicYear.objects.create(
        school=school,
        name="2026/27",
        starts_on=date(2026, 9, 1),
        ends_on=date(2027, 7, 31),
        status="active",
    )
    group = YearGroup.objects.create(
        school=school,
        name="Primary 5",
        code="primary-5",
        sequence=5,
    )
    school_class = SchoolClass.objects.create(
        school=school,
        academic_year=year,
        year_group=group,
        name="Primary 5 A",
        code="primary-5-a",
    )
    student = Student.objects.create(
        school=school,
        student_number="STU-1001",
        first_name="Adaeze",
        last_name="Nwosu",
    )
    AnnualEnrolment.objects.create(
        school=school,
        student=student,
        academic_year=year,
        school_class=school_class,
        enrolled_on=date(2026, 9, 1),
    )
    guardian = Guardian.objects.create(
        school=school,
        full_name="Chidinma Nwosu",
        email="Parent@Example.invalid",
        normalized_email="parent@example.invalid",
        phone="+234 800 000 1001",
        normalized_phone="+2348000001001",
    )
    StudentGuardianRelationship.objects.create(
        school=school,
        student=student,
        guardian=guardian,
        is_primary_contact=True,
        is_billing_contact=True,
    )
    return BillingContext(
        user=user,
        school=school,
        year=year,
        school_class=school_class,
        student=student,
        guardian=guardian,
    )


@pytest.fixture
def idempotency_headers() -> Callable[[], dict[str, str]]:
    def create() -> dict[str, str]:
        return {"HTTP_IDEMPOTENCY_KEY": str(uuid4())}

    return create


def create_published_schedule(
    context: BillingContext,
    *,
    scope: str = FeeScheduleScope.SCHOOL,
    target_id: UUID | None = None,
) -> FeeSchedule:
    schedule = FeeSchedule.objects.create(
        school=context.school,
        name="Term one tuition",
        scope=scope,
        target_id=target_id,
        academic_year_id=context.year.id,
        created_by=context.user,
    )
    FeeScheduleItem.objects.create(
        school=context.school,
        schedule=schedule,
        code="tuition",
        name="Tuition",
        amount_kobo=25_000_00,
        sort_order=1,
    )
    FeeScheduleItem.objects.create(
        school=context.school,
        schedule=schedule,
        code="books",
        name="Books",
        amount_kobo=5_000_00,
        sort_order=2,
    )
    return publish_fee_schedule(
        school_id=context.school.id,
        schedule_id=schedule.id,
        actor=context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )


def create_previewed_batch(
    context: BillingContext,
    *,
    schedule: FeeSchedule | None = None,
    student_ids: list[UUID] | None = None,
) -> InvoiceBatch:
    resolved_schedule = schedule or create_published_schedule(context)
    batch = InvoiceBatch.objects.create(
        school=context.school,
        fee_schedule=resolved_schedule,
        fee_schedule_version=resolved_schedule.version,
        name="September invoices",
        due_date=date(2026, 10, 15),
        created_by=context.user,
    )
    return preview_invoice_batch(
        school_id=context.school.id,
        batch_id=batch.id,
        student_ids=student_ids or [context.student.id],
        actor=context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
