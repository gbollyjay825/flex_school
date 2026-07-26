from __future__ import annotations

from flexschools.settings import test as base_settings
from flexschools.settings.test import *  # noqa: F403

INSTALLED_APPS = [
    *base_settings.INSTALLED_APPS,
]
if "apps.billing" not in INSTALLED_APPS:
    INSTALLED_APPS.append("apps.billing")
ROOT_URLCONF = "tests.billing.urls"
