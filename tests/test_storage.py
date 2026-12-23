from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4

import pytest

from analyze.application import Analysis
from analyze.domain import ReportFactory, SourceCheck
from analyze.persistence import SqliteReports
from common.contracts import Submission
from common.database import Database
from common.errors import Conflict, NotFound
from store.domain import Artifact
from store.persistence import SqliteArtifacts


def test_concurrent_submissions_are_atomic(tmp_path):
    database = Database(tmp_path / "store.sqlite3")
    repo = SqliteArtifacts(database)

    def send(_):
        return repo.save(Artifact.create("one", "lab", "code.py", b"ok"), "operation")

    with ThreadPoolExecutor(max_workers=6) as pool:
        receipts = list(pool.map(send, range(12)))
    assert len(set(receipts)) == 1
    saved = receipts[0]
    assert SqliteArtifacts(database).receipt(saved.submission_id) == saved
    assert repo.get(saved.submission_id).content == b"ok"
    for other in [
        Artifact.create("two", "lab", "code.py", b"ok"),
        Artifact.create("one", "lab-2", "code.py", b"ok"),
        Artifact.create("one", "lab", "code.cpp", b"ok"),
        Artifact.create("one", "lab", "code.py", b"different"),
    ]:
        with pytest.raises(Conflict):
            repo.save(other, "operation")
    assert repo.by_assignment("lab") == [saved]
    assert not repo.by_assignment("lab-2")
    with pytest.raises(NotFound):
        repo.get(uuid4())


def test_concurrent_reports_return_one_result(tmp_path):
    repo = SqliteReports(Database(tmp_path / "analyze.sqlite3"))
    factory = ReportFactory({}, SourceCheck())
    sid = uuid4()
    items = [factory.create(sid, "lab", "main.c", b"int main(){}") for _ in range(12)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(repo.save_once, items))
    assert len(set(results)) == 1
    assert repo.by_assignment("lab") == [results[0]]
    assert repo.save_once(replace(results[0], assignment_id="other")) == results[0]
    assert not repo.by_assignment("other")


def test_analyze_reads_saved_bytes_only_once(tmp_path):
    artifact = Artifact.create("one", "lab", "main.py", b"ok")
    sid = artifact.receipt.submission_id

    class FakeStore:
        reads = 0

        def receipt(self, submission_id):
            assert submission_id == sid
            return Submission.model_validate(artifact.receipt)

        def content(self, receipt):
            self.reads += 1
            return artifact.content

    store = FakeStore()
    database = Database(tmp_path / "reports.sqlite3")
    service = Analysis(store, SqliteReports(database), ReportFactory({}, SourceCheck()))
    with pytest.raises(NotFound):
        service.get(sid)
    result = service.ensure(sid)
    assert service.ensure(sid) == result == service.get(sid)
    assert store.reads == 1 and result.success
    assert service.by_assignment("lab") == [result]
    assert SqliteReports(database).find(sid) == result
