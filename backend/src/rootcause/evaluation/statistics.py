"""Compare the statistical methods on labelled cases.

Limits and thresholds are learned from development cases only. Test cases are loaded only by
`rootcause.evaluation.final`, which scores them once.
"""

import hashlib
import os
import subprocess
from collections.abc import Collection, Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Literal

import pandas as pd

from rootcause.anomaly.analysis import ALARM_THRESHOLD, analyze, find_onset
from rootcause.anomaly.detectors import (
    ChangePoint,
    Detector,
    InterquartileRange,
    IsolationForestDetector,
    RollingZScore,
    StaticThreshold,
    SustainedShift,
    SymptomCorrelation,
    ZScore,
    rank_services,
)
from rootcause.evaluation.baro import Baro
from rootcause.evaluation.scoring import (
    accuracy_at,
    best_threshold,
    grouped_interval,
    mean_reciprocal_rank,
    paired_p_value,
    precision_recall_f1,
    rank_of,
)
from rootcause.ingestion.re1 import read_cases
from rootcause.processing.canonical import MAX_FILL_S, rename_columns
from rootcause.processing.systems import ONLINE_BOUTIQUE

Windows = Literal["canonical", "full"]
SEGMENT_S = 90  # twice this fits before the earliest fault


@dataclass(frozen=True)
class Case:
    case_id: str
    split: str
    service: str
    fault: str
    onset: int  # position of the first faulty second
    frame: pd.DataFrame


def load_cases(
    data_dir: Path,
    dataset: str,
    windows: Windows = "canonical",
    splits: Collection[str] = ("development", "validation"),
) -> list[Case]:
    """`full` uses the raw length, for the ablation."""
    labels = pd.read_parquet(data_dir / "eval" / dataset / "labels.parquet")
    labels = labels[labels["split"].isin(splits)]
    processed = data_dir / "processed" / dataset

    rows: list[Any] = list(labels.itertuples())

    def case(row: Any, onset: int, frame: pd.DataFrame) -> Case:
        return Case(row.case_id, row.split, row.root_cause_service, row.fault_type, onset, frame)

    if windows == "canonical":
        return [
            case(
                row,
                int(row.onset_offset_s),
                pd.read_parquet(processed / f"{row.case_id}.parquet").set_index("time"),
            )
            for row in rows
        ]

    by_source = {row.source: row for row in rows}
    cases = []
    for raw in read_cases(data_dir / "raw" / "RE1-OB.zip"):
        if raw.source not in by_source:
            continue
        by_time = raw.frame.drop_duplicates("time", keep="last").set_index("time").sort_index()
        frame = rename_columns(by_time)[list(ONLINE_BOUTIQUE.columns)].ffill(limit=MAX_FILL_S)
        cases.append(case(by_source[raw.source], int((frame.index < raw.onset).sum()), frame))
    return cases


def learn_limits(cases: Iterable[Case]) -> dict[str, float]:
    """The level that a metric stays under for 99.9% of normal seconds."""
    normal = pd.concat([case.frame.iloc[: case.onset] for case in cases])
    return {str(name): float(value) for name, value in normal.quantile(0.999).items()}


def _detectors(limits: Mapping[str, float]) -> list[Detector]:
    return [
        StaticThreshold(limits),
        ZScore(),
        RollingZScore(),
        InterquartileRange(),
        IsolationForestDetector(),
        ChangePoint(),
        SymptomCorrelation(),
        Baro(),
        SustainedShift(),
    ]


@dataclass(frozen=True)
class MethodResult:
    rank_given: int | None
    rank_detected: int | None
    normal_score: float  # highest score in a normal segment
    faulty_score: float  # and in a faulty one, with the same baseline


@dataclass(frozen=True)
class CaseResult:
    onset: int
    normal_score: float  # of the complete analysis, before anything went wrong
    faulty_score: float
    methods: dict[str, MethodResult]


def score_case(
    case: Case, limits: Mapping[str, float], leave_out: Collection[str] = ()
) -> CaseResult:
    """Everything we measure on one case. Runs in its own process."""
    frame = case.frame
    found = find_onset(frame, SustainedShift())
    baseline = frame.iloc[:SEGMENT_S]

    def rank(detector: Detector, onset: int) -> int | None:
        scores = detector.score(frame.iloc[:onset], frame.iloc[onset:])
        return rank_of(case.service, list(rank_services(scores).index))

    def alarm(detector: Detector, start: int) -> float:
        return float(detector.score(baseline, frame.iloc[start : start + SEGMENT_S]).max())

    return CaseResult(
        onset=found,
        normal_score=float(analyze(frame.iloc[: case.onset]).services.iloc[0]),
        faulty_score=float(analyze(frame).services.iloc[0]),
        methods={
            detector.name: MethodResult(
                rank_given=rank(detector, case.onset),
                rank_detected=rank(detector, found),
                normal_score=alarm(detector, SEGMENT_S),
                faulty_score=alarm(detector, case.onset),
            )
            for detector in _detectors(limits)
            if detector.name not in leave_out
        },
    )


