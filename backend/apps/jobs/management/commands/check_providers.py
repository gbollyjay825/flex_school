from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.jobs.providers.readiness import provider_readiness


class Command(BaseCommand):
    help = "Validate provider configuration and optionally authenticate to each provider."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--probe",
            action="store_true",
            help="Perform read-only authenticated network probes.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        del args
        probe = bool(options["probe"])
        results = provider_readiness(probe=probe)
        for result in results:
            marker = (
                ("reachable" if result.ready else "not-reachable")
                if probe
                else ("configured" if result.ready else "not-configured")
            )
            self.stdout.write(f"{result.provider}: {marker} ({result.reason})")
        failures = [result.provider for result in results if not result.ready]
        if failures:
            requirement = "reachable" if probe else "configured"
            raise CommandError(f"Providers are not {requirement}: " + ", ".join(sorted(failures)))
        success_message = (
            "All provider probes passed."
            if probe
            else "All provider configurations are valid; reachability was not checked."
        )
        self.stdout.write(self.style.SUCCESS(success_message))
