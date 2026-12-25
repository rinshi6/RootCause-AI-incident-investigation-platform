import hashlib
from pathlib import Path

import pytest

from rootcause.ingestion.archives import Archive, ChecksumError, fetch

CONTENT = b"telemetry"
GOOD = Archive("a.zip", len(CONTENT), hashlib.md5(CONTENT, usedforsecurity=False).hexdigest())


@pytest.fixture
def server(tmp_path: Path) -> str:
    """A file:// address with the same layout as Zenodo, so no network is needed."""
    (tmp_path / "remote" / "a.zip").mkdir(parents=True)
    (tmp_path / "remote" / "a.zip" / "content").write_bytes(CONTENT)
    return (tmp_path / "remote").as_uri()


def test_verified_download_is_kept(server: str, tmp_path: Path) -> None:
    path = fetch(GOOD, tmp_path / "raw", server)
    assert path.read_bytes() == CONTENT


@pytest.mark.parametrize("bad", [Archive("a.zip", 9, "0" * 32), Archive("a.zip", 8, GOOD.md5)])
def test_corrupted_download_is_rejected_and_removed(
    bad: Archive, server: str, tmp_path: Path
) -> None:
    with pytest.raises(ChecksumError):
        fetch(bad, tmp_path / "raw", server)
    assert list((tmp_path / "raw").iterdir()) == []


def test_corrupted_existing_file_is_reported_and_not_replaced(server: str, tmp_path: Path) -> None:
    (tmp_path / "a.zip").write_bytes(b"tampered!")
    with pytest.raises(ChecksumError):
        fetch(GOOD, tmp_path, server)
    assert (tmp_path / "a.zip").read_bytes() == b"tampered!"
