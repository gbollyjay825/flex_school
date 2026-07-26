from __future__ import annotations

import contextvars
import re
import uuid
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

_REQUEST_ID = contextvars.ContextVar("request_id", default="")
_REQUEST_ID_PATTERN = re.compile(r"^[^\x00-\x1f\x7f]{1,100}$")


def get_request_id() -> str:
    return _REQUEST_ID.get()


def _valid_request_id(value: str | None) -> bool:
    return bool(value and _REQUEST_ID_PATTERN.fullmatch(value))


class RequestIDMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        supplied = request.headers.get("X-Request-ID")
        request_id: str = (
            supplied if supplied is not None and _valid_request_id(supplied) else str(uuid.uuid4())
        )
        request.request_id = request_id  # type: ignore[attr-defined]
        token = _REQUEST_ID.set(request_id)
        try:
            response = self.get_response(request)
            response["X-Request-ID"] = request_id
            return response
        finally:
            _REQUEST_ID.reset(token)
