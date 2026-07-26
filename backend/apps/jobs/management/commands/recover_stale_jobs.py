from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from apps.jobs.services import recover_stale_events, schedule_due_events


class Command(BaseCommand):
    help = "Recover expired outbox worker leases and schedule recovered work."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--lock-timeout-seconds", type=int, default=900)
        parser.add_argument("--limit", type=int, default=500)

    def handle(self, *args: Any, **options: Any) -> None:
        del args
        recovered = recover_stale_events(lock_timeout_seconds=int(options["lock_timeout_seconds"]))
        scheduled = schedule_due_events(limit=int(options["limit"]))
        self.stdout.write(
            self.style.SUCCESS(f"Recovered {recovered} lease(s); scheduled {scheduled} event(s).")
        )
