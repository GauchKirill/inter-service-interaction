"""Общий словарь HTTP. Доменные объекты сервисов от него не зависят."""

from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_FILE = 10 * 1024 * 1024
Student = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\p{C}]+$"),
]
Assignment = Annotated[
    str, StringConstraints(min_length=1, max_length=100, pattern=r"^[\w-][\w.-]*$")
]


@dataclass(frozen=True)
class Upload:
    student_id: str
    assignment_id: str
    filename: str
    content: bytes
    key: str | None


class Submission(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)
    submission_id: UUID
    student_id: Student
    assignment_id: Assignment
    submitted_at: AwareDatetime
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=0, le=MAX_FILE)


class Report(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)
    submission_id: UUID
    assignment_id: Assignment
    status: Literal["PASSED", "FAILED"]
    success: bool = Field(strict=True)
    details: str = Field(min_length=1)
    checked_at: AwareDatetime

    @model_validator(mode="after")
    def consistent(self) -> "Report":
        if self.success != (self.status == "PASSED"):
            raise ValueError("Статус и признак успеха противоречат друг другу")
        return self


class Problem(BaseModel):
    detail: str
    service: str | None = None
    submission_id: UUID | None = None
