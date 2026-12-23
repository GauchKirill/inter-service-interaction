import os
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, Response

from common.contracts import Assignment, Submission
from common.database import Database
from common.examples import RECEIPT, example
from common.web import DOWNLOAD, UploadForm, download, errors, make_app
from store.application import ArtifactRepository
from store.domain import Artifact
from store.persistence import SqliteArtifacts


def build_api(repository: ArtifactRepository) -> FastAPI:
    app = make_app("Store")

    @app.post(
        "/artifacts",
        status_code=201,
        summary="Сохранить сдачу",
        responses={201: example(RECEIPT), **errors(409, 413)},
    )
    def save(form: UploadForm) -> Submission:
        artifact = Artifact.create(form.student_id, form.assignment_id, form.filename, form.content)
        return Submission.model_validate(repository.save(artifact, form.key))

    @app.get(
        "/artifacts/{submission_id}",
        summary="Получить сведения о сдаче",
        responses={200: example(RECEIPT), **errors(404)},
    )
    def receipt(submission_id: UUID) -> Submission:
        return Submission.model_validate(repository.receipt(submission_id))

    @app.get(
        "/artifacts/{submission_id}/content",
        response_class=Response,
        summary="Скачать сохранённый файл",
        responses={**DOWNLOAD, **errors(404)},
    )
    def content(submission_id: UUID) -> Response:
        artifact = repository.get(submission_id)
        return download(artifact.receipt.filename, artifact.content)

    @app.get(
        "/assignments/{assignment_id}/artifacts",
        summary="Список сдач без содержимого файлов",
        responses={200: example([RECEIPT])},
    )
    def submissions(assignment_id: Assignment) -> list[Submission]:
        return [Submission.model_validate(row) for row in repository.by_assignment(assignment_id)]

    return app


def create_app() -> FastAPI:
    path = Path(os.getenv("STORE_DB", "data/store.sqlite3"))
    return build_api(SqliteArtifacts(Database(path)))
