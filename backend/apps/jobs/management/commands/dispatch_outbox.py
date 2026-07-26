from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from apps.jobs.services import schedule_due_events


class Command(BaseCommand):
    help = "Schedule due durable outbox events for Celery delivery."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--limit", type=int, default=500)

    def handle(self, *args: Any, **options: Any) -> None:
        del args
        scheduled = schedule_due_events(limit=int(options["limit"]))
        self.stdout.write(self.style.SUCCESS(f"Scheduled {scheduled} outbox event(s)."))
