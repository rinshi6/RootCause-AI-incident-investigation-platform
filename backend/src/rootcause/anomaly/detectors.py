"""Eight ways to say how unusual a metric became. Higher scores mean more unusual.

Every detector gets the seconds `before` and `after` the suspected onset, one column per
metric, and returns one score per column. Columns it cannot judge are left out.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

SYMPTOM = "frontend_latency"  # what a user would notice first


class Detector(Protocol):
    @property
    def name(self) -> str: ...

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series: ...


def usable_spread(spread: pd.Series, center: pd.Series) -> pd.Series:
    """Drop spreads that are only rounding noise. Dividing by them gives absurd scores."""
    return spread.where(spread > 1e-9 * center.abs())


def _largest_deviation(after: pd.DataFrame, center: pd.Series, spread: pd.Series) -> pd.Series:
    return ((after - center).abs().max() / usable_spread(spread, center)).dropna()


@dataclass(frozen=True)
class StaticThreshold:
    """Compare with a fixed limit per metric, learned once from normal data."""

    limits: Mapping[str, float]
    name: str = "static_threshold"

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series:
        limits = pd.Series(self.limits, dtype="float64")
        return (after.max() / limits.where(limits > 0)).dropna()


@dataclass(frozen=True)
class ZScore:
    """Largest distance from the earlier mean, in standard deviations."""

    name: str = "z_score"

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series:
        return _largest_deviation(after, before.mean(), before.std())


@dataclass(frozen=True)
class InterquartileRange:
    """The same with median and quartiles, which a few earlier spikes cannot distort."""

    name: str = "iqr"

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series:
        spread = before.quantile(0.75) - before.quantile(0.25)
        return _largest_deviation(after, before.median(), spread)


@dataclass(frozen=True)
class SustainedShift:
    """Typical distance from the earlier median, for changes that last and matter.

    Two differences from `InterquartileRange`. The median distance replaces the largest
    one, so a single spike does not count. And the spread is at least `floor` times the
    median, so a tiny change in a very steady metric does not count either.
    """

    floor: float = 0.1
    name: str = "sustained_shift"

    def distances(self, before: pd.DataFrame, values: pd.DataFrame) -> pd.DataFrame:
        center = before.median()
        spread = before.quantile(0.75) - before.quantile(0.25)
        spread = spread.clip(lower=self.floor * center.abs())
        return (values - center).abs() / spread.where(spread > 0)

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series:
        return self.distances(before, after).median().dropna()


@dataclass(frozen=True)
class RollingZScore:
    """Largest distance from the mean of the preceding seconds: finds jumps, not drifts."""

    seconds: int = 60
    name: str = "rolling_z_score"

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series:
        everything = pd.concat([before, after])
        past = everything.rolling(self.seconds, min_periods=self.seconds // 2, closed="left")
        center, spread = past.mean(), past.std()
        # Same rule as `usable_spread`, for every second.
        distance = (everything - center).abs() / spread.where(spread > 1e-9 * center.abs())
        return distance.loc[after.index].max().dropna()


@dataclass(frozen=True)
class ChangePoint:
    """Size of the best single step in the whole series. Ignores the suspected onset."""

    margin: int = 10
    name: str = "change_point"

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series:
        everything = pd.concat([before, after]).dropna(axis="columns")
        values = everything.to_numpy()
        n = len(values)
        left = np.arange(1, n)[:, None]
        total = values.cumsum(axis=0)
        left_mean = total[:-1] / left
        right_mean = (total[-1] - total[:-1]) / (n - left)
        step = np.abs(right_mean - left_mean)
        # How much of the variation the split explains, for every split at once.
        gain = step**2 * left * (n - left) / n
        best = gain[self.margin - 1 : n - self.margin].argmax(axis=0) + self.margin - 1
        column = np.arange(values.shape[1])
        rest = ((values - values.mean(axis=0)) ** 2).sum(axis=0) - gain[best, column]
        noise = pd.Series(np.sqrt(np.maximum(rest, 0) / n), everything.columns)
        steps = pd.Series(step[best, column], everything.columns)
        return (steps / usable_spread(noise, everything.mean())).dropna()


@dataclass(frozen=True)
class IsolationForestDetector:
    """Look at all metrics of one service together. Gives one score per service."""

    trees: int = 50
    name: str = "isolation_forest"

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series:
        usable = before.columns[before.notna().all() & after.notna().all()]
        scores = {}
        for service, columns in pd.Series(usable).groupby(
            usable.str.partition("_").get_level_values(0)
        ):
            forest = IsolationForest(n_estimators=self.trees, random_state=0).fit(
                before[list(columns)].to_numpy()
            )
            scores[service] = float(np.mean(-forest.score_samples(after[list(columns)].to_numpy())))
        return pd.Series(scores, dtype="float64")


@dataclass(frozen=True)
class SymptomCorrelation:
    """Strongest correlation with user-facing latency, now or up to `max_lag` s later."""

    lags: tuple[int, ...] = field(default=(0, 5, 10, 20, 30))
    name: str = "correlation"

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series:
        everything = pd.concat([before, after])
        symptom = everything[SYMPTOM]
        others = everything.drop(columns=SYMPTOM)
        others = others.loc[:, others.nunique() > 1]
        table = pd.DataFrame({lag: others.corrwith(symptom.shift(-lag)).abs() for lag in self.lags})
        return table.max(axis="columns").dropna()


def rank_services(scores: pd.Series) -> pd.Series:
    """Score each service by its most unusual metric, highest first."""
    services = scores.groupby(lambda column: str(column).partition("_")[0])
    return services.max().sort_values(ascending=False, kind="stable")
