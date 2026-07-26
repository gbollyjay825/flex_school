from __future__ import annotations

from django.conf import settings
from django.core.checks import Error, Tags, register

from apps.jobs.errors import JobError
from apps.payments.clamav import ClamAVAdapter
from apps.payments.config import validate_payments_configuration


@register(Tags.security, deploy=True)
def payments_deployment_checks(app_configs: object, **kwargs: object) -> list[Error]:
    del app_configs, kwargs
    if getattr(settings, "ENVIRONMENT", "local") != "production":
        return []
    errors: list[Error] = []
    try:
        validate_payments_configuration()
    except JobError as exc:
        errors.append(
            Error(
                exc.safe_message,
                hint="Configure HTTPS callback and the private ClamAV service.",
                id="payments.E001",
            )
        )
    try:
        ClamAVAdapter().validate_configuration()
    except JobError as exc:
        errors.append(
            Error(
                exc.safe_message,
                hint="Configure the live ClamAV INSTREAM service before deployment.",
                id="payments.E002",
            )
        )
    return errors
