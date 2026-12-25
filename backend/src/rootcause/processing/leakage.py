"""Try to guess the root cause from data that must not contain it."""

from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import StratifiedGroupKFold

from rootcause.processing.canonical import MIN_LEAD_S

# Chance is 0.20. With 125 cases, luck alone exceeds 0.30 in fewer than 1 in 100 runs
# if cases are independent. Repetitions are not, so read a value near the limit with care.
SERVICE_LIMIT = 0.30


def innocent_features(directory: Path, case_ids: list[str]) -> pd.DataFrame:
    """File size, missing values, and the first seconds, when no case has a fault yet."""
    rows = []
    for case_id in case_ids:
        path = directory / f"{case_id}.parquet"
        window = pd.read_parquet(path).set_index("time")
        before = window.iloc[:MIN_LEAD_S]
        rows.append(
            {"file_size": path.stat().st_size}
            | window.isna().sum().add_prefix("missing_").to_dict()
            | before.median().add_prefix("median_").to_dict()
            | before.std().add_prefix("std_").to_dict()
        )
    return pd.DataFrame(rows).fillna(-1.0)


def grouped_accuracy(features: pd.DataFrame, target: pd.Series, groups: pd.Series) -> float:
    """Cross-validated accuracy where no group is in both training and test folds."""
    x, y, scores = features.to_numpy(), target.to_numpy(), []
    for seed in range(3):
        folds = StratifiedGroupKFold(5, shuffle=True, random_state=seed)
        for train, test in folds.split(x, y, groups):
            model = RandomForestClassifier(100, random_state=seed, n_jobs=2).fit(x[train], y[train])
            scores.append(model.score(x[test], y[test]))
    return float(np.mean(scores))


def check(directory: Path, labels: pd.DataFrame) -> dict[str, float]:
    """Accuracy per label. Only `root_cause_service` has to stay near chance."""
    features = innocent_features(directory, list(labels["case_id"]))
    pairs = labels["root_cause_service"] + "_" + labels["fault_type"]
    return {
        name: grouped_accuracy(features, labels[name], pairs)
        for name in ("root_cause_service", "fault_type")
    }
