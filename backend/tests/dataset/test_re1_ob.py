"""Acceptance tests on the real archive.

Get it with `uv run python -m rootcause.processing download re1-ob`.
"""

from pathlib import Path

import pandas as pd
import pytest

from rootcause.anomaly.analysis import analyze
from rootcause.evaluation.scoring import accuracy_at, rank_of
from rootcause.evaluation.statistics import load_cases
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


def test_statistics_find_the_service(data_dir: Path) -> None:
    """Bounds are below the measured results, so they catch damage, not small changes."""
    ranks: dict[str, list[int | None]] = {"development": [], "validation": []}
    innocent: list[int | None] = []
    false_alarms = 0
    for case in load_cases(data_dir, "re1-ob"):
        result = analyze(case.frame)
        answer = [] if result.abstain_reason else list(result.services.index)
        ranks[case.split].append(rank_of(case.service, answer))
        quiet = analyze(case.frame.iloc[: case.onset])
        false_alarms += quiet.abstain_reason is None
        innocent.append(rank_of(case.service, list(quiet.services.index)))
    assert accuracy_at(1, ranks["development"]) >= 0.80
    assert accuracy_at(1, ranks["validation"]) >= 0.65
    assert false_alarms <= 3
    # Before the fault there is nothing to find. Success here would mean a leak.
    assert accuracy_at(1, innocent) <= 0.25
