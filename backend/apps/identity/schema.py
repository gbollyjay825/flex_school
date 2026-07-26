from __future__ import annotations

from drf_spectacular.extensions import OpenApiAuthenticationExtension


class Auth0JWTAuthenticationScheme(OpenApiAuthenticationExtension):  # type: ignore[no-untyped-call]
    target_class = "apps.identity.authentication.Auth0JWTAuthentication"
    name = "auth0Bearer"

    def get_security_definition(self, auto_schema: object) -> dict[str, str]:
        del auto_schema
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Auth0 RS256 access token. Identity only; Django resolves permissions.",
        }
