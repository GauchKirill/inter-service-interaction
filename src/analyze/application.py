from typing import Protocol
from uuid import UUID

from analyze.domain import BuildReport, ReportFactory
from common.contracts import Submission
from common.errors import NotFound


class ArtifactSource(Protocol):
    def receipt(self, submission_id: UUID) -> Submission: ...
    def content(self, receipt: Submission) -> bytes: ...


class Reports(Protocol):
    def find(self, submission_id: UUID) -> BuildReport | None: ...
    def save_once(self, report: BuildReport) -> BuildReport: ...
    def by_assignment(self, assignment: str) -> list[BuildReport]: ...


class Analysis:
    def __init__(self, store: ArtifactSource, reports: Reports, factory: ReportFactory) -> None:
        self.store = store
        self.reports = reports
        self.factory = factory

    def ensure(self, submission_id: UUID) -> BuildReport:
        existing = self.reports.find(submission_id)
        if existing is not None:
            return existing
        receipt = self.store.receipt(submission_id)
        content = self.store.content(receipt)
        report = self.factory.create(
            submission_id, receipt.assignment_id, receipt.filename, content
        )
        return self.reports.save_once(report)

    def get(self, submission_id: UUID) -> BuildReport:
        report = self.reports.find(submission_id)
        if report is None:
            raise NotFound("Отчёт не найден")
        return report

    def by_assignment(self, assignment: str) -> list[BuildReport]:
        return self.reports.by_assignment(assignment)
