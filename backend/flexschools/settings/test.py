from __future__ import annotations

import os

os.environ.setdefault("FLEXSCHOOLS_ENVIRONMENT", "test")
os.environ.setdefault("FLEXSCHOOLS_SECRET_KEY", "test-secret-key-not-for-production-use")
os.environ.setdefault("FLEXSCHOOLS_DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("FLEXSCHOOLS_AUTH_TEST_BYPASS_ENABLED", "true")
os.environ.setdefault("FLEXSCHOOLS_METRICS_TOKEN", "test-metrics-token")

from flexschools.settings.base import *  # noqa: E402,F403

DEBUG = False
MIDDLEWARE = [
    middleware
    for middleware in MIDDLEWARE  # noqa: F405
    if middleware != "whitenoise.middleware.WhiteNoiseMiddleware"
]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = []
READINESS_CHECK_REDIS = False
READINESS_CHECK_STORAGE = False
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
