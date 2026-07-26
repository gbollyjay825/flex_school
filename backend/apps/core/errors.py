from __future__ import annotations

import logging
from typing import Any

from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


class AppError(exceptions.APIException):
    status_code: int = status.HTTP_400_BAD_REQUEST
    default_code = "invalid_request"
    default_detail = "The request could not be processed."

    def __init__(
        self,
        *,
        code: str | None = None,
        message: str | None = None,
        details: Any = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(detail=message or self.default_detail, code=code or self.default_code)
        if status_code is not None:
            self.status_code = status_code
        self.app_code = code or str(self.default_code)
        self.app_message = message or str(self.default_detail)
        self.app_details = details if details is not None else {}


class ConflictError(AppError):
    status_code: int = status.HTTP_409_CONFLICT
    default_code = "conflict"
    default_detail = "The requested change conflicts with the current state."


class UnprocessableEntityError(AppError):
    status_code: int = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_code = "validation_error"
    default_detail = "One or more fields are invalid."


class PermissionDeniedError(AppError):
    status_code: int = status.HTTP_403_FORBIDDEN
    default_code = "permission_denied"
    default_detail = "You do not have permission to perform this action."


class NotFoundError(AppError):
    status_code: int = status.HTTP_404_NOT_FOUND
    default_code = "not_found"
    default_detail = "The requested resource was not found."


class PayloadTooLargeError(AppError):
    status_code: int = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_code = "payload_too_large"
    default_detail = "The request payload is too large."


def _request_id(context: dict[str, Any]) -> str:
    request = context.get("request")
    return getattr(request, "request_id", "") if request else ""


def _normalise_validation_details(detail: Any) -> Any:
    if isinstance(detail, dict):
        return {str(key): _normalise_validation_details(value) for key, value in detail.items()}
    if isinstance(detail, list | tuple):
        return [_normalise_validation_details(value) for value in detail]
    if hasattr(detail, "code"):
        return {"message": str(detail), "code": str(detail.code)}
    return str(detail)


def exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    request_id = _request_id(context)
    status_code: int
    if isinstance(exc, AppError):
        code = exc.app_code
        message = exc.app_message
        details = exc.app_details
        status_code = exc.status_code
    elif isinstance(exc, exceptions.NotAuthenticated | exceptions.AuthenticationFailed):
        code = "authentication_required"
        message = "Valid authentication is required."
        details = {}
        status_code = status.HTTP_401_UNAUTHORIZED
    elif isinstance(exc, exceptions.PermissionDenied):
        code = "permission_denied"
        message = "You do not have permission to perform this action."
        details = {}
        status_code = status.HTTP_403_FORBIDDEN
    elif isinstance(exc, exceptions.NotFound | Http404):
        code = "not_found"
        message = "The requested resource was not found."
        details = {}
        status_code = status.HTTP_404_NOT_FOUND
    elif isinstance(exc, exceptions.ValidationError):
        code = "validation_error"
        message = "One or more fields are invalid."
        details = _normalise_validation_details(exc.detail)
        status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    elif isinstance(exc, exceptions.Throttled):
        code = "rate_limited"
        message = "Too many requests. Try again later."
        details = {"retry_after_seconds": getattr(exc, "wait", None)}
        status_code = status.HTTP_429_TOO_MANY_REQUESTS
    elif isinstance(exc, exceptions.MethodNotAllowed):
        code = "method_not_allowed"
        message = "This operation is not supported."
        details = {"method": exc.detail}
        status_code = status.HTTP_400_BAD_REQUEST
    else:
        handled = drf_exception_handler(exc, context)
        if handled is not None:
            code = "invalid_request"
            message = "The request could not be processed."
            details = _normalise_validation_details(handled.data)
            status_code = handled.status_code
        else:
            logger.exception("unhandled_api_exception", extra={"request_id": request_id})
            code = "internal_error"
            message = "An unexpected error occurred."
            details = {}
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    response = Response(
        {
            "error": {
                "code": code,
                "message": message,
                "details": details,
                "request_id": request_id,
            }
        },
        status=status_code,
    )
    if status_code == status.HTTP_401_UNAUTHORIZED:
        response["WWW-Authenticate"] = "Bearer"
    return response
