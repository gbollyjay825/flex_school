from __future__ import annotations


class JobError(Exception):
    def __init__(
        self,
        *,
        code: str,
        message: str,
        retryable: bool,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.safe_message = message
        self.retryable = retryable


class HandlerNotRegisteredError(JobError):
    def __init__(self, topic: str) -> None:
        super().__init__(
            code="handler_not_registered",
            message=f"No handler is registered for topic '{topic}'.",
            retryable=False,
        )


class OutboxPayloadConflictError(JobError):
    def __init__(self) -> None:
        super().__init__(
            code="outbox_payload_conflict",
            message="The deduplication key is already associated with different work.",
            retryable=False,
        )
