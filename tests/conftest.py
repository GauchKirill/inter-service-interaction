from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest


@pytest.fixture
def make_zip():
    def pack(entries: dict[str, bytes]) -> bytes:
        stream = BytesIO()
        with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
            for path, data in entries.items():
                archive.writestr(path, data)
        return stream.getvalue()

    return pack
