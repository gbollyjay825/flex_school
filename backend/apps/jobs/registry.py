from __future__ import annotations

from collections.abc import Callable, Mapping
from threading import RLock
from typing import Any

from apps.jobs.errors import HandlerNotRegisteredError

JobHandler = Callable[[Mapping[str, Any], Mapping[str, str]], Mapping[str, Any] | None]


class HandlerRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, JobHandler] = {}
        self._lock = RLock()

    def register(self, topic: str, handler: JobHandler) -> None:
        normalised = topic.strip()
        if not normalised:
            raise ValueError("Topic cannot be empty.")
        with self._lock:
            existing = self._handlers.get(normalised)
            if existing is not None and existing is not handler:
                raise ValueError(f"A different handler is already registered for '{normalised}'.")
            self._handlers[normalised] = handler

    def handler(self, topic: str) -> JobHandler:
        with self._lock:
            try:
                return self._handlers[topic]
            except KeyError:
                raise HandlerNotRegisteredError(topic) from None

    def topics(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._handlers))


handler_registry = HandlerRegistry()


def job_handler(topic: str) -> Callable[[JobHandler], JobHandler]:
    def decorator(handler: JobHandler) -> JobHandler:
        handler_registry.register(topic, handler)
        return handler

    return decorator
