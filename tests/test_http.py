from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest

from common.client import Peer
from common.contracts import MAX_FILE, Report, Submission
from common.database import Database
from common.web import MAX_BODY
from gateway.application import SubmissionView, Summary
from gateway.main import build_api as gateway_api
from store.main import build_api as store_api
from store.persistence import SqliteArtifacts

pytestmark = pytest.mark.anyio
FORM = {"student_id": "student", "assignment_id": "dz"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def transport(app):
    return httpx.AsyncClient(base_url="http://test", transport=httpx.ASGITransport(app=app))


def mock(name, respond):
    return Peer(name, httpx.Client(base_url="http://test", transport=httpx.MockTransport(respond)))


@pytest.mark.parametrize(
    ("size", "code"), [(MAX_FILE, 201), (MAX_FILE + 1, 413), (MAX_BODY + 1, 413)]
)
async def test_upload_limits(tmp_path, size, code):
    repo = SqliteArtifacts(Database(tmp_path / "store.sqlite3"))
    async with transport(store_api(repo)) as client:
        result = await client.post("/artifacts", data=FORM, files={"file": ("a.py", b"x" * size)})
        assert result.status_code == code, result.text
        assert len(repo.by_assignment("dz")) == (1 if code == 201 else 0)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("student_id", "  "),
        ("assignment_id", "a/b"),
        ("assignment_id", ".."),
        ("assignment_id", " "),
        ("student_id", "x" * 101),
    ],
)
async def test_invalid_metadata(tmp_path, field, value):
    app = store_api(SqliteArtifacts(Database(tmp_path / "store.sqlite3")))
    async with transport(app) as client:
        result = await client.post(
            "/artifacts", data=FORM | {field: value}, files={"file": ("a.py", b"x")}
        )
        assert result.status_code == 422


async def test_store_contract_and_sanitized_filename(tmp_path):
    app = store_api(SqliteArtifacts(Database(tmp_path / "store.sqlite3")))
    async with transport(app) as client:
        created = await client.post(
            "/artifacts", data=FORM, files={"file": ("../../dir/а.py", b"code")}
        )
        assert created.status_code == 201
        row = created.json()
        assert row["filename"] == "а.py"
        path = "/artifacts/" + row["submission_id"]
        assert (await client.get(path)).json() == row
        assert (await client.get("/assignments/dz/artifacts")).json() == [row]
        assert (await client.get(path + "/content")).content == b"code"
        assert (await client.get(f"/artifacts/{uuid4()}")).status_code == 404


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("timeout", 504),
        ("refused", 503),
        ("json", 502),
        ("wrong_id", 502),
        ("server", 503),
        ("missing", 502),
        ("store_timeout", 504),
    ],
)
async def test_failure_after_save_retains_receipt(fault, code):
    sid = str(uuid4())
    trace = "correlation-1"

    def store(request):
        assert request.headers["X-Request-ID"] == trace
        assert request.headers["Idempotency-Key"] == "key"
        return httpx.Response(
            201,
            json={
                **FORM,
                "filename": "a.py",
                "size": 1,
                "submission_id": sid,
                "submitted_at": datetime.now(UTC).isoformat(),
            },
        )

    def analyze(request):
        assert request.method == "PUT" and request.url.path == "/reports/" + sid
        assert request.headers["X-Request-ID"] == trace
        match fault:
            case "timeout":
                raise httpx.ReadTimeout("timeout")
            case "refused":
                raise httpx.ConnectError("unavailable")
            case "server":
                return httpx.Response(500)
            case "store_timeout":
                return httpx.Response(504, json={"service": "Store", "detail": "Store timeout"})
            case "missing":
                return httpx.Response(404)
            case "wrong_id":
                return httpx.Response(
                    200,
                    json={
                        "submission_id": str(uuid4()),
                        "assignment_id": "dz",
                        "checked_at": datetime.now(UTC).isoformat(),
                        "status": "PASSED",
                        "success": True,
                        "details": "ok",
                    },
                )
            case _:
                return httpx.Response(200, content=b"{")

    app = gateway_api(mock("Store", store), mock("Analyze", analyze))
    async with transport(app) as client:
        response = await client.post(
            "/submissions",
            data=FORM,
            files={"file": ("a.py", b"x")},
            headers={"X-Request-ID": trace, "Idempotency-Key": "key"},
        )
        assert response.status_code == code
        assert response.json()["submission_id"] == sid
        assert response.json()["service"] == ("Store" if fault == "store_timeout" else "Analyze")
        assert response.headers["X-Request-ID"] == trace


async def test_store_failure_skips_analysis():
    def unavailable(request):
        raise httpx.ConnectError("Store down")

    def unexpected(request):
        pytest.fail("Нельзя анализировать несохранённую сдачу")

    app = gateway_api(mock("Store", unavailable), mock("Analyze", unexpected))
    async with transport(app) as client:
        result = await client.post("/submissions", data=FORM, files={"file": ("main.py", b"code")})
        assert result.status_code == 503
        assert "submission_id" not in result.json()
        assert result.json()["service"] == "Store"
        assert result.headers["x-request-id"]


async def test_swagger_examples_match_response_models():
    def unused(request):
        pytest.fail("Просмотр документации не обращается к сервисам")

    app = gateway_api(mock("Store", unused), mock("Analyze", unused))
    paths = app.openapi()["paths"]
    post = paths["/submissions"]["post"]
    assert "multipart/form-data" in post["requestBody"]["content"]
    examples = post["responses"]["201"]["content"]["application/json"]["examples"]
    for example in examples.values():
        view = SubmissionView.model_validate(example["value"])
        assert view.success == view.report.success
    summary = paths["/assignments/{assignment_id}/reports"]["get"]["responses"]["200"]
    Summary.model_validate(summary["content"]["application/json"]["example"])
    assert post["responses"]["503"]["content"]["application/json"]["example"]["detail"]


@pytest.mark.parametrize("issue", ["payload", "receipt", "report", "flag", "assignment"])
async def test_unexpected_data_is_not_a_result(issue):
    sid = uuid4()
    receipt = Submission(
        **FORM, submission_id=sid, submitted_at=datetime.now(UTC), filename="a.py", size=1
    )
    report = Report(
        submission_id=sid,
        assignment_id="dz",
        checked_at=datetime.now(UTC),
        status="PASSED",
        success=True,
        details="ok",
    )

    def store(request):
        if request.url.path.endswith("/content"):
            return httpx.Response(200, content=b"wrong bytes")
        data = receipt.model_dump(mode="json")
        if issue == "assignment":
            return httpx.Response(200, json=[data | {"assignment_id": "other"}])
        if issue == "receipt":
            data["submission_id"] = str(uuid4())
        return httpx.Response(200, json=data)

    def analyze(request):
        data = report.model_dump(mode="json")
        if issue == "flag":
            data["success"] = False
        else:
            data["assignment_id"] = "other"
        return httpx.Response(200, json=data)

    path = "/assignments/dz/reports" if issue == "assignment" else f"/submissions/{sid}"
    if issue == "payload":
        path += "/artifact"
    app = gateway_api(mock("Store", store), mock("Analyze", analyze))
    async with transport(app) as client:
        assert (await client.get(path)).status_code == 502
