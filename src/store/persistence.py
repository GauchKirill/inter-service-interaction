import sqlite3
from datetime import datetime
from uuid import UUID

from common.database import Database
from common.errors import Conflict, NotFound
from store.domain import Artifact, Receipt

SCHEMA = """
CREATE TABLE IF NOT EXISTS artifacts (
    submission_id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL,
    assignment_id TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    filename TEXT NOT NULL,
    size INTEGER NOT NULL CHECK(size = length(content)),
    content BLOB NOT NULL,
    idempotency_key TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS artifacts_by_assignment ON artifacts(assignment_id, submitted_at);
"""
COLUMNS = "submission_id, student_id, assignment_id, submitted_at, filename, size"


def _receipt(row: sqlite3.Row) -> Receipt:
    return Receipt(
        UUID(row["submission_id"]),
        row["student_id"],
        row["assignment_id"],
        datetime.fromisoformat(row["submitted_at"]),
        row["filename"],
        row["size"],
    )


class SqliteArtifacts:
    def __init__(self, database: Database):
        self.database = database
        database.initialize(SCHEMA)

    def save(self, artifact: Artifact, key: str | None) -> Receipt:
        r = artifact.receipt
        with self.database.connect() as db:
            # UNIQUE допускает несколько NULL. Без ключа каждая отправка — новая сдача.
            cursor = db.execute(
                f"""INSERT INTO artifacts ({COLUMNS}, content, idempotency_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(idempotency_key) DO NOTHING""",
                (
                    str(r.submission_id),
                    r.student_id,
                    r.assignment_id,
                    r.submitted_at.isoformat(),
                    r.filename,
                    r.size,
                    artifact.content,
                    key,
                ),
            )
            if cursor.rowcount:
                return r
            row = db.execute("SELECT * FROM artifacts WHERE idempotency_key = ?", (key,)).fetchone()
            existing = Artifact(_receipt(row), row["content"])
            if not existing.same_upload(artifact):
                raise Conflict("Idempotency-Key уже использован для другой сдачи")
            return existing.receipt

    def _row(self, submission_id: UUID, *, with_content: bool) -> sqlite3.Row:
        columns = "*" if with_content else COLUMNS
        with self.database.connect() as db:
            row: sqlite3.Row | None = db.execute(
                f"SELECT {columns} FROM artifacts WHERE submission_id = ?", (str(submission_id),)
            ).fetchone()
        if row is None:
            raise NotFound("Сдача не найдена")
        return row

    def receipt(self, submission_id: UUID) -> Receipt:
        return _receipt(self._row(submission_id, with_content=False))

    def get(self, submission_id: UUID) -> Artifact:
        row = self._row(submission_id, with_content=True)
        return Artifact(_receipt(row), row["content"])

    def by_assignment(self, assignment: str) -> list[Receipt]:
        with self.database.connect() as db:
            rows = db.execute(
                f"""SELECT {COLUMNS} FROM artifacts WHERE assignment_id = ?
                    ORDER BY submitted_at, submission_id""",
                (assignment,),
            )
            return [_receipt(row) for row in rows]
