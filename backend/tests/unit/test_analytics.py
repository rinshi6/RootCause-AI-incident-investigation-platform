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
    assert len(found.models) == sum(name.startswith(("model-", "final-model-")) for name in files)
    assert len(found.retrieval) == sum(name.startswith("retrieval-") for name in files)
    assert {run.split for run in found.statistics} >= {"development", "validation"}
    assert found.models == sorted(found.models, key=lambda run: run.ran_at, reverse=True)
    # Results of single cases would tell which incidents belong to an evaluation.
    assert "inc_" not in found.model_dump_json()


def test_final_results_show_only_the_planned_comparison(tmp_path: Path) -> None:
    score = {"ac1": 0.5, "ac1_interval": [0.4, 0.6], "ac3": 0.8, "mrr": 0.6}
    detected = {"onset_detected": score | {"p_value_vs_sustained_shift": 0.01}}
    shared = {"split": "test", "dataset": "re1-ss", "ran_at": "2026-12-25T18:00:00+00:00"}
    methods = {"baro": detected, "iqr": detected, "sustained_shift": detected}
    statistics = shared | {"test": {"cases": 125, "methods": methods}}
    (tmp_path / "final-statistics-re1-ss.json").write_text(json.dumps(statistics))
    variant = score | {"p_value_vs_statistical": 0.2, "seconds": {"median": 8.0}, "cost_usd": "0.1"}
    results = {"statistical": variant, "llm_no_rag": variant}
    model = shared | {"model": "m", "cases": 125, "results": results}
    (tmp_path / "final-model-re1-ss.json").write_text(json.dumps(model))

    found = read_evaluations(tmp_path)
    [run] = found.statistics
    assert (run.dataset, run.split, run.cases) == ("re1-ss", "test", 125)
    assert {m.name: m.p_value for m in run.methods} == {
        "baro": 0.01,
        "iqr": None,
        "sustained_shift": None,
    }
    [scored] = found.models
    assert {v.name: v.p_value for v in scored.variants} == {"statistical": None, "llm_no_rag": 0.2}


def test_damaged_files_are_skipped(tmp_path: Path) -> None:
    (tmp_path / "model-x-validation-20261225-100000.json").write_text("{")
    (tmp_path / "retrieval-validation-20261225-100000.json").write_text(json.dumps({"k": 5}))
    (tmp_path / "statistics-x-canonical.json").write_text("[]")
    found = read_evaluations(tmp_path)
    assert (found.statistics, found.models, found.retrieval) == ([], [], [])
