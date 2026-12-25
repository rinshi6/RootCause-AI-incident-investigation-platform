"""Totals for the dashboard, and the stored results of the evaluation commands."""

import asyncio
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import structlog
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from rootcause.api.deps import AppSettings, Database, Viewer
from rootcause.investigation import overview

log = structlog.get_logger()
router = APIRouter(tags=["analytics"])
_STAMP = re.compile(r"(\d{8}-\d{6})$")
# The first model runs used these names, before there were several variants.
_OLD_NAMES = {"model": "llm_no_rag", "statistics": "statistical"}


class DayOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    day: date
    investigations: int
    cost_usd: Decimal


class AnalyticsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    incidents: dict[str, int] = Field(description="By status")
    investigations: dict[str, int] = Field(description="By status")
    median_seconds: float | None
    p95_seconds: float | None
    cost_usd: Decimal
    verdicts: dict[str, int] = Field(description="What people say about the results")
    suspects: dict[str, int] = Field(description="Incidents per most suspected service")
    days: list[DayOut] = Field(description="The last 14 days; days without work are missing")


class Score(BaseModel):
    """One method on one set of cases."""

    name: str
    ac1: float
    ac1_interval: tuple[float, float] = Field(description="95% interval")
    ac3: float
    mrr: float


class VariantScore(Score):
    cost_usd: Decimal
    median_seconds: float | None


class StatisticsRun(BaseModel):
    split: str
    cases: int
    methods: list[Score]


class ModelRun(BaseModel):
    split: str
    model: str
    cases: int
    ran_at: datetime
    variants: list[VariantScore]


class SearchScore(BaseModel):
    name: str
    ndcg: float
    ndcg_interval: tuple[float, float] = Field(description="95% interval")
    precision: float
    recall: float
    mrr: float


class RetrievalRun(BaseModel):
    split: str
    queries: int
    k: int
    ran_at: datetime
    methods: list[SearchScore]


class EvaluationsOut(BaseModel):
    statistics: list[StatisticsRun]
    models: list[ModelRun] = Field(description="Newest first")
    retrieval: list[RetrievalRun] = Field(description="Newest first")


def _ran_at(path: Path) -> datetime:
    found = _STAMP.search(path.stem)
    if found is None:
        raise ValueError("the name has no time")
    return datetime.strptime(found[1], "%Y%m%d-%H%M%S").replace(tzinfo=UTC)


def _statistics(content: dict[str, Any]) -> list[StatisticsRun]:
    return [
        StatisticsRun(
            split=split,
            cases=content[split]["cases"],
            methods=[
                Score.model_validate({"name": name} | method["onset_detected"])
                for name, method in content[split]["methods"].items()
            ],
        )
        for split in ("development", "validation")
    ]


def _model_run(path: Path, content: dict[str, Any]) -> ModelRun:
    results = content["results"]
    old = "model" in results
    if old:
        shared = {"cost_usd": results["cost_usd"], "seconds": results["seconds"]}
        results = {
            new: results[name] | (shared if name == "model" else {})
            for name, new in _OLD_NAMES.items()
        }
    return ModelRun(
        split=content["split"],
        model=content["model"],
        cases=content["results"]["cases"] if old else content["cases"],
        ran_at=_ran_at(path),
        variants=[
            VariantScore.model_validate(
                {"cost_usd": 0, "median_seconds": scores.get("seconds", {}).get("median")}
                | {key: value for key, value in scores.items() if key != "seconds"}
                | {"name": name}
            )
            for name, scores in results.items()
        ],
    )


def _retrieval_run(path: Path, content: dict[str, Any]) -> RetrievalRun:
    return RetrievalRun(
        split=content["split"],
        queries=content["queries"],
        k=content["k"],
        ran_at=_ran_at(path),
        methods=[
            SearchScore.model_validate({"name": name, "ndcg_interval": (0, 0)} | scores)
            for name, scores in content["results"].items()
        ],
    )


def read_evaluations(directory: Path) -> EvaluationsOut:
    """Only averages leave this function. The files also contain a result for every case."""
    found = EvaluationsOut(statistics=[], models=[], retrieval=[])
    for path in sorted(directory.glob("*.json")):
        try:
            content = json.loads(path.read_text("utf-8"))
            if path.stem.startswith("model-"):
                found.models.append(_model_run(path, content))
            elif path.stem.startswith("retrieval-"):
                found.retrieval.append(_retrieval_run(path, content))
            elif path.stem.endswith("-canonical"):
                found.statistics += _statistics(content)
        except (ValueError, KeyError, TypeError) as error:
            log.warning("evaluation_file_skipped", file=path.name, error_type=type(error).__name__)
    found.models.sort(key=lambda run: run.ran_at, reverse=True)
    found.retrieval.sort(key=lambda run: run.ran_at, reverse=True)
    return found


@router.get("/analytics")
async def get_analytics(_: Viewer, database: Database) -> AnalyticsOut:
    async with database() as session:
        return AnalyticsOut.model_validate(await overview.get_totals(session))


@router.get("/evaluations/results")
async def get_evaluations(_: Viewer, settings: AppSettings) -> EvaluationsOut:
    """Results of the evaluation commands, which run offline because they need the labels."""
    return await asyncio.to_thread(read_evaluations, settings.experiments_dir)
