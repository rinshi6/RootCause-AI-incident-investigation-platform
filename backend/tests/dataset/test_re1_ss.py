"""The external test set converts and hides its labels. Its scores are not looked at here.

Get it with `uv run python -m rootcause.processing download re1-ss`.
"""

from pathlib import Path

import pandas as pd
import pytest

from rootcause.ingestion.archives import ARCHIVES
from rootcause.ingestion.re1 import read_cases
from rootcause.processing.build import build
from rootcause.processing.leakage import SERVICE_LIMIT, check
from rootcause.processing.manifest import verify
from rootcause.processing.systems import SOCK_SHOP

pytestmark = pytest.mark.dataset
ARCHIVE = Path("data/raw") / ARCHIVES["re1-ss"].name


def test_every_case_converts_and_hides_its_label(tmp_path: Path) -> None:
    if not ARCHIVE.exists():
        pytest.skip(f"{ARCHIVE} is missing")
    assert build("re1-ss", "md5", read_cases(ARCHIVE), tmp_path, SOCK_SHOP) == []
    processed = tmp_path / "processed" / "re1-ss"
    assert verify(processed) == 125
    labels = pd.read_parquet(tmp_path / "eval" / "re1-ss" / "labels.parquet")
    assert set(labels["split"]) == {"test"}
    assert labels.groupby(["root_cause_service", "fault_type"]).size().tolist() == [5] * 25
    assert check(processed, labels)["root_cause_service"] <= SERVICE_LIMIT
