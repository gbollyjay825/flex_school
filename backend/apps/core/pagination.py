from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from rest_framework.pagination import CursorPagination
from rest_framework.response import Response


class StableCursorPagination(CursorPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = ("-created_at", "-id")

    @staticmethod
    def _cursor(url: str | None) -> str | None:
        if not url:
            return None
        values = parse_qs(urlparse(url).query).get("cursor")
        return values[0] if values else None

    def get_paginated_response(self, data: list[object]) -> Response:
        next_cursor = self._cursor(self.get_next_link())
        return Response(
            {
                "items": data,
                "next_cursor": next_cursor,
                "has_more": next_cursor is not None,
            }
        )
