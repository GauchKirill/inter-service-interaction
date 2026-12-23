"""Запуск и остановка настоящих Uvicorn без внешних сервисов и постоянных БД."""

import os
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[1]


class Cluster:
    def __init__(self, directory: Path):
        self.processes = {}
        self.ports = {}
        with ExitStack() as stack:
            for name in ("store", "analyze", "gateway"):
                sock = stack.enter_context(socket.socket())
                sock.bind(("127.0.0.1", 0))
                self.ports[name] = sock.getsockname()[1]

        self.env = {
            **os.environ,
            "STORE_URL": self.url("store"),
            "ANALYZE_URL": self.url("analyze"),
            "STORE_DB": str(directory / "store.sqlite3"),
            "ANALYZE_DB": str(directory / "analyze.sqlite3"),
        }

    def url(self, name):
        return f"http://127.0.0.1:{self.ports[name]}"

    def start(self, name):
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "--app-dir",
                "src",
                "--factory",
                f"{name}.main:create_app",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.ports[name]),
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
            env=self.env,
        )
        self.processes[name] = process
        deadline = time.monotonic() + 15
        with httpx.Client(trust_env=False, timeout=1) as client:
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    pytest.fail(f"Процесс {name} завершился при запуске")
                try:
                    if client.get(self.url(name) + "/health").status_code == 200:
                        return
                except httpx.TransportError:
                    pass
                time.sleep(0.05)
        pytest.fail(f"Нет ответа от {name}")

    def stop(self, name):
        process = self.processes.pop(name)
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@pytest.fixture
def cluster(tmp_path):
    services = Cluster(tmp_path)
    try:
        for name in services.ports:
            services.start(name)
        yield services
    finally:
        for name in list(services.processes):
            services.stop(name)


@pytest.fixture
def client(cluster):
    with httpx.Client(base_url=cluster.url("gateway"), trust_env=False, timeout=10) as http:
        yield http


def submit(client, content=b"print(42)", filename="main.py", assignment="lab-1", key=None):
    headers = {"X-Request-ID": "demo-e2e"}
    if key:
        headers["Idempotency-Key"] = key
    return client.post(
        "/submissions",
        data={"student_id": "Иван Петров", "assignment_id": assignment},
        files={"file": (filename, content)},
        headers=headers,
    )


def test_full_flow(client, cluster, make_zip):
    for name in cluster.ports:
        assert client.get(cluster.url(name) + "/docs").status_code == 200
        spec = client.get(cluster.url(name) + "/openapi.json").json()
        assert "/health" in spec["paths"]
    assert client.get("/assignments/lab-1/reports").json()["total"] == 0
    archive = make_zip({"src/main.py": b"raise Exception('never run')", "readme.md": b"Hello"})
    created = submit(client, archive, "Ответ.zip", key="attempt-1")
    assert created.status_code == 201, created.text
    assert created.headers["X-Request-ID"] == "demo-e2e"
    submission = created.json()
    assert submission["status"] == "PASSED" and submission["success"] is True
    assert submission["student_id"] == "Иван Петров"
    assert submission["filename"] == "Ответ.zip"
    path = created.headers["Location"]
    assert client.get(path).json() == submission
    assert client.get(path + "/report").json() == submission["report"]
    assert client.get(path + "/artifact").content == archive
    assert submit(client, archive, "Ответ.zip", key="attempt-1").json() == submission
    assert submit(client, key="attempt-1").status_code == 409
    assert submit(client, b"", "empty.py").json()["success"] is False
    assert (
        submit(client, make_zip({"README.md": b"hello"}), "empty.zip").json()["status"] == "FAILED"
    )
    assert submit(client, b"broken", "bad.zip").json()["status"] == "FAILED"
    assert submit(client, assignment="lab-2").status_code == 201
    summary = client.get("/assignments/lab-1/reports").json()
    assert (summary["total"], summary["passed"], summary["failed"], summary["pending"]) == (
        4,
        1,
        3,
        0,
    )
    assert len({s["submission_id"] for s in summary["submissions"]}) == 4
    assert client.get(f"/submissions/{uuid4()}").status_code == 404
    assert client.get(f"/submissions/{uuid4()}/report").status_code == 404
    assert submit(client, assignment="bad/id").status_code == 422


def test_failures_recovery_and_restarts(client, cluster):
    cluster.stop("store")
    rejected = submit(client)
    assert rejected.status_code == 503 and rejected.json()["service"] == "Store"
    assert "submission_id" not in rejected.json()
    cluster.start("store")
    cluster.stop("analyze")
    saved = submit(client, key="recover")
    assert saved.status_code == 503 and saved.json()["service"] == "Analyze"
    path = "/submissions/" + saved.json()["submission_id"]
    assert client.get(path + "/artifact").content == b"print(42)"
    assert client.get("/assignments/lab-1/reports").status_code == 503

    cluster.start("analyze")
    assert client.get(path).json()["status"] == "PENDING"
    assert client.get(path + "/report").status_code == 404
    summary = client.get("/assignments/lab-1/reports").json()
    assert summary["pending"] == 1 and summary["submissions"][0]["success"] is None
    result = client.put(path + "/report").json()
    assert result["success"] is True
    assert client.put(path + "/report").json() == result
    cluster.stop("analyze")
    cluster.stop("store")
    cluster.start("analyze")
    assert client.get(path + "/report").json() == result
    cluster.start("store")
    assert submit(client, key="recover").json()["report"] == result
    summary = client.get("/assignments/lab-1/reports").json()
    assert summary["total"] == summary["passed"] == 1
