"""The complete statistical investigation: when did it start, and where?"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from rootcause.anomaly.detectors import SustainedShift, rank_services

CALIBRATION_S = 120  # assumed to be normal; a live system would use an earlier period
MIN_AFTER_S = 30
# Beyond this, further growth says nothing new about when the incident started.
_DISTANCE_CAP = 30.0
# On development cases, normal periods scored up to 10 and most faults 15 or more.
ALARM_THRESHOLD = 12.0
# A single metric is worth showing at three times its usual spread.
NOTABLE_SCORE = 3.0
MAX_SUSPECTS = 5


@dataclass(frozen=True)
class Anomaly:
    service: str
    metric: str
    score: float
    baseline: float
    observed: float
    first_seen: int | None  # index value of the first of several unusual seconds


@dataclass(frozen=True)
class Analysis:
    onset: int | None
    services: pd.Series  # score per service, highest first; may be empty
    anomalies: tuple[Anomaly, ...]
    abstain_reason: str | None


def find_onset(frame: pd.DataFrame, detector: SustainedShift) -> int:
    """Position of the best single step in the distance of the most unusual metric.

    An average over all metrics would hide a fault that shows in only one of them.

    There is always a best step, even in normal data. Whether it means anything is
    decided afterwards, by the scores.
    """
    distances = detector.distances(frame.iloc[:CALIBRATION_S], frame)
    signal = distances.clip(upper=_DISTANCE_CAP).max(axis="columns").fillna(0.0).to_numpy()
    n, left = len(signal), np.arange(1, len(signal))
    total = signal.cumsum()
    step = (total[-1] - total[:-1]) / (n - left) - total[:-1] / left
    gain = step**2 * left * (n - left)
    return int(gain[CALIBRATION_S - 1 : n - MIN_AFTER_S].argmax()) + CALIBRATION_S


def _first_seen(distances: pd.Series) -> int | None:
    """First second of the first 10 s stretch in which 8 seconds are unusual."""
    unusual = (distances > NOTABLE_SCORE).to_numpy(dtype=float)
    enough = np.flatnonzero(np.convolve(unusual, np.ones(10), "valid") >= 8)
    return int(distances.index[enough[0]]) if len(enough) else None


def analyze(frame: pd.DataFrame) -> Analysis:
    """`frame` has one row per second and one column per metric, up to the present."""
    if len(frame) < CALIBRATION_S + MIN_AFTER_S:
        return Analysis(None, pd.Series(dtype="float64"), (), "not_enough_data")
    detector = SustainedShift()
    position = find_onset(frame, detector)
    before, after = frame.iloc[:position], frame.iloc[position:]
    scores = detector.score(before, after).sort_values(ascending=False, kind="stable")
    services = rank_services(scores)
    if services.empty or services.iloc[0] < ALARM_THRESHOLD:
        return Analysis(None, services, (), "no_anomaly_found")

    distances = detector.distances(before, after)
    baseline, observed = before.median(), after.median()
    anomalies = []
    for column, score in scores[scores >= NOTABLE_SCORE].items():
        name = str(column)
        service, _, metric = name.partition("_")
        anomalies.append(
            Anomaly(
                service=service,
                metric=metric,
                score=float(score),
                baseline=float(baseline[name]),
                observed=float(observed[name]),
                first_seen=_first_seen(distances[name]),
            )
        )
    return Analysis(int(frame.index[position]), services, tuple(anomalies), None)
