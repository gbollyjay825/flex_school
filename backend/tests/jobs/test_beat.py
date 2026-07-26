from __future__ import annotations

import os
import time
from pathlib import Path

from apps.jobs.beat import heartbeat_is_fresh, write_heartbeat


def test_beat_heartbeat_is_atomic_and_fresh(tmp_path: Path) -> None:
    heartbeat = tmp_path / "runtime" / "beat-heartbeat"
    write_heartbeat(heartbeat)

    assert heartbeat.read_text(encoding="ascii").strip()
    assert heartbeat_is_fresh(heartbeat, max_age_seconds=30)
    assert not list(heartbeat.parent.glob(".*.tmp"))


def test_beat_heartbeat_rejects_missing_future_and_stale_files(
    tmp_path: Path,
) -> None:
    heartbeat = tmp_path / "beat-heartbeat"
    assert not heartbeat_is_fresh(heartbeat)

    heartbeat.write_text("heartbeat\n", encoding="ascii")
    stale = time.time() - 120
    os.utime(heartbeat, (stale, stale))
    assert not heartbeat_is_fresh(heartbeat, max_age_seconds=90)

    future = time.time() + 120
    os.utime(heartbeat, (future, future))
    assert not heartbeat_is_fresh(heartbeat, max_age_seconds=90)
