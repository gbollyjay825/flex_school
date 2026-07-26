from __future__ import annotations

import html
import re
from collections.abc import Mapping
from typing import Any

from apps.communications.models import MessageChannel, MessageTemplate
from apps.core.errors import UnprocessableEntityError

TOKEN_PATTERN = re.compile(r"{{\s*([a-z][a-z0-9_]*)\s*}}")
META_TEMPLATE_PATTERN = re.compile(r"^[a-z0-9_]{1,512}$")
LANGUAGE_CODE_PATTERN = re.compile(r"^[a-z]{2,3}(?:_[A-Z]{2})?$")
ALLOWED_VARIABLES = frozenset(
    {
        "currency",
        "invoice_count",
        "invoice_number",
        "outstanding_amount_kobo",
        "recipient_name",
        "school_name",
        "student_name",
    }
)


def extract_variable_names(*values: str) -> list[str]:
    names: list[str] = []
    for value in values:
        for match in TOKEN_PATTERN.finditer(value):
            name = match.group(1)
            if name not in names:
                names.append(name)
        without_tokens = TOKEN_PATTERN.sub("", value)
        if "{{" in without_tokens or "}}" in without_tokens:
            raise UnprocessableEntityError(
                code="invalid_template_variable",
                message="Template variables must use the {{variable_name}} format.",
            )
    unsupported = [name for name in names if name not in ALLOWED_VARIABLES]
    if unsupported:
        raise UnprocessableEntityError(
            code="unsupported_template_variable",
            message="The template contains unsupported variables.",
            details={"variable_names": unsupported},
        )
    return names


def validate_template_content(
    *,
    channel: str,
    subject: str,
    body_text: str,
    body_html: str,
    provider_template_name: str,
    provider_language_code: str,
) -> list[str]:
    if channel not in MessageChannel.values:
        raise UnprocessableEntityError(
            code="unsupported_channel",
            message="Only email and WhatsApp messaging are supported.",
            details={"channel": channel},
        )
    if not body_text.strip():
        raise UnprocessableEntityError(details={"body_text": "This field is required."})
    if channel == MessageChannel.EMAIL:
        if not subject.strip():
            raise UnprocessableEntityError(
                details={"subject": "Email templates require a subject."}
            )
    else:
        if subject.strip() or body_html.strip():
            raise UnprocessableEntityError(
                details={"subject": "WhatsApp templates cannot have an email subject or HTML body."}
            )
        if not provider_template_name.strip() or not provider_language_code.strip():
            raise UnprocessableEntityError(
                details={
                    "provider_template_name": (
                        "Approved WhatsApp templates require the Meta template name."
                    )
                }
            )
        if not META_TEMPLATE_PATTERN.fullmatch(provider_template_name.strip()):
            raise UnprocessableEntityError(
                details={
                    "provider_template_name": (
                        "Must contain only lowercase letters, numbers, and underscores."
                    )
                }
            )
        if not LANGUAGE_CODE_PATTERN.fullmatch(provider_language_code.strip()):
            raise UnprocessableEntityError(
                details={"provider_language_code": "Must be a valid Meta language code."}
            )
    return extract_variable_names(subject, body_text, body_html)


def validate_recipient_context(
    template: MessageTemplate,
    context: Mapping[str, Any],
) -> None:
    missing = [
        name
        for name in template.variable_names
        if name not in context
        or context[name] is None
        or (isinstance(context[name], str) and not context[name].strip())
    ]
    if missing:
        raise UnprocessableEntityError(
            code="template_context_unavailable",
            message="The selected audience does not provide every template variable.",
            details={"variable_names": missing},
        )
    invalid = [
        name
        for name in template.variable_names
        if not isinstance(context.get(name), str | int | float)
    ]
    if invalid:
        raise UnprocessableEntityError(
            code="invalid_template_context",
            message="Template context values must be bounded scalar values.",
            details={"variable_names": invalid},
        )


def _render(value: str, context: Mapping[str, Any], *, escape_html: bool) -> str:
    def replace(match: re.Match[str]) -> str:
        rendered = str(context[match.group(1)])
        return html.escape(rendered, quote=True) if escape_html else rendered

    return TOKEN_PATTERN.sub(replace, value)


def render_email(
    template: MessageTemplate,
    context: Mapping[str, Any],
) -> tuple[str, str, str]:
    validate_recipient_context(template, context)
    return (
        _render(template.subject, context, escape_html=False),
        _render(template.body_text, context, escape_html=False),
        _render(template.body_html, context, escape_html=True),
    )


def render_whatsapp_components(
    template: MessageTemplate,
    context: Mapping[str, Any],
) -> list[Mapping[str, Any]]:
    validate_recipient_context(template, context)
    if not template.variable_names:
        return []
    return [
        {
            "type": "body",
            "parameters": [
                {"type": "text", "text": str(context[name])} for name in template.variable_names
            ],
        }
    ]


def render_preview(
    template: MessageTemplate,
    context: Mapping[str, Any],
) -> dict[str, str]:
    validate_recipient_context(template, context)
    return {
        "subject": _render(template.subject, context, escape_html=False),
        "body_text": _render(template.body_text, context, escape_html=False),
        "body_html": _render(template.body_html, context, escape_html=True),
        "provider_template_name": template.provider_template_name,
        "provider_language_code": template.provider_language_code,
    }
