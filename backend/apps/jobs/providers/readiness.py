from __future__ import annotations

from typing import Any

from apps.jobs.errors import JobError
from apps.jobs.providers.base import ProviderReadiness, provider_mode
from apps.jobs.providers.google_vision import GoogleVisionAdapter
from apps.jobs.providers.meta import MetaCloudAdapter
from apps.jobs.providers.paystack import PaystackAdapter
from apps.jobs.providers.resend import ResendAdapter
from apps.jobs.providers.storage import SpacesStorageAdapter
from apps.payments.clamav import ClamAVAdapter


def provider_readiness(*, probe: bool = False) -> tuple[ProviderReadiness, ...]:
    adapters: tuple[Any, ...] = (
        PaystackAdapter(),
        ResendAdapter(),
        MetaCloudAdapter(),
        SpacesStorageAdapter(),
        GoogleVisionAdapter(),
        ClamAVAdapter(),
    )
    results: list[ProviderReadiness] = []
    for adapter in adapters:
        readiness = adapter.readiness()
        if not probe or not readiness.ready:
            results.append(readiness)
            continue
        try:
            adapter.probe()
        except JobError as exc:
            results.append(
                ProviderReadiness(
                    provider=readiness.provider,
                    configured=True,
                    ready=False,
                    mode=provider_mode(),
                    reason=exc.safe_message,
                )
            )
        except Exception:
            results.append(
                ProviderReadiness(
                    provider=readiness.provider,
                    configured=True,
                    ready=False,
                    mode=provider_mode(),
                    reason=f"{readiness.provider} readiness probe failed.",
                )
            )
        else:
            results.append(
                ProviderReadiness(
                    provider=readiness.provider,
                    configured=True,
                    ready=True,
                    mode=provider_mode(),
                    reason="configured and reachable",
                )
            )
    return tuple(results)


def all_providers_ready(*, probe: bool = False) -> bool:
    return all(item.ready for item in provider_readiness(probe=probe))
