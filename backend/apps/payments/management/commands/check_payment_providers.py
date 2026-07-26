from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.payments.clamav import ClamAVAdapter


class Command(BaseCommand):
    help = "Probe payment-specific providers required for a safe production release."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--no-probe",
            action="store_true",
            help="Validate configuration without opening a network connection.",
        )

    def handle(self, *args: object, **options: object) -> None:
        readiness = ClamAVAdapter().readiness(probe=not bool(options["no_probe"]))
        if not readiness.ready:
            raise CommandError(readiness.reason)
        self.stdout.write(self.style.SUCCESS(f"{readiness.provider}: {readiness.reason}"))
