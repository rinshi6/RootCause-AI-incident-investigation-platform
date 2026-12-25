"""Verified download of the RCAEval archives from Zenodo."""

import hashlib
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ZENODO = "https://zenodo.org/api/records/14590730/files"
_CHUNK = 1 << 20


class ChecksumError(Exception):
    """The file is not the one the authors published."""


@dataclass(frozen=True)
class Archive:
    name: str
    size: int
    md5: str


# Sizes and checksums as published in the Zenodo record on 2026-12-24.
ARCHIVES = {
    "re1-ob": Archive("RE1-OB.zip", 30_966_778, "47cce26ed24140e8974e68f9db2a5e9c"),
    "re1-ss": Archive("RE1-SS.zip", 79_089_075, "d2b15cbd3bb3cf6ec5f3cc65f7fac225"),
    "re1-tt": Archive("RE1-TT.zip", 279_663_965, "48a26925ce47fd4bcfbedbae4f31475b"),
    "re2-ob": Archive("RE2-OB.zip", 1_191_025_569, "b9e23f8842c404b396ffd2becff15de4"),
    "re2-ss": Archive("RE2-SS.zip", 245_629_018, "bd747a8fc7c5be00c613e13fbf9dd74b"),
    "re2-tt": Archive("RE2-TT.zip", 2_801_345_134, "a7fbcd1ada406067dcc50771ae398408"),
    "re3-ob": Archive("RE3-OB.zip", 190_838_064, "96947589084348f9d12cba370313458e"),
    "re3-ss": Archive("RE3-SS.zip", 101_485_651, "467964eddb2a4fef4d6486c4679e749b"),
    "re3-tt": Archive("RE3-TT.zip", 241_715_689, "ae1eb5906fb4d13a16a6a5e58faaf30b"),
}


def verify(path: Path, archive: Archive) -> None:
    """Raise unless the file matches the published size and MD5."""
    if (size := path.stat().st_size) != archive.size:
        raise ChecksumError(f"{path}: expected {archive.size} bytes, found {size}")
    # MD5 is what Zenodo publishes. It detects damage, not a determined attacker.
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()
    if digest != archive.md5:
        raise ChecksumError(f"{path}: expected MD5 {archive.md5}, found {digest}")


def fetch(archive: Archive, directory: Path, base_url: str = ZENODO) -> Path:
    """Return the verified archive, downloading it only if it is missing."""
    target = directory / archive.name
    if target.exists():
        verify(target, archive)
        return target

    directory.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    try:
        url = f"{base_url}/{archive.name}/content"
        with (
            urllib.request.urlopen(url, timeout=60) as response,  # noqa: S310 - fixed https host
            partial.open("wb") as file,
        ):
            while chunk := response.read(_CHUNK):
                file.write(chunk)
        verify(partial, archive)
        # The final name appears only after verification, so an interrupted
        # download can never be mistaken for a good file.
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return target
