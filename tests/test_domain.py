import stat
from dataclasses import replace
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

import pytest

from analyze.archive import MAX_UNPACKED, ZipCheck
from analyze.domain import ReportFactory, SourceCheck, Status, Verdict
from store.domain import Artifact


@pytest.mark.parametrize(
    "extension", ["py", "c", "cpp", "cc", "cxx", "java", "kt", "go", "cs", "js", "ts", "rs"]
)
def test_sources(extension):
    assert SourceCheck().check(f"main.{extension.upper()}", b"source").status == Status.PASSED


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("main.py", b" \n\t"),
        ("main.py", b""),
        ("data.py", b"\x00abc"),
        ("README.md", b"not source"),
        ("Dockerfile", b"FROM python"),
    ],
)
def test_invalid_sources(name, body):
    assert SourceCheck().check(name, body).status == Status.FAILED


@pytest.mark.parametrize(
    ("entries", "status"),
    [
        ({}, Status.FAILED),
        ({"src/": b"", "readme.md": b"only docs"}, Status.FAILED),
        ({"src/a.py": b"  ", "src/b.cpp": b"int main() {}"}, Status.PASSED),
        ({"src/main.py": b" ", "main.js": b""}, Status.FAILED),
        ({"../main.py": b"code"}, Status.FAILED),
        ({"a.py": b"ok", "C:\\x\\a.py": b"bad"}, Status.FAILED),
        ({"/root.py": b"code"}, Status.FAILED),
    ],
)
def test_archive(make_zip, entries, status):
    result = ZipCheck(SourceCheck()).check("work.zip", make_zip(entries))
    assert result.status == status


def test_archive_limits(make_zip):
    checker = ZipCheck(SourceCheck())
    many = make_zip({f"f{i}.py": b"code" for i in range(1001)})
    assert checker.check("many.zip", many).status == Status.FAILED
    large = make_zip({"main.py": b"x" * (MAX_UNPACKED + 1)})
    assert checker.check("large.zip", large).status == Status.FAILED


def test_archive_rejects_links_and_checks_crc_after_first_source():
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("main.py", b"valid")
        archive.writestr("data", b"crc-check")
    damaged = stream.getvalue().replace(b"crc-check", b"corrupted")
    checker = ZipCheck(SourceCheck())
    assert checker.check("work.zip", damaged).status == Status.FAILED
    link = ZipInfo("link.py")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with ZipFile(stream, "a") as archive:
        archive.writestr(link, "main.py")
    assert checker.check("work.zip", stream.getvalue()).status == Status.FAILED


def test_factory_injection_and_result_invariants():
    class AlwaysFails:
        def check(self, filename: str, content: bytes) -> Verdict:
            return Verdict(Status.FAILED, "Учебное правило")

    factory = ReportFactory({".py": AlwaysFails()}, SourceCheck())
    report = factory.create(uuid4(), "dz", "main.PY", b"ok")
    assert not report.success and report.details == "Учебное правило"
    assert report.checked_at.utcoffset().total_seconds() == 0
    with pytest.raises(ValueError):
        Verdict(Status.PASSED, "  ")


def test_artifact_invariants():
    with pytest.raises(ValueError):
        Artifact.create("   ", "dz", "a.py", b"code")
    original = Artifact.create("student", "dz", "a.py", b"code")
    with pytest.raises(ValueError):
        replace(original, content=b"changed")
    with pytest.raises(ValueError):
        replace(original.receipt, size=-1)
