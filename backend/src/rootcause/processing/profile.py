"""Exploratory facts about the raw archive, quoted in docs/02-dataset-analysis.md."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from rootcause.ingestion.re1 import RawCase
from rootcause.processing.systems import ONLINE_BOUTIQUE, System


def profile(cases: Iterable[RawCase], system: System = ONLINE_BOUTIQUE) -> dict[str, Any]:
    rows: dict[str, Counter[int]] = defaultdict(Counter)
    dates: dict[str, set[str]] = defaultdict(set)
    metrics: dict[str, Counter[str]] = defaultdict(Counter)
    other_columns: Counter[str] = Counter()
    pairs: Counter[str] = Counter()
    duplicates, with_missing, constant = {}, [], []
    midpoint = 0

    for case in cases:
        frame, time = case.frame, case.frame["time"]
        pairs[f"{case.service}_{case.fault}"] += 1
        rows[case.fault][len(frame)] += 1
        dates[case.fault].add(datetime.fromtimestamp(case.onset, UTC).date().isoformat())
        midpoint += bool(abs((case.onset - time.min()) - (time.max() - case.onset)) <= 1)
        if repeated := int(time.duplicated().sum()):
            duplicates[case.source] = repeated
        if frame.isna().any(axis=None):
            with_missing.append(case.source)
        data = frame.drop(columns=["time", "time.1"], errors="ignore")
        constant.append(int((data.nunique() <= 1).sum()))
        for name in {column.partition("_")[2] for column in data.columns}:
            metrics[name][case.fault] += 1
        other_columns.update({c.partition("_")[0] for c in data.columns} - set(system.services))

    return {
        "cases": pairs.total(),
        "cases_per_pair": sorted(set(pairs.values())),
        "rows_by_fault": {fault: dict(count) for fault, count in rows.items()},
        "dates_by_fault": {fault: sorted(days) for fault, days in dates.items()},
        "cases_with_metric_by_fault": {name: dict(count) for name, count in metrics.items()},
        "onset_at_midpoint": midpoint,
        "duplicate_seconds": duplicates,
        "cases_with_missing_values": with_missing,
        "constant_columns_median": float(pd.Series(constant).median()),
        "cases_with_unlisted_prefix": dict(other_columns),
    }
