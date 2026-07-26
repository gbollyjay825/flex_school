from __future__ import annotations

import re

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

E164_PATTERN = re.compile(r"^\+[1-9]\d{7,14}$")


def normalize_spaces(value: str) -> str:
    return " ".join(value.strip().split())


def normalize_email(value: str) -> str:
    normalized = value.strip().lower()
    if not normalized:
        return ""
    try:
        validate_email(normalized)
    except ValidationError as exc:
        raise ValueError("Must be a valid email address.") from exc
    return normalized


def normalize_phone(value: str, *, default_country_code: str = "234") -> str:
    raw = value.strip()
    if not raw:
        return ""
    compact = re.sub(r"[\s().-]", "", raw)
    if compact.startswith("00"):
        compact = f"+{compact[2:]}"
    elif (
        not compact.startswith("+")
        and compact.startswith("0")
        and len(compact) == 11
        and compact.isdigit()
    ):
        compact = f"+{default_country_code}{compact[1:]}"
    elif (
        not compact.startswith("+")
        and compact.startswith(default_country_code)
        and compact.isdigit()
    ):
        compact = f"+{compact}"
    if not E164_PATTERN.fullmatch(compact):
        raise ValueError("Must be an E.164 phone number.")
    return compact
