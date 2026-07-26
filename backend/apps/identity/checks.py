from __future__ import annotations

from django.conf import settings
from django.core.checks import Error, Tags, register

from apps.identity.invitation_delivery import invitation_portal_config
from apps.jobs.errors import JobError


@register(Tags.security, deploy=True)
def identity_invitation_portal_check(
    app_configs: object,
    **kwargs: object,
) -> list[Error]:
    del app_configs, kwargs
    if getattr(settings, "ENVIRONMENT", "local") != "production":
        return []
    try:
        invitation_portal_config()
    except JobError as exc:
        return [
            Error(
                exc.safe_message,
                hint=(
                    "Set FLEXSCHOOLS_PORTAL_BASE_URL to the production FlexSchools portal origin."
                ),
                id="identity.E001",
            )
        ]
    return []
