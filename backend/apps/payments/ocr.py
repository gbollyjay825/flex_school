from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

NUMBER_TEXT = r"(?:\d{1,12}|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?"
LABELED_AMOUNT_PATTERN = re.compile(
    rf"(?:\b(?:amount|total(?:\s+paid)?|paid)\b\s*[:=-]?\s*(?:NGN|N|₦)?"
    rf"|(?:\bNGN\b|₦)\s*)(?P<amount>{NUMBER_TEXT})(?![\d,])",
    re.IGNORECASE,
)
GENERIC_AMOUNT_PATTERN = re.compile(
    rf"(?<![\d.,])(?P<amount>{NUMBER_TEXT})(?![\d,])",
)
REFERENCE_PATTERN = re.compile(
    r"(?:reference|ref|transaction\s*id)\s*[:#-]?\s*([A-Za-z0-9._=-]{4,100})",
    re.IGNORECASE,
)
DATE_PATTERN = re.compile(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{4})\b")
MAX_AMOUNT_KOBO = 10_000_000_000_000


@dataclass(frozen=True)
class ExtractedReceipt:
    amount_kobo: int | None
    transaction_reference: str
    transaction_date: date | None
    confidence: float | None
    extracted_fields: dict[str, Any]
    raw_text_digest: str
    response_digest: str


def _document_text(annotation: Mapping[str, Any]) -> str:
    full = annotation.get("fullTextAnnotation")
    if isinstance(full, dict) and isinstance(full.get("text"), str):
        return str(full["text"])[:100_000]
    values = annotation.get("textAnnotations")
    if isinstance(values, list) and values:
        first = values[0]
        if isinstance(first, dict) and isinstance(first.get("description"), str):
            return str(first["description"])[:100_000]
    return ""


def _amount_candidates(pattern: re.Pattern[str], text: str) -> list[int]:
    candidates: list[int] = []
    for match in pattern.finditer(text):
        value_text = match.group("amount").replace(",", "")
        try:
            value = Decimal(value_text)
        except InvalidOperation:
            continue
        kobo = int(value * 100)
        if 0 < kobo <= MAX_AMOUNT_KOBO:
            candidates.append(kobo)
    return candidates


def _amount(text: str) -> int | None:
    labelled = _amount_candidates(LABELED_AMOUNT_PATTERN, text)
    if labelled:
        return max(labelled)
    generic = _amount_candidates(GENERIC_AMOUNT_PATTERN, text)
    if generic:
        return max(generic)
    return None


def _date(text: str) -> date | None:
    match = DATE_PATTERN.search(text)
    if match is None:
        return None
    for pattern in ("%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%m-%d-%Y"):
        try:
            return datetime.strptime(match.group(1), pattern).date()
        except ValueError:
            continue
    return None


def extract_receipt_fields(annotation: Mapping[str, Any]) -> ExtractedReceipt:
    encoded = json.dumps(
        dict(annotation),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    ).encode("utf-8")
    text = _document_text(annotation)
    reference_match = REFERENCE_PATTERN.search(text)
    reference = reference_match.group(1) if reference_match else ""
    amount = _amount(text)
    transaction_date = _date(text)
    populated = sum((amount is not None, bool(reference), transaction_date is not None))
    confidence = populated / 3 if text else None
    fields: dict[str, Any] = {
        "amount_kobo": amount,
        "transaction_reference": reference,
        "transaction_date": transaction_date.isoformat() if transaction_date else None,
    }
    return ExtractedReceipt(
        amount_kobo=amount,
        transaction_reference=reference,
        transaction_date=transaction_date,
        confidence=confidence,
        extracted_fields=fields,
        raw_text_digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        response_digest=hashlib.sha256(encoded).hexdigest(),
    )
