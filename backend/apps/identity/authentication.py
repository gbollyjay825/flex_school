from __future__ import annotations

from datetime import timedelta
from functools import lru_cache
from typing import Any

import jwt
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from jwt import InvalidTokenError, PyJWKClient, PyJWKClientError
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.request import Request

from apps.core.tenant import set_user_context
from apps.identity.models import User, UserStatus


@lru_cache(maxsize=1)
def _jwks_client() -> PyJWKClient:
    if not settings.AUTH0_JWKS_URL:
        raise exceptions.AuthenticationFailed("Auth0 JWKS is not configured")
    return PyJWKClient(
        settings.AUTH0_JWKS_URL,
        cache_keys=True,
        lifespan=300,
        timeout=5,
    )


class Auth0JWTAuthentication(BaseAuthentication):
    keyword = b"bearer"

    def authenticate(self, request: Request) -> tuple[User, dict[str, Any]] | None:
        if settings.AUTH_TEST_BYPASS_ENABLED:
            subject = request.headers.get("X-Test-Auth0-Subject")
            if subject:
                return self._authenticate_subject(subject, {"sub": subject, "test": True})

        parts = get_authorization_header(request).split()
        if not parts:
            return None
        if parts[0].lower() != self.keyword or len(parts) != 2:
            raise exceptions.AuthenticationFailed("Invalid Authorization header")
        try:
            token = parts[1].decode("ascii")
        except UnicodeDecodeError as exc:
            raise exceptions.AuthenticationFailed("Invalid bearer token") from exc

        try:
            unverified_header = jwt.get_unverified_header(token)
            if unverified_header.get("alg") not in settings.AUTH0_ALGORITHMS:
                raise exceptions.AuthenticationFailed("Unsupported token algorithm")
            signing_key = _jwks_client().get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=list(settings.AUTH0_ALGORITHMS),
                audience=settings.AUTH0_AUDIENCE,
                issuer=settings.AUTH0_ISSUER,
                leeway=settings.AUTH0_LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "sub"]},
            )
        except exceptions.AuthenticationFailed:
            raise
        except (InvalidTokenError, PyJWKClientError, ValueError) as exc:
            raise exceptions.AuthenticationFailed("Invalid or expired access token") from exc
        return self._authenticate_subject(str(claims["sub"]), claims)

    def _authenticate_subject(
        self,
        subject: str,
        claims: dict[str, Any],
    ) -> tuple[User, dict[str, Any]]:
        try:
            user = User.objects.get(auth0_subject=subject)
        except User.DoesNotExist:
            user = self._link_verified_invited_identity(subject, claims)
        if user.status == UserStatus.SUSPENDED:
            raise exceptions.AuthenticationFailed("Account is suspended")
        now = timezone.now()
        if user.last_seen_at is None or user.last_seen_at < now - timedelta(minutes=5):
            User.objects.filter(id=user.id).update(last_seen_at=now, updated_at=now)
            user.last_seen_at = now
            user.updated_at = now
        set_user_context(user.id)
        return user, claims

    @staticmethod
    @transaction.atomic
    def _link_verified_invited_identity(subject: str, claims: dict[str, Any]) -> User:
        email = str(claims.get("email", "")).strip().lower()
        if not email or claims.get("email_verified") is not True:
            raise exceptions.AuthenticationFailed("Identity is not provisioned")
        try:
            user = User.objects.select_for_update().get(
                email=email,
                auth0_subject__isnull=True,
                status=UserStatus.INVITED,
            )
        except User.DoesNotExist as exc:
            raise exceptions.AuthenticationFailed("Identity is not provisioned") from exc
        user.auth0_subject = subject
        try:
            user.save(update_fields=["auth0_subject", "updated_at"])
        except IntegrityError as exc:
            raise exceptions.AuthenticationFailed("Identity is already linked") from exc
        return user

    def authenticate_header(self, request: Request) -> str:
        del request
        return 'Bearer realm="flexschools"'
