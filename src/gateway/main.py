from uuid import UUID

from fastapi import FastAPI, Response

from common.client import Peer
from common.contracts import Assignment, Report
from common.examples import FAILED, GREEN, PASSED, RED, SUMMARY, example, outcomes
from common.web import DOWNLOAD, UploadForm, download, errors, make_app
from gateway.adapters import AnalyzeClient, StoreClient
from gateway.application import Gateway, SubmissionView, Summary


def build_api(store: Peer, analyze: Peer) -> FastAPI:
    def close() -> None:
        store.client.close()
        analyze.client.close()

    app = make_app("Gateway", close)
    gateway = Gateway(StoreClient(store), AnalyzeClient(analyze))
    upstream = errors(404, 502, 503, 504)

    @app.post(
        "/submissions",
        status_code=201,
        summary="Сдать работу и дождаться отчёта",
        responses={201: outcomes(GREEN, RED), **errors(409, 413, 502, 503, 504)},
    )
    def submit(form: UploadForm, response: Response) -> SubmissionView:
        """Для безопасного повтора передайте тот же Idempotency-Key и те же данные.
        FAILED означает завершённую проверку. При сбое после записи в ответе есть submission_id."""
        result = gateway.submit(form)
        response.headers["Location"] = f"/submissions/{result.submission_id}"
        return result

    @app.get(
        "/submissions/{submission_id}",
        summary="Сдача и её текущий статус",
        responses={200: example(GREEN), **upstream},
    )
    def submission(submission_id: UUID) -> SubmissionView:
        return gateway.submission(submission_id)

    @app.get(
        "/submissions/{submission_id}/artifact",
        summary="Скачать исходную работу",
        response_class=Response,
        responses={**DOWNLOAD, **upstream},
    )
    def artifact(submission_id: UUID) -> Response:
        return download(*gateway.artifact(submission_id))

    @app.get(
        "/submissions/{submission_id}/report",
        summary="Получить готовый отчёт",
        responses={200: outcomes(PASSED, FAILED), **upstream},
    )
    def report(submission_id: UUID) -> Report:
        return gateway.analyze.get(submission_id)

    @app.put(
        "/submissions/{submission_id}/report",
        summary="Завершить проверку после сбоя",
        responses={200: outcomes(PASSED, FAILED), **upstream},
    )
    def ensure(submission_id: UUID) -> Report:
        """Если отчёт уже создан, вернётся тот же результат с исходным временем проверки."""
        return gateway.analyze.ensure(submission_id)

    @app.get(
        "/assignments/{assignment_id}/reports",
        summary="Сводка преподавателя по всем попыткам",
        responses={200: example(SUMMARY), **errors(502, 503, 504)},
    )
    def summary(assignment_id: Assignment) -> Summary:
        """В PENDING попадают сдачи, для которых ещё нет отчёта. Для них success равен null."""
        return gateway.summary(assignment_id)

    return app


def create_app() -> FastAPI:
    return build_api(
        Peer.configured("Store", 8001, timeout=3), Peer.configured("Analyze", 8002, timeout=7)
    )
