"""Live provider adapters used by durable jobs."""

from apps.jobs.providers.google_vision import GoogleVisionAdapter
from apps.jobs.providers.meta import MetaCloudAdapter
from apps.jobs.providers.paystack import PaystackAdapter
from apps.jobs.providers.resend import ResendAdapter
from apps.jobs.providers.storage import SpacesStorageAdapter

__all__ = [
    "GoogleVisionAdapter",
    "MetaCloudAdapter",
    "PaystackAdapter",
    "ResendAdapter",
    "SpacesStorageAdapter",
]
