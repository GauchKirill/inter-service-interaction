from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel

from common.contracts import Report, Submission, Upload
from common.errors import NotFound, ServiceFailure


class Store(Protocol):
    def save(self, upload: Upload) -> Submission: ...
    def receipt(self, submission_id: UUID) -> Submission: ...
    def content(self, receipt: Submission) -> bytes: ...
    def by_assignment(self, assignment: str) -> list[Submission]: ...


class Analyze(Protocol):
    def ensure(self, submission_id: UUID) -> Report: ...
    def get(self, submission_id: UUID) -> Report: ...
    def by_assignment(self, assignment: str) -> list[Report]: ...


class SubmissionView(Submission):
    report: Report | None
    status: Literal["PASSED", "FAILED", "PENDING"]
    success: bool | None


class Summary(BaseModel):
    assignment_id: str
    total: int
    passed: int
    failed: int
    pending: int
    submissions: list[SubmissionView]


def _view(receipt: Submission, report: Report | None) -> SubmissionView:
    if report and (
        report.assignment_id != receipt.assignment_id
        or report.submission_id != receipt.submission_id
    ):
        raise ServiceFailure("Analyze", "invalid")
    return SubmissionView(
        **receipt.model_dump(),
        report=report,
        status=report.status if report else "PENDING",
        success=report.success if report else None,
    )


class Gateway:
    def __init__(self, store: Store, analyze: Analyze) -> None:
        self.store = store
        self.analyze = analyze

    def submit(self, upload: Upload) -> SubmissionView:
        receipt = self.store.save(upload)
        try:
            return _view(receipt, self.analyze.ensure(receipt.submission_id))
        except NotFound as exc:
            # Store уже подтвердил запись. Отсутствие этой сдачи у Analyze — сбой взаимодействия.
            failure = ServiceFailure("Analyze", "invalid")
            failure.submission_id = receipt.submission_id
            raise failure from exc
        except ServiceFailure as exc:
            exc.submission_id = receipt.submission_id
            raise

    def submission(self, submission_id: UUID) -> SubmissionView:
        receipt = self.store.receipt(submission_id)
        try:
            report = self.analyze.get(submission_id)
        except NotFound:
            return _view(receipt, None)
        return _view(receipt, report)

    def artifact(self, submission_id: UUID) -> tuple[str, bytes]:
        receipt = self.store.receipt(submission_id)
        return receipt.filename, self.store.content(receipt)

    def summary(self, assignment: str) -> Summary:
        # Два запроса независимо от количества сдач. Основа списка — квитанции Store.
        receipts = self.store.by_assignment(assignment)
        reports = {r.submission_id: r for r in self.analyze.by_assignment(assignment)}
        entries = [_view(s, reports.get(s.submission_id)) for s in receipts]
        return Summary(
            assignment_id=assignment,
            total=len(entries),
            passed=sum(s.status == "PASSED" for s in entries),
            failed=sum(s.status == "FAILED" for s in entries),
            pending=sum(s.status == "PENDING" for s in entries),
            submissions=entries,
        )
