from __future__ import annotations

from typing import Any


def _request_id_header() -> dict[str, Any]:
    return {
        "description": "Request correlation identifier returned by FlexSchools.",
        "schema": {
            "type": "string",
            "minLength": 1,
            "maxLength": 100,
        },
    }


def _error_response(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "headers": {"X-Request-ID": _request_id_header()},
        "content": {
            "application/json": {
                "schema": {"$ref": "#/components/schemas/ErrorEnvelope"},
            }
        },
    }


def enforce_contract_schema(
    result: dict[str, Any],
    generator: object,
    request: object,
    public: bool,
) -> dict[str, Any]:
    del generator, request, public
    components = result.setdefault("components", {})
    schemas = components.setdefault("schemas", {})
    schemas["ErrorEnvelope"] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["error"],
        "properties": {
            "error": {"$ref": "#/components/schemas/ErrorDetail"},
        },
    }
    schemas["ErrorDetail"] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["code", "message", "details", "request_id"],
        "properties": {
            "code": {"type": "string", "minLength": 1},
            "message": {"type": "string", "minLength": 1},
            "details": {},
            "request_id": {"type": "string", "minLength": 1, "maxLength": 100},
        },
    }

    for path_item in result.get("paths", {}).values():
        if not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            if not isinstance(operation, dict):
                continue
            responses = operation.setdefault("responses", {})
            for response in responses.values():
                if isinstance(response, dict) and "$ref" not in response:
                    response.setdefault("headers", {}).setdefault(
                        "X-Request-ID",
                        _request_id_header(),
                    )

            responses.setdefault("429", _error_response("Request rate limit exceeded."))
            responses.setdefault("500", _error_response("Unexpected server error."))
            if operation.get("security"):
                responses.setdefault(
                    "401",
                    _error_response("Authentication is required."),
                )
                responses.setdefault(
                    "403",
                    _error_response("The principal is not authorized."),
                )
            if method in {"post", "put", "patch"}:
                responses.setdefault(
                    "413",
                    _error_response("Request payload is too large."),
                )
                responses.setdefault(
                    "422",
                    _error_response("Request validation failed."),
                )
    return result