def _ranking_summary(ranks: Sequence[int | None], cases: Sequence[Case]) -> dict[str, Any]:
    hits = [rank == 1 for rank in ranks]
    by_fault: dict[str, list[bool]] = {}
    for case, hit in zip(cases, hits, strict=True):
        by_fault.setdefault(case.fault, []).append(hit)
    return {
        "ac1": accuracy_at(1, ranks),
        "ac1_interval": grouped_interval(hits, [f"{c.service}_{c.fault}" for c in cases]),
        "ac3": accuracy_at(3, ranks),
        "ac5": accuracy_at(5, ranks),
        "mrr": mean_reciprocal_rank(ranks),
        "ac1_by_fault": {f: sum(by_fault[f]) / len(by_fault[f]) for f in sorted(by_fault)},
        "ranks": {case.case_id: rank for case, rank in zip(cases, ranks, strict=True)},
    }


def _alarm_summary(
    results: Sequence[CaseResult] | Sequence[MethodResult], threshold: float
) -> dict[str, float]:
    precision, recall, f1 = precision_recall_f1(
        [result.faulty_score for result in results],
        [result.normal_score for result in results],
        threshold,
    )
    return {"threshold": threshold, "precision": precision, "recall": recall, "f1": f1}


def _onset_summary(cases: Sequence[Case], found: Sequence[int]) -> dict[str, float]:
    errors = pd.Series(found) - pd.Series([case.onset for case in cases])
    return {
        "median_error_s": float(errors.median()),
        "within_30_s": float((errors.abs() <= 30).mean()),
        "more_than_10_s_early": float((errors < -10).mean()),
    }


def evaluate(
    cases: Sequence[Case],
    reference: str = "sustained_shift",
    processes: int = 3,
    splits: Collection[str] = ("development", "validation"),
    leave_out: Collection[str] = (),
) -> dict[str, Any]:
    """`cases` must contain development cases too, because the thresholds come from them."""
    limits = learn_limits(case for case in cases if case.split == "development")
    # NumPy's OpenBLAS reserves memory for every core: 900 MB instead of 150 MB per process here,
    # which once used up all memory. The processes read this when they import NumPy.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    with ProcessPoolExecutor(processes) as pool:
        results = list(
            pool.map(partial(score_case, limits=limits, leave_out=leave_out), cases, chunksize=5)
        )

    def own(split: str) -> list[tuple[Case, CaseResult]]:
        pairs = zip(cases, results, strict=True)
        return [(case, result) for case, result in pairs if case.split == split]

    summary = {}
    development = [result for _, result in own("development")]
    for split in splits:
        selected = [case for case, _ in own(split)]
        found = [result for _, result in own(split)]
        methods: dict[str, Any] = {}
        for name in found[0].methods:
            mine = [result.methods[name] for result in found]
            tuning = [result.methods[name] for result in development]
            threshold = best_threshold(
                [result.faulty_score for result in tuning],
                [result.normal_score for result in tuning],
            )
            methods[name] = {
                "onset_given": _ranking_summary([m.rank_given for m in mine], selected),
                "onset_detected": _ranking_summary([m.rank_detected for m in mine], selected),
                "alarm": _alarm_summary(mine, threshold),
            }
        pairs = [f"{case.service}_{case.fault}" for case in selected]
        for mode in ("onset_given", "onset_detected"):
            best = [rank == 1 for rank in methods[reference][mode]["ranks"].values()]
            for method in methods.values():
                hits = [rank == 1 for rank in method[mode]["ranks"].values()]
                method[mode][f"p_value_vs_{reference}"] = paired_p_value(hits, best, pairs)
        summary[split] = {
            "cases": len(selected),
            "methods": methods,
            "onset": _onset_summary(selected, [result.onset for result in found]),
            "product_alarm": _alarm_summary(found, ALARM_THRESHOLD),
        }
    return summary


def code_sha256(*parts: str) -> str:
    """Fingerprint of our own code, or of some packages and modules in it."""
    root = Path(__file__).parents[1]
    files = {
        path
        for part in parts
        for path in ([root / part] if part.endswith(".py") else (root / part).rglob("*.py"))
    }
    code = hashlib.sha256()
    for path in sorted(files):
        code.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return code.hexdigest()


def provenance(data_dir: Path, dataset: str) -> dict[str, Any]:
    """What is needed to repeat the run."""
    manifest = (data_dir / "processed" / dataset / "manifest.json").read_bytes()

    def git(*arguments: str) -> str:
        command = ["git", *arguments]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603

    return {
        "dataset": dataset,
        "code_sha256": code_sha256(""),
        "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
        "git_commit": git("rev-parse", "HEAD"),
        "uncommitted_changes": bool(git("status", "--porcelain", "--", "backend", "uv.lock")),
    }
