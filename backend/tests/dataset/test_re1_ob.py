"""Acceptance tests on the real archive.

Get it with `uv run python -m rootcause.processing download re1-ob`.
"""

from pathlib import Path

import pandas as pd
import pytest

from rootcause.ingestion.archives import ARCHIVES
from rootcause.ingestion.re1 import RawCase, read_cases
from rootcause.processing.build import build
from rootcause.processing.leakage import SERVICE_LIMIT, check
from rootcause.processing.manifest import verify

pytestmark = pytest.mark.dataset
ARCHIVE = Path("data/raw") / ARCHIVES["re1-ob"].name


@pytest.fixture(scope="module")
def cases() -> list[RawCase]:
    if not ARCHIVE.exists():
        pytest.skip(f"{ARCHIVE} is missing")
    return list(read_cases(ARCHIVE))


@pytest.fixture(scope="module")
def data_dir(cases: list[RawCase], tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("data")
    assert build("re1-ob", "md5", cases, directory) == []
    return directory


def test_every_case_converts(data_dir: Path) -> None:
    assert verify(data_dir / "processed" / "re1-ob") == 125
    labels = pd.read_parquet(data_dir / "eval" / "re1-ob" / "labels.parquet")
    assert labels["case_id"].is_unique
    counts = labels["split"].value_counts().to_dict()
    assert counts == {"development": 50, "test": 50, "validation": 25}


def test_rebuilding_gives_identical_files(cases: list[RawCase], data_dir: Path) -> None:
    manifest = data_dir / "processed" / "re1-ob" / "manifest.json"
    before = manifest.read_bytes()
    build("re1-ob", "md5", cases, data_dir)
    assert manifest.read_bytes() == before


def test_service_cannot_be_guessed_from_innocent_data(data_dir: Path) -> None:
    labels = pd.read_parquet(data_dir / "eval" / "re1-ob" / "labels.parquet")
    accuracy = check(data_dir / "processed" / "re1-ob", labels)
    assert accuracy["root_cause_service"] <= SERVICE_LIMIT
