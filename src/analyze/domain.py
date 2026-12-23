from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Protocol
from uuid import UUID


class Status(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class Verdict:
    status: Status
    details: str

    def __post_init__(self) -> None:
        if not self.details.strip():
            raise ValueError("Проверка должна содержать пояснение")


class Check(Protocol):
    def check(self, filename: str, content: bytes) -> Verdict: ...


class SourceCheck:
    extensions = frozenset(
        {
            ".py",
            ".c",
            ".cpp",
            ".cc",
            ".cxx",
            ".java",
            ".kt",
            ".go",
            ".cs",
            ".js",
            ".ts",
            ".rs",
        }
    )

    def check(self, filename: str, content: bytes) -> Verdict:
        if PurePosixPath(filename).suffix.lower() not in self.extensions:
            return Verdict(Status.FAILED, "Расширение исходника не поддерживается")
        if not content.strip():
            return Verdict(Status.FAILED, "В исходнике нет кода")
        if b"\x00" in content:
            return Verdict(Status.FAILED, "Вместо текста обнаружены двоичные данные")
        return Verdict(Status.PASSED, "Найден непустой исходный файл")


@dataclass(frozen=True)
class BuildReport:
    submission_id: UUID
    assignment_id: str
    verdict: Verdict
    checked_at: datetime

    @property
    def success(self) -> bool:
        return self.verdict.status == Status.PASSED

    @property
    def status(self) -> Status:
        return self.verdict.status

    @property
    def details(self) -> str:
        return self.verdict.details


class ReportFactory:
    """Зависимости задают формат и правило для всех остальных файлов."""

    def __init__(self, formats: dict[str, Check], default: Check) -> None:
        self.formats = formats
        self.default = default

    def create(
        self, submission_id: UUID, assignment: str, filename: str, content: bytes
    ) -> BuildReport:
        check = self.formats.get(PurePosixPath(filename).suffix.lower(), self.default)
        verdict = check.check(filename, content)
        return BuildReport(submission_id, assignment, verdict, datetime.now(UTC))
