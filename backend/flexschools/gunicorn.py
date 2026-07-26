from __future__ import annotations

import os
from typing import Protocol

from apps.core.prometheus import mark_process_dead, prepare_multiprocess_directory

bind = os.getenv("FLEXSCHOOLS_GUNICORN_BIND", "0.0.0.0:8000")
workers = int(os.getenv("FLEXSCHOOLS_GUNICORN_WORKERS", "3"))
threads = int(os.getenv("FLEXSCHOOLS_GUNICORN_THREADS", "2"))
timeout = int(os.getenv("FLEXSCHOOLS_GUNICORN_TIMEOUT", "60"))
graceful_timeout = int(os.getenv("FLEXSCHOOLS_GUNICORN_GRACEFUL_TIMEOUT", "30"))
# Nginx emits the bounded structured access event. Gunicorn's default access
# line contains the full URI and would expose payment-link or webhook query
# tokens, so application-server request-line logging is deliberately disabled.
accesslog = None
errorlog = "-"
capture_output = True


class Worker(Protocol):
    pid: int


def on_starting(server: object) -> None:
    del server
    prepare_multiprocess_directory()


def child_exit(server: object, worker: Worker) -> None:
    del server
    mark_process_dead(worker.pid)
