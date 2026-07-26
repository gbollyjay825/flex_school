from __future__ import annotations

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.requests import request_id
from apps.lending.models import FLEXFEES_DESTINATION
from apps.lending.serializers import (
    FlexFeesHandoffRequestSerializer,
    FlexFeesHandoffResponseSerializer,
)
from apps.lending.services import record_flexfees_handoff


class FlexFeesHandoffView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    throttle_scope = "mutations"

    @extend_schema(
        operation_id="public_payment_link_flexfees_handoff_create",
        auth=[],
        request=FlexFeesHandoffRequestSerializer,
        responses={201: FlexFeesHandoffResponseSerializer},
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                type=str,
                location=OpenApiParameter.HEADER,
                required=True,
                description="Opaque retry key scoped to this public payment link.",
            )
        ],
    )
    def post(self, request: Request, token: str) -> Response:
        serializer = FlexFeesHandoffRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record_flexfees_handoff(
            token=token,
            idempotency_key=request.headers.get("Idempotency-Key", ""),
            request_id=request_id(request),
        )
        response = Response(
            {"url": FLEXFEES_DESTINATION},
            status=status.HTTP_201_CREATED,
        )
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response
