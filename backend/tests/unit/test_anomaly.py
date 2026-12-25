import numpy as np
import pandas as pd
import pytest

from rootcause.anomaly.analysis import analyze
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
from rootcause.processing.canonical import SYNTHETIC_START
from rootcause.processing.systems import ONLINE_BOUTIQUE

ONSET = 240
VICTIM = "cartservice"
DETECTORS: list[Detector] = [
    StaticThreshold({column: 110.0 for column in ONLINE_BOUTIQUE.columns}),
    ZScore(),
    RollingZScore(),
    InterquartileRange(),
    IsolationForestDetector(),
    ChangePoint(),
    Baro(),
    SustainedShift(),
]


def normal_frame(seconds: int = 480) -> pd.DataFrame:
    """Every metric is 100, give or take 2."""
    values = np.random.default_rng(0).normal(100, 2, (seconds, len(ONLINE_BOUTIQUE.columns)))
    index = pd.RangeIndex(SYNTHETIC_START, SYNTHETIC_START + seconds)
    return pd.DataFrame(values, index=index, columns=list(ONLINE_BOUTIQUE.columns))


def faulty_frame(metrics: tuple[str, ...] = ("cpu", "mem", "latency")) -> pd.DataFrame:
    frame = normal_frame()
    for metric in metrics:
        frame.loc[SYNTHETIC_START + ONSET :, f"{VICTIM}_{metric}"] *= 4
    return frame


@pytest.mark.parametrize("detector", DETECTORS, ids=lambda detector: detector.name)
def test_detector_finds_an_obvious_fault(detector: Detector) -> None:
    frame = faulty_frame()
    scores = detector.score(frame.iloc[:ONSET], frame.iloc[ONSET:])
    assert rank_services(scores).index[0] == VICTIM


def test_correlation_finds_a_metric_that_leads_the_symptom() -> None:
    frame = normal_frame()
    wave = 50 * np.sin(np.arange(len(frame) + 10) / 15)
    frame["cartservice_cpu"] += wave[10:]
    frame["frontend_latency"] += wave[:-10]  # the same, 10 s later
    scores = SymptomCorrelation().score(frame.iloc[:ONSET], frame.iloc[ONSET:])
    assert scores.idxmax() == "cartservice_cpu"
    assert "frontend_latency" not in scores


@pytest.mark.parametrize(
    "detector",
    [ZScore(), RollingZScore(), InterquartileRange(), ChangePoint(), SustainedShift(), Baro()],
    ids=lambda detector: detector.name,
)
def test_rounding_noise_is_not_an_anomaly(detector: Detector) -> None:
    frame = faulty_frame()
    noise = np.random.default_rng(1).choice([0.0, 1e-17], len(frame))
    frame["adservice_cpu"] = 0.05 + noise
    frame["adservice_mem"] = noise  # around zero, where "relative" has no meaning
    scores = detector.score(frame.iloc[:ONSET], frame.iloc[ONSET:])
    assert rank_services(scores).index[0] == VICTIM


def test_scores_match_hand_calculation() -> None:
    before = pd.DataFrame({"a_cpu": [1.0, 2.0, 3.0, 4.0, 5.0]})  # median 3, quartiles 2 and 4
    after = pd.DataFrame({"a_cpu": [3.0, 9.0, 13.0]})
    assert InterquartileRange().score(before, after)["a_cpu"] == 5.0  # (13 - 3) / 2
    assert SustainedShift().score(before, after)["a_cpu"] == 3.0  # median of 0, 3 and 5
    assert Baro().score(before, after)["a_cpu"] == 5.0
    assert ZScore().score(before, after)["a_cpu"] == pytest.approx(10 / 2.5**0.5)
    assert StaticThreshold({"a_cpu": 5.0}).score(before, after)["a_cpu"] == 2.6


def test_one_spike_counts_only_where_the_largest_value_counts() -> None:
    frame = normal_frame()
    frame.loc[frame.index[ONSET + 20], "adservice_cpu"] = 1000.0
    before, after = frame.iloc[:ONSET], frame.iloc[ONSET:]
    assert InterquartileRange().score(before, after)["adservice_cpu"] > 100
    assert SustainedShift().score(before, after)["adservice_cpu"] < 1


def test_analysis_explains_a_fault_in_a_single_metric() -> None:
    result = analyze(faulty_frame(("cpu",)))
    assert result.abstain_reason is None
    assert result.onset == SYNTHETIC_START + ONSET
    assert result.services.index[0] == VICTIM
    (anomaly,) = result.anomalies
    assert (anomaly.service, anomaly.metric) == (VICTIM, "cpu")
    assert anomaly.baseline == pytest.approx(100, abs=1)
    assert anomaly.observed == pytest.approx(400, abs=4)
    assert anomaly.first_seen == SYNTHETIC_START + ONSET


def test_analysis_survives_missing_metrics() -> None:
    frame = faulty_frame()
    frame["adservice_load"] = np.nan
    frame.loc[SYNTHETIC_START + 100 : SYNTHETIC_START + 300, "adservice_cpu"] = np.nan
    result = analyze(frame)
    assert result.services.index[0] == VICTIM
    assert result.onset == SYNTHETIC_START + ONSET


@pytest.mark.parametrize(
    ("frame", "reason"),
    [
        (normal_frame(), "no_anomaly_found"),
        (faulty_frame().iloc[:149], "not_enough_data"),
        (normal_frame() * np.nan, "no_anomaly_found"),
    ],
)
def test_analysis_abstains(frame: pd.DataFrame, reason: str) -> None:
    result = analyze(frame)
    assert (result.abstain_reason, result.onset, result.anomalies) == (reason, None, ())
