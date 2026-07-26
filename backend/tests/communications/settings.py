from __future__ import annotations

from typing import cast

from flexschools.settings import test as base_settings
from flexschools.settings.test import *  # noqa: F403

INSTALLED_APPS = [*base_settings.INSTALLED_APPS]
if not any(app.startswith("apps.communications") for app in INSTALLED_APPS):
    INSTALLED_APPS.append("apps.communications")
ROOT_URLCONF = "tests.communications.urls"
REST_FRAMEWORK = {
    **REST_FRAMEWORK,  # noqa: F405
    "DEFAULT_THROTTLE_RATES": {
        **cast(dict[str, str], REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]),  # noqa: F405
        "webhooks": "6000/min",
    },
}
