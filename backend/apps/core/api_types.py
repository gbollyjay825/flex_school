from __future__ import annotations

from typing import TYPE_CHECKING

from rest_framework.request import Request as DRFRequest

if TYPE_CHECKING:
    from apps.identity.models import User

    class AuthenticatedRequest(DRFRequest):
        user: User

else:
    AuthenticatedRequest = DRFRequest
