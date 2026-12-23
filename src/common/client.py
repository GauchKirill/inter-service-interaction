"""Преобразование ошибок транспорта в понятные прикладным сценариям исключения."""

import os
from typing import Any
from uuid import UUID

import httpx
from pydantic import TypeAdapter, ValidationError

from common.contracts import Problem, Submission
from common.errors import Conflict, NotFound, ServiceFailure
from common.web import BINARY, request_id


class Peer:
    def __init__(self, name: str, client: httpx.Client) -> None:
        self.name = name
        self.client = client

    @classmethod
    def configured(cls, name: str, port: int, timeout: float) -> "Peer":
        url = os.getenv(f"{name.upper()}_URL", f"http://127.0.0.1:{port}")
        return cls(
            name,
            httpx.Client(base_url=url, trust_env=False, timeout=httpx.Timeout(timeout, connect=1)),
        )

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        headers = {"X-Request-ID": request_id.get(), **kwargs.pop("headers", {})}
        try:
            response = self.client.request(method, path, headers=headers, **kwargs)
        except httpx.TimeoutException as exc:
            raise ServiceFailure(self.name, "timeout") from exc
        except httpx.RequestError as exc:
            raise ServiceFailure(self.name, "unavailable") from exc

        if response.status_code in (200, 201):
            return response
        if response.status_code == 404:
            raise NotFound("Запрошенная сдача или отчёт не найдены")
        if response.status_code == 409:
            raise Conflict("Idempotency-Key уже использован для другой сдачи")
        # Analyze сам может столкнуться с недоступностью Store.
        name = self.name
        if response.status_code in (502, 503, 504):
            try:
                problem = Problem.model_validate_json(response.content)
                if problem.service in ("Store", "Analyze"):
                    name = problem.service
            except ValidationError:
                pass
        if response.status_code == 504:
            raise ServiceFailure(name, "timeout")
        if response.status_code >= 500 and response.status_code != 502:
            raise ServiceFailure(name, "unavailable")
        raise ServiceFailure(name, "invalid")

    def json[T](self, model: type[T], method: str, path: str, **kwargs: Any) -> T:
        response = self.request(method, path, **kwargs)
        try:
            return TypeAdapter(model).validate_json(response.content)
        except ValidationError as exc:
            raise ServiceFailure(self.name, "invalid") from exc


class ArtifactReader:
    def __init__(self, peer: Peer) -> None:
        self.peer = peer

    def receipt(self, submission_id: UUID) -> Submission:
        receipt = self.peer.json(Submission, "GET", f"/artifacts/{submission_id}")
        if receipt.submission_id != submission_id:
            raise ServiceFailure("Store", "invalid")
        return receipt

    def content(self, receipt: Submission) -> bytes:
        response = self.peer.request("GET", f"/artifacts/{receipt.submission_id}/content")
        if response.headers.get("content-type") != BINARY or len(response.content) != receipt.size:
            raise ServiceFailure("Store", "invalid")
        return response.content
