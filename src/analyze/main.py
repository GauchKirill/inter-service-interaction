import os
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI

from analyze.application import Analysis
from analyze.archive import ZipCheck
from analyze.domain import ReportFactory, SourceCheck
from analyze.persistence import SqliteReports
from common.client import ArtifactReader, Peer
from common.contracts import Assignment, Report
from common.database import Database
from common.examples import FAILED, PASSED, example, outcomes
from common.web import errors, make_app


def create_app() -> FastAPI:
    source = SourceCheck()
    factory = ReportFactory({".zip": ZipCheck(source)}, source)
    path = Path(os.getenv("ANALYZE_DB", "data/analyze.sqlite3"))
    reports = SqliteReports(Database(path))
    store = Peer.configured("Store", 8001, timeout=2)
    analysis = Analysis(ArtifactReader(store), reports, factory)
    app = make_app("Analyze", close=store.client.close)

    @app.put(
        "/reports/{submission_id}",
        summary="Проверить артефакт или вернуть готовый отчёт",
        responses={200: outcomes(PASSED, FAILED), **errors(404, 502, 503, 504)},
    )
    def ensure(submission_id: UUID) -> Report:
        return Report.model_validate(analysis.ensure(submission_id))

    @app.get(
        "/reports/{submission_id}",
        summary="Прочитать готовый отчёт",
        responses={200: outcomes(PASSED, FAILED), **errors(404)},
    )
    def report(submission_id: UUID) -> Report:
        return Report.model_validate(analysis.get(submission_id))

    @app.get(
        "/assignments/{assignment_id}/reports",
        summary="Все готовые отчёты по заданию",
        responses={200: example([PASSED, FAILED])},
    )
    def by_assignment(assignment_id: Assignment) -> list[Report]:
        return [Report.model_validate(r) for r in analysis.by_assignment(assignment_id)]

    return app
