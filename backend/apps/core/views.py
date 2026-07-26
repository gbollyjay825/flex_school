from __future__ import annotations

from typing import Any

import redis
from django.conf import settings
from django.core.files.storage import default_storage
from django.db import connection
from django.http import HttpRequest, JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.metrics import set_readiness


def api_not_found(request: HttpRequest, unmatched: str = "") -> JsonResponse:
    del unmatched
    return JsonResponse(
        {
            "error": {
                "code": "not_found",
                "message": "The requested resource was not found.",
                "details": {},
                "request_id": getattr(request, "request_id", ""),
            }
        },
        status=404,
    )


class LiveView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]

    @extend_schema(responses={200: dict[str, str]}, auth=[])
    def get(self, request: Request) -> Response:
        del request
        return Response({"status": "ok"})


class ReadyView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]

    @extend_schema(responses={200: dict[str, Any], 503: dict[str, Any]}, auth=[])
    def get(self, request: Request) -> Response:
        checks: dict[str, str] = {}
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "unavailable"
        set_readiness("database", checks["database"] == "ok")
        if settings.READINESS_CHECK_REDIS:
            try:
                redis.Redis.from_url(
                    settings.REDIS_URL,
                    socket_connect_timeout=2,
                    socket_timeout=2,
                ).ping()
                checks["redis"] = "ok"
            except Exception:
                checks["redis"] = "unavailable"
            set_readiness("redis", checks["redis"] == "ok")
        if settings.READINESS_CHECK_STORAGE:
            try:
                default_storage.exists(".flexschools-readiness")
                checks["storage"] = "ok"
            except Exception:
                checks["storage"] = "unavailable"
            set_readiness("storage", checks["storage"] == "ok")
        if any(value != "ok" for value in checks.values()):
            return Response(
                {
                    "error": {
                        "code": "dependency_unavailable",
                        "message": "One or more required dependencies are unavailable.",
                        "details": {"checks": checks},
                        "request_id": getattr(request, "request_id", ""),
                    }
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"status": "ok", "checks": checks})


class VersionView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]

    @extend_schema(responses={200: dict[str, str]}, auth=[])
    def get(self, request: Request) -> Response:
        del request
        return Response(
            {
                "version": settings.APP_VERSION,
                "release_sha": settings.RELEASE_SHA,
                "build_time": settings.BUILD_TIME,
            }
        )
