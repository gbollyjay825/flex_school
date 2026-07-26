from __future__ import annotations

from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.jobs.models import DeadLetterRecord, OutboxEvent
from apps.jobs.services import requeue_dead_letter


class Command(BaseCommand):
    help = "Requeue one dead-letter occurrence with an operator and reason."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("record_id", type=UUID)
        parser.add_argument("--operator", required=True)
        parser.add_argument("--reason", required=True)

    def handle(self, *args: Any, **options: Any) -> None:
        del args
        try:
            event = requeue_dead_letter(
                record_id=options["record_id"],
                actor_reference=str(options["operator"]),
                reason=str(options["reason"]),
            )
        except (DeadLetterRecord.DoesNotExist, OutboxEvent.DoesNotExist, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Requeued outbox event {event.id}."))
