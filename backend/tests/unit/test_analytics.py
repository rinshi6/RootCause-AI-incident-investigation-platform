import json
from pathlib import Path

from rootcause.api.routers.analytics import read_evaluations
from rootcause.api.schema import openapi_json

ROOT = Path(__file__).parents[3]


def test_dashboard_types_match_the_api() -> None:
    """If this fails: `uv run python -m rootcause.api.schema > frontend/openapi.json`."""
    assert (ROOT / "frontend" / "openapi.json").read_text("utf-8") == openapi_json()


def test_every_stored_evaluation_can_be_shown() -> None:
    found = read_evaluations(ROOT / "experiments")
    files = [path.stem for path in (ROOT / "experiments").glob("*.json")]
    assert len(found.models) == sum(name.startswith("model-") for name in files)
    assert len(found.retrieval) == sum(name.startswith("retrieval-") for name in files)
    assert {run.split for run in found.statistics} == {"development", "validation"}
    assert found.models == sorted(found.models, key=lambda run: run.ran_at, reverse=True)
    # Results of single cases would tell which incidents belong to an evaluation.
    assert "inc_" not in found.model_dump_json()


def test_damaged_files_are_skipped(tmp_path: Path) -> None:
    (tmp_path / "model-x-validation-20261225-100000.json").write_text("{")
    (tmp_path / "retrieval-validation-20261225-100000.json").write_text(json.dumps({"k": 5}))
    (tmp_path / "statistics-x-canonical.json").write_text("[]")
    found = read_evaluations(tmp_path)
    assert (found.statistics, found.models, found.retrieval) == ([], [], [])
