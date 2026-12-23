from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4


@dataclass(frozen=True)
class Receipt:
    submission_id: UUID
    student_id: str
    assignment_id: str
    submitted_at: datetime
    filename: str
    size: int

    def __post_init__(self) -> None:
        if not all(s.strip() for s in (self.student_id, self.assignment_id, self.filename)):
            raise ValueError("Для сдачи нужны студент, задание и имя файла")
        if self.size < 0 or self.submitted_at.utcoffset() is None:
            raise ValueError("Некорректный размер или время сдачи")


@dataclass(frozen=True)
class Artifact:
    receipt: Receipt
    content: bytes

    def __post_init__(self) -> None:
        if self.receipt.size != len(self.content):
            raise ValueError("Размер артефакта не совпадает с квитанцией")

    @classmethod
    def create(cls, student: str, assignment: str, filename: str, content: bytes) -> "Artifact":
        receipt = Receipt(uuid4(), student, assignment, datetime.now(UTC), filename, len(content))
        return cls(receipt, content)

    def same_upload(self, other: "Artifact") -> bool:
        a, b = self.receipt, other.receipt
        return (a.student_id, a.assignment_id, a.filename, self.content) == (
            b.student_id,
            b.assignment_id,
            b.filename,
            other.content,
        )
