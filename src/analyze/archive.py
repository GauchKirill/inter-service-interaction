import stat
import zlib
from io import BytesIO
from pathlib import PureWindowsPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from analyze.domain import Check, Status, Verdict

MAX_ENTRIES = 1000
MAX_UNPACKED = 50 * 1024 * 1024


def _unsafe(entry: ZipInfo) -> bool:
    path = PureWindowsPath(entry.filename)
    return bool(path.anchor) or ".." in path.parts or stat.S_ISLNK(entry.external_attr >> 16)


class ZipCheck:
    def __init__(self, source: Check) -> None:
        self.source = source

    def check(self, filename: str, content: bytes) -> Verdict:
        try:
            with ZipFile(BytesIO(content)) as archive:
                return self._inspect(archive)
        except (BadZipFile, OSError, ValueError, EOFError, zlib.error, NotImplementedError):
            return Verdict(Status.FAILED, "Повреждённый или неподдерживаемый ZIP")

    def _inspect(self, archive: ZipFile) -> Verdict:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES or sum(e.file_size for e in entries) > MAX_UNPACKED:
            return Verdict(Status.FAILED, "ZIP превышает 1000 записей или 50 МиБ после распаковки")

        sources = 0
        for entry in entries:
            if _unsafe(entry):
                return Verdict(Status.FAILED, "ZIP содержит небезопасный путь или ссылку")
            if entry.flag_bits & 1 or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                return Verdict(
                    Status.FAILED, "ZIP зашифрован или использует неподдерживаемое сжатие"
                )
            if entry.is_dir():
                continue
            # Читаем до конца, чтобы zipfile проверил CRC даже после первого найденного исходника.
            data = archive.read(entry)
            if len(data) != entry.file_size:
                return Verdict(Status.FAILED, "Неверный размер записи ZIP")
            if self.source.check(entry.filename, data).status == Status.PASSED:
                sources += 1

        if not sources:
            return Verdict(Status.FAILED, "В ZIP нет непустых исходников поддерживаемых языков")
        return Verdict(Status.PASSED, f"Непустых исходников в ZIP — {sources}")
