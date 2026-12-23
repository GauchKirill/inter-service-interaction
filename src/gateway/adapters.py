from uuid import UUID

from common.client import ArtifactReader, Peer
from common.contracts import Report, Submission, Upload
from common.errors import ServiceFailure
from common.web import BINARY


class StoreClient(ArtifactReader):
    def save(self, upload: Upload) -> Submission:
        return self.peer.json(
            Submission,
            "POST",
            "/artifacts",
            data={"student_id": upload.student_id, "assignment_id": upload.assignment_id},
            files={"file": (upload.filename, upload.content, BINARY)},
            headers={"Idempotency-Key": upload.key} if upload.key else {},
        )

    def by_assignment(self, assignment: str) -> list[Submission]:
        rows = self.peer.json(list[Submission], "GET", f"/assignments/{assignment}/artifacts")
        if any(row.assignment_id != assignment for row in rows):
            raise ServiceFailure("Store", "invalid")
        return rows


class AnalyzeClient:
    def __init__(self, peer: Peer) -> None:
        self.peer = peer

    def _report(self, method: str, submission_id: UUID) -> Report:
        report = self.peer.json(Report, method, f"/reports/{submission_id}")
        if report.submission_id != submission_id:
            raise ServiceFailure("Analyze", "invalid")
        return report

    def ensure(self, submission_id: UUID) -> Report:
        return self._report("PUT", submission_id)

    def get(self, submission_id: UUID) -> Report:
        return self._report("GET", submission_id)

    def by_assignment(self, assignment: str) -> list[Report]:
        reports = self.peer.json(list[Report], "GET", f"/assignments/{assignment}/reports")
        if any(row.assignment_id != assignment for row in reports):
            raise ServiceFailure("Analyze", "invalid")
        return reports
