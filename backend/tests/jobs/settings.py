from flexschools.settings.test import *  # noqa: F403

if "apps.jobs" not in INSTALLED_APPS:  # noqa: F405
    INSTALLED_APPS = [*INSTALLED_APPS, "apps.jobs"]  # noqa: F405
