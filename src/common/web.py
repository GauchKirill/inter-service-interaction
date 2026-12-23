import logging
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Annotated, Any
from urllib.parse import quote
from uuid import uuid4

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from common.contracts import MAX_FILE, Assignment, Problem, Student, Upload
from common.errors import Conflict, NotFound, ServiceFailure
from common.examples import example

request_id = ContextVar("request_id", default="")
logger = logging.getLogger("uvicorn.error")
MAX_BODY = MAX_FILE + 64 * 1024  # запас на поля и границы multipart
ERRORS = {
    404: "Ресурс не найден",
    409: "Ключ уже использован с другими данными",
    413: "Превышен лимит загрузки",
    502: "Некорректный ответ сервиса",
    503: "Сервис недоступен",
    504: "Истекло время ожидания",
}
FAILURE_STATUS = {"invalid": 502, "unavailable": 503, "timeout": 504}


def errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {
        code: {"model": Problem, "description": ERRORS[code], **example({"detail": ERRORS[code]})}
        for code in codes
    }


class RequestContext:
    """Ограничиваем тело до разбора формы, включая запросы без Content-Length."""

    def __init__(self, app: ASGIApp, service: str) -> None:
        self.app = app
        self.service = service

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        header = Headers(scope=scope).get("x-request-id", "")
        trace = header if re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", header) else str(uuid4())
        token = request_id.set(trace)
        size = 0

        async def limited() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_BODY:
                raise HTTPException(413, ERRORS[413])
            return message

        async def traced(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = trace
                headers["Cache-Control"] = "no-store"
                logger.info(
                    "%s %s %s %s %s",
                    self.service,
                    trace,
                    scope["method"],
                    scope["path"],
                    message["status"],
                )
            await send(message)

        try:
            await self.app(scope, limited, traced)
        finally:
            request_id.reset(token)


def make_app(service: str, close: Callable[[], None] | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if close:
                close()

    app = FastAPI(title=f"ФизBuild · {service}", version="1.0.0", lifespan=lifespan)
    app.add_middleware(RequestContext, service=service)

    @app.exception_handler(NotFound)
    async def missing(request: Request, exc: NotFound) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(Conflict)
    async def conflict(request: Request, exc: Conflict) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(ServiceFailure)
    async def downstream(request: Request, exc: ServiceFailure) -> JSONResponse:
        code = FAILURE_STATUS[exc.reason]
        detail = f"{ERRORS[code]} ({exc.service})."
        if exc.submission_id:
            detail += f" Сдача сохранена. Повторите PUT /submissions/{exc.submission_id}/report."
        problem = Problem(detail=detail, service=exc.service, submission_id=exc.submission_id)
        return JSONResponse(problem.model_dump(mode="json", exclude_none=True), status_code=code)

    @app.get("/health", summary="Проверить работу процесса")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": service}

    return app


def receive_upload(
    student_id: Annotated[Student, Form(examples=["Иван Петров"])],
    assignment_id: Annotated[Assignment, Form(examples=["lab-1"])],
    file: Annotated[UploadFile, File(description="Исходник или ZIP до 10 МиБ")],
    key: Annotated[str | None, Header(alias="Idempotency-Key", pattern=r"^[!-~]{1,128}$")] = None,
) -> Upload:
    filename = (file.filename or "").replace("\\", "/").split("/")[-1]
    if not filename or len(filename) > 255 or filename in {".", ".."} or not filename.isprintable():
        raise HTTPException(422, "Укажите корректное имя файла")
    content = file.file.read(MAX_FILE + 1)
    if len(content) > MAX_FILE:
        raise HTTPException(413, ERRORS[413])
    return Upload(student_id, assignment_id, filename, content, key)


UploadForm = Annotated[Upload, Depends(receive_upload)]
BINARY = "application/octet-stream"
DOWNLOAD: dict[int | str, dict[str, Any]] = {
    200: {"content": {BINARY: {"schema": {"type": "string", "format": "binary"}}}}
}


def download(filename: str, content: bytes) -> Response:
    return Response(
        content,
        media_type=BINARY,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}"},
    )
