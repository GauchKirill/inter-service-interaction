import sqlite3
from datetime import datetime
from uuid import UUID

from analyze.domain import BuildReport, Status, Verdict
from common.database import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    submission_id TEXT PRIMARY KEY,
    assignment_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('PASSED', 'FAILED')),
    details TEXT NOT NULL,
    checked_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_by_assignment ON reports(assignment_id, checked_at);
"""


def _report(row: sqlite3.Row) -> BuildReport:
    return BuildReport(
        UUID(row["submission_id"]),
        row["assignment_id"],
        Verdict(Status(row["status"]), row["details"]),
        datetime.fromisoformat(row["checked_at"]),
    )


class SqliteReports:
    def __init__(self, database: Database):
        self.database = database
        database.initialize(SCHEMA)

    def find(self, submission_id: UUID) -> BuildReport | None:
        with self.database.connect() as db:
            row = db.execute(
                "SELECT * FROM reports WHERE submission_id = ?", (str(submission_id),)
            ).fetchone()
            return _report(row) if row else None

    def save_once(self, report: BuildReport) -> BuildReport:
        with self.database.connect() as db:
            db.execute(
                """INSERT INTO reports (submission_id, assignment_id, status, details, checked_at)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT(submission_id) DO NOTHING""",
                (
                    str(report.submission_id),
                    report.assignment_id,
                    report.status.value,
                    report.details,
                    report.checked_at.isoformat(),
                ),
            )
            # При двух одновременных PUT оба клиента получат первый сохранённый отчёт.
            row = db.execute(
                "SELECT * FROM reports WHERE submission_id = ?", (str(report.submission_id),)
            ).fetchone()
            return _report(row)

    def by_assignment(self, assignment: str) -> list[BuildReport]:
        with self.database.connect() as db:
            return [
                _report(row)
                for row in db.execute(
                    "SELECT * FROM reports WHERE assignment_id = ? ORDER BY checked_at",
                    (assignment,),
                )
            ]
