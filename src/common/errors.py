from typing import Literal
from uuid import UUID


class NotFound(Exception):
    """Ресурс отсутствует."""


class Conflict(Exception):
    """Ключ операции занят другой сдачей."""


class ServiceFailure(Exception):
    def __init__(self, service: str, reason: Literal["invalid", "unavailable", "timeout"]) -> None:
        super().__init__(service, reason)
        self.service = service
        self.reason = reason
        self.submission_id: UUID | None = None
