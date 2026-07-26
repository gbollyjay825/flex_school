from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from decimal import Decimal
from html import escape
from typing import Any, cast


def _money(amount_kobo: int) -> str:
    return f"₦{Decimal(amount_kobo) / Decimal(100):,.2f}"


def _base_document(title: str, body: str) -> str:
    return f"""
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{escape(title)}</title>
  <style>
    @page {{ size: A4; margin: 20mm; }}
    body {{ font-family: sans-serif; color: #172033; font-size: 12px; }}
    h1 {{ font-size: 24px; margin: 0 0 8px; }}
    h2 {{ font-size: 16px; margin-top: 24px; }}
    table {{ border-collapse: collapse; width: 100%; margin-top: 16px; }}
    th, td {{ border-bottom: 1px solid #d9deea; padding: 8px 4px; text-align: left; }}
    th.amount, td.amount {{ text-align: right; }}
    .summary {{ margin: 20px 0; padding: 12px; background: #f4f6fb; }}
    .muted {{ color: #65708a; }}
  </style>
</head>
<body>{body}</body>
</html>
"""


def render_invoice_pdf(snapshot: Mapping[str, Any]) -> bytes:
    items = snapshot["fee_items"]
    rows = "".join(
        (
            "<tr>"
            f"<td>{escape(str(item['code']))}</td>"
            f"<td>{escape(str(item['name']))}</td>"
            f'<td class="amount">{escape(_money(int(item["amount_kobo"])))}</td>'
            "</tr>"
        )
        for item in items
    )
    recipient = snapshot["recipient"]
    body = f"""
<h1>Invoice {escape(str(snapshot["invoice_number"]))}</h1>
<p class="muted">Issued by {escape(str(snapshot["school_name"]))}</p>
<div class="summary">
  <strong>{escape(str(recipient["student_name"]))}</strong><br>
  Student number: {escape(str(recipient.get("student_number") or "—"))}<br>
  Due: {escape(str(snapshot["due_date"]))}
</div>
<h2>Fees</h2>
<table>
  <thead><tr><th>Code</th><th>Description</th><th class="amount">Amount</th></tr></thead>
  <tbody>{rows}</tbody>
</table>
<div class="summary">
  Original amount: {_money(int(snapshot["original_amount_kobo"]))}<br>
  Adjustments: {_money(int(snapshot["adjustment_total_kobo"]))}<br>
  Paid: {_money(int(snapshot["paid_amount_kobo"]))}<br>
  <strong>Balance: {_money(int(snapshot["balance_kobo"]))}</strong>
</div>
"""
    return _render_pdf(_base_document(f"Invoice {snapshot['invoice_number']}", body))


def render_statement_pdf(snapshot: Mapping[str, Any]) -> bytes:
    rows = "".join(
        (
            "<tr>"
            f"<td>{escape(str(invoice['invoice_number']))}</td>"
            f"<td>{escape(str(invoice['issued_at']))}</td>"
            f"<td>{escape(str(invoice['state']))}</td>"
            f'<td class="amount">{escape(_money(int(invoice["balance_kobo"])))}</td>'
            "</tr>"
        )
        for invoice in snapshot["invoices"]
    )
    body = f"""
<h1>Student statement</h1>
<p class="muted">{escape(str(snapshot["school_name"]))}</p>
<div class="summary">
  <strong>{escape(str(snapshot["student_name"]))}</strong><br>
  Generated: {escape(str(snapshot["generated_at"]))}
</div>
<table>
  <thead>
    <tr><th>Invoice</th><th>Issued</th><th>Status</th><th class="amount">Balance</th></tr>
  </thead>
  <tbody>{rows}</tbody>
</table>
<div class="summary">
  <strong>Total outstanding: {_money(int(snapshot["outstanding_kobo"]))}</strong>
</div>
"""
    return _render_pdf(_base_document("Student statement", body))


def render_receipt_pdf(snapshot: Mapping[str, Any]) -> bytes:
    body = f"""
<h1>Payment receipt</h1>
<p class="muted">{escape(str(snapshot["school_name"]))}</p>
<div class="summary">
  Receipt reference: {escape(str(snapshot["receipt_reference"]))}<br>
  Invoice: {escape(str(snapshot["invoice_number"]))}<br>
  Received: {escape(str(snapshot["received_at"]))}<br>
  <strong>Amount: {_money(int(snapshot["amount_kobo"]))}</strong>
</div>
"""
    return _render_pdf(_base_document("Payment receipt", body))


def _render_pdf(html: str) -> bytes:
    from weasyprint import HTML

    return cast(bytes, HTML(string=html).write_pdf())


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    ).encode("utf-8")


def checksum(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()
