from __future__ import annotations

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from prometheus_client import REGISTRY, CollectorRegistry, multiprocess


def multiprocess_directory(value: str | None = None) -> Path | None:
    raw = value if value is not None else os.getenv("PROMETHEUS_MULTIPROC_DIR", "")
    if not raw:
        return None
    configured = Path(raw)
    if not configured.is_absolute():
        raise ImproperlyConfigured("PROMETHEUS_MULTIPROC_DIR must be an absolute path")
    if configured.is_symlink():
        raise ImproperlyConfigured("PROMETHEUS_MULTIPROC_DIR cannot be a symbolic link")
    resolved = configured.resolve(strict=False)
    if resolved == Path(resolved.anchor) or len(resolved.parts) < 3:
        raise ImproperlyConfigured("PROMETHEUS_MULTIPROC_DIR is too broad")
    return resolved


def prepare_multiprocess_directory(value: str | None = None) -> Path:
    directory = multiprocess_directory(value)
    if directory is None:
        raise ImproperlyConfigured("PROMETHEUS_MULTIPROC_DIR must be configured")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not directory.is_dir():
        raise ImproperlyConfigured("PROMETHEUS_MULTIPROC_DIR must be a directory")
    if not os.access(directory, os.R_OK | os.W_OK | os.X_OK):
        raise ImproperlyConfigured("PROMETHEUS_MULTIPROC_DIR must be writable")
    for artifact in directory.iterdir():
        if artifact.is_file() and not artifact.is_symlink() and artifact.suffix == ".db":
            artifact.unlink()
    return directory


def scrape_registry() -> CollectorRegistry:
    directory = multiprocess_directory()
    if directory is None:
        return REGISTRY
    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(  # type: ignore[no-untyped-call]
        registry,
        path=str(directory),
    )
    return registry


def mark_process_dead(pid: int) -> None:
    directory = multiprocess_directory()
    if directory is not None:
        multiprocess.mark_process_dead(pid, path=str(directory))  # type: ignore[no-untyped-call]
