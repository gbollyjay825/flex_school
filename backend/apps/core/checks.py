from __future__ import annotations

from django.conf import settings
from django.core.checks import Error, Tags, register
from django.core.exceptions import ImproperlyConfigured

from flexschools.settings.base import validate_production_database_url


@register(Tags.security, deploy=True)
def flexschools_production_checks(app_configs: object, **kwargs: object) -> list[Error]:
    del app_configs, kwargs
    errors: list[Error] = []
    if settings.ENVIRONMENT != "production":
        errors.append(
            Error(
                "FLEXSCHOOLS_ENVIRONMENT is not production.",
                id="flexschools.E001",
            )
        )
        return errors
    if settings.DEBUG:
        errors.append(Error("DEBUG must be disabled.", id="flexschools.E002"))
    if settings.DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
        errors.append(Error("Production must use PostgreSQL.", id="flexschools.E003"))
    try:
        validate_production_database_url(settings.DATABASE_URL)
    except ImproperlyConfigured as exc:
        errors.append(Error(str(exc), id="flexschools.E006"))
    if settings.PROVIDER_MODE != "live":
        errors.append(Error("Production providers must be live.", id="flexschools.E004"))
    if settings.AUTH_TEST_BYPASS_ENABLED:
        errors.append(Error("Auth test bypass must be disabled.", id="flexschools.E005"))
    return errors
