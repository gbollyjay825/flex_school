from __future__ import annotations

from django.conf import settings
from django.core.checks import Error, Tags, register

from apps.jobs.providers.readiness import provider_readiness


@register(Tags.security, deploy=True)
def jobs_provider_checks(app_configs: object, **kwargs: object) -> list[Error]:
    del app_configs, kwargs
    if getattr(settings, "ENVIRONMENT", "local") != "production":
        return []
    errors: list[Error] = []
    for index, readiness in enumerate(provider_readiness(), start=1):
        if readiness.ready:
            continue
        errors.append(
            Error(
                readiness.reason,
                hint=f"Configure the live {readiness.provider} provider before deployment.",
                id=f"jobs.E{index:03d}",
            )
        )
    return errors
