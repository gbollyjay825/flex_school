from __future__ import annotations

from flexschools.settings.test import *  # noqa: F403

ROOT_URLCONF = "tests.payments.urls"

FLEXSCHOOLS_PROVIDER_MODE = "live"
FLEXSCHOOLS_PAYSTACK_SECRET_KEY = "sk_test_abcdefghijklmnopqrstuvwxyz"
FLEXSCHOOLS_PAYSTACK_CALLBACK_URL = "https://portal.flexschools.invalid/payments/callback"
FLEXSCHOOLS_CLAMAV_HOST = "clamav"
FLEXSCHOOLS_CLAMAV_PORT = "3310"
FLEXSCHOOLS_CLAMAV_TIMEOUT_SECONDS = "5"
FLEXSCHOOLS_RECEIPT_MAX_BYTES = str(10 * 1024 * 1024)
