from __future__ import annotations

from django.apps import AppConfig


class CommunicationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.communications"
    label = "communications"

    def ready(self) -> None:
        from apps.communications import handlers

        del handlers
