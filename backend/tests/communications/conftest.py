from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.academics.models import Guardian
from apps.billing.models import (
    FeeSchedule,
    FeeScheduleScope,
    FeeScheduleStatus,
    Invoice,
    InvoiceBatch,
    InvoiceBatchRecipient,
    InvoiceState,
)
from apps.communications.models import (
    MessageChannel,
    MessageTemplate,
    TemplatePurpose,
    TemplateStatus,
)
from apps.communications.templates import extract_variable_names
from apps.identity.models import School, User
from apps.rbac.models import RoleCode
from tests.conftest import (
    assign_role,
    authenticate,
    create_membership,
    create_school,
    create_user,
)


@pytest.fixture
def communication_school() -> School:
    return create_school(slug=f"communications-{uuid.uuid4().hex[:8]}")


@pytest.fixture
def communication_admin(communication_school: School) -> User:
    user = create_user(
        email=f"communications-{uuid.uuid4().hex[:8]}@example.invalid",
        subject=f"auth0|communications-{uuid.uuid4().hex}",
        full_name="Communications Admin",
    )
    create_membership(user=user, school=communication_school)
    assign_role(
        user=user,
        role_code=RoleCode.SCHOOL_ADMIN,
        school=communication_school,
    )
    return user


@pytest.fixture
def authenticated_client(
    api_client: APIClient,
    communication_admin: User,
) -> APIClient:
    authenticate(api_client, communication_admin)
    return api_client


@pytest.fixture
def guardian_factory(
    communication_school: School,
) -> Callable[..., Guardian]:
    def factory(
        *,
        name: str = "Ada Parent",
        email: str = "ada.parent@example.invalid",
        phone: str = "+2348012345678",
    ) -> Guardian:
        return Guardian.objects.create(
            school=communication_school,
            full_name=name,
            email=email,
            normalized_email=email.lower(),
            phone=phone,
            normalized_phone=phone,
        )

    return factory


@pytest.fixture
def template_factory(
    communication_school: School,
    communication_admin: User,
) -> Callable[..., MessageTemplate]:
    def factory(
        *,
        channel: str = MessageChannel.EMAIL,
        purpose: str = TemplatePurpose.GENERAL,
        code: str | None = None,
        subject: str = "Hello {{recipient_name}}",
        body_text: str = "A message from {{school_name}}.",
        body_html: str = "<p>A message from {{school_name}}.</p>",
        provider_template_name: str = "",
    ) -> MessageTemplate:
        if channel == MessageChannel.WHATSAPP:
            subject = ""
            body_html = ""
            provider_template_name = provider_template_name or "flexschools_notice"
        variable_names = extract_variable_names(subject, body_text, body_html)
        now = timezone.now()
        return MessageTemplate.objects.create(
            school=communication_school,
            code=code or f"notice-{uuid.uuid4().hex[:8]}",
            name="Approved notice",
            channel=channel,
            purpose=purpose,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            provider_template_name=provider_template_name,
            provider_language_code="en",
            variable_names=variable_names,
            status=TemplateStatus.APPROVED,
            created_by=communication_admin,
            approved_by=communication_admin,
            approved_at=now,
        )

    return factory


@pytest.fixture
def invoice_factory(
    communication_school: School,
    communication_admin: User,
) -> Callable[..., Invoice]:
    def factory(
        *,
        guardian_email: str = "invoice.parent@example.invalid",
        guardian_phone: str = "+2348099999999",
    ) -> Invoice:
        schedule = FeeSchedule.objects.create(
            school=communication_school,
            name="Tuition",
            scope=FeeScheduleScope.SCHOOL,
            status=FeeScheduleStatus.PUBLISHED,
            published_at=timezone.now(),
            published_by=communication_admin,
            created_by=communication_admin,
        )
        snapshot = [
            {
                "code": "tuition",
                "name": "Tuition",
                "amount_kobo": 100_000,
                "mandatory": True,
            }
        ]
        batch = InvoiceBatch.objects.create(
            school=communication_school,
            fee_schedule=schedule,
            name="First Term",
            due_date=date(2026, 9, 30),
            fee_schedule_version=1,
            fee_snapshot=snapshot,
            fee_snapshot_checksum="a" * 64,
            subtotal_kobo=100_000,
            recipient_snapshot_checksum="b" * 64,
            total_recipients=1,
            created_by=communication_admin,
        )
        student_id = uuid.uuid4()
        recipient_snapshot = {
            "student_id": str(student_id),
            "student_number": "ST-001",
            "student_name": "Tomi Student",
            "guardian_id": str(uuid.uuid4()),
            "guardian_name": "Invoice Parent",
            "guardian_email": guardian_email,
            "guardian_phone": guardian_phone,
        }
        recipient = InvoiceBatchRecipient.objects.create(
            school=communication_school,
            batch=batch,
            student_id=student_id,
            recipient_snapshot=recipient_snapshot,
            recipient_snapshot_checksum="c" * 64,
        )
        return Invoice.objects.create(
            school=communication_school,
            batch=batch,
            batch_recipient=recipient,
            invoice_number=f"INV-{uuid.uuid4().hex[:8]}",
            student_id=student_id,
            recipient_snapshot=recipient_snapshot,
            recipient_snapshot_checksum="c" * 64,
            fee_schedule_id_snapshot=schedule.id,
            fee_schedule_version=1,
            fee_snapshot=snapshot,
            fee_snapshot_checksum="a" * 64,
            original_amount_kobo=100_000,
            balance_kobo=100_000,
            due_date=batch.due_date,
            state=InvoiceState.ISSUED,
            issued_at=timezone.now(),
        )

    return factory
