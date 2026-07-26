from __future__ import annotations

import argparse
import os
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from celery.beat import PersistentScheduler

DEFAULT_HEARTBEAT_PATH = "/tmp/flexschools-beat/heartbeat"  # noqa: S108
DEFAULT_MAX_AGE_SECONDS = 90


def heartbeat_path() -> Path:
    return Path(os.getenv("FLEXSCHOOLS_BEAT_HEARTBEAT_FILE", DEFAULT_HEARTBEAT_PATH))


def write_heartbeat(path: Path | None = None) -> None:
    destination = path or heartbeat_path()
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp")
    temporary.write_text(f"{time.time():.6f}\n", encoding="ascii")
    os.replace(temporary, destination)


def heartbeat_is_fresh(
    path: Path | None = None,
    *,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
) -> bool:
    if max_age_seconds < 1:
        return False
    try:
        modified_at = (path or heartbeat_path()).stat().st_mtime
    except OSError:
        return False
    age = time.time() - modified_at
    return 0 <= age <= max_age_seconds


class HeartbeatPersistentScheduler(PersistentScheduler):  # type: ignore[misc]
    """Celery Beat scheduler that proves its event loop is still advancing."""

    def tick(self, *args: Any, **kwargs: Any) -> float:
        delay = float(super().tick(*args, **kwargs))
        write_heartbeat()
        return delay


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--max-age-seconds",
        type=int,
        default=DEFAULT_MAX_AGE_SECONDS,
    )
    arguments = parser.parse_args()
    if arguments.check:
        return 0 if heartbeat_is_fresh(max_age_seconds=arguments.max_age_seconds) else 1
    parser.error("--check is required")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
