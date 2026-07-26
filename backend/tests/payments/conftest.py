from __future__ import annotations

import pytest
from pytest_django.fixtures import SettingsWrapper


@pytest.fixture(autouse=True)
def payment_test_configuration(settings: SettingsWrapper) -> None:
    settings.PROVIDER_MODE = "live"
    settings.FLEXSCHOOLS_PAYSTACK_SECRET_KEY = "sk_test_abcdefghijklmnopqrstuvwxyz"
    settings.FLEXSCHOOLS_PAYSTACK_CALLBACK_URL = (
        "https://portal.flexschools.invalid/payments/callback"
    )
    settings.FLEXSCHOOLS_CLAMAV_HOST = "clamav"
    settings.FLEXSCHOOLS_CLAMAV_PORT = "3310"
    settings.FLEXSCHOOLS_CLAMAV_TIMEOUT_SECONDS = "5"
    settings.FLEXSCHOOLS_RECEIPT_MAX_BYTES = str(10 * 1024 * 1024)
