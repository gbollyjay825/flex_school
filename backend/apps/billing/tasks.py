from __future__ import annotations

from zoneinfo import ZoneInfo

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from apps.billing.services import mark_overdue_invoices
from apps.core.tenant import set_platform_context
from apps.identity.models import School

SCHOOL_PAGE_SIZE = 500


@shared_task(name="billing.project_overdue_invoices", ignore_result=True)  # type: ignore[misc]
def project_overdue_invoices() -> dict[str, int]:
    schools_processed = 0
    invoices_marked = 0
    after_id = None
    while True:
        with transaction.atomic():
            set_platform_context()
            schools = School.objects.order_by("id")
            if after_id is not None:
                schools = schools.filter(id__gt=after_id)
            page = list(schools.values_list("id", "timezone")[:SCHOOL_PAGE_SIZE])
        if not page:
            break
        for school_id, school_timezone in page:
            as_of = timezone.localdate(timezone=ZoneInfo(school_timezone))
            invoices_marked += mark_overdue_invoices(
                school_id=school_id,
                as_of=as_of,
            )
            schools_processed += 1
        after_id = page[-1][0]
    return {
        "schools_processed": schools_processed,
        "invoices_marked": invoices_marked,
    }
