"""What the analyzers and the model can find out about one incident.

The model chooses a tool and its arguments. It cannot choose the incident: a toolbox is
bound to one, and only sees telemetry up to the simulated present. All values are relative
to the incident's own baseline, because absolute levels reveal which recording a benchmark
case comes from.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, ValidationError

from rootcause.anomaly.analysis import NOTABLE_SCORE, Anomaly
from rootcause.anomaly.detectors import SustainedShift
from rootcause.incidents.telemetry import downsample
from rootcause.investigation.findings import Evidence
from rootcause.llm.client import Tool

MAX_POINTS = 30
MAX_LAG_S = 30
MIN_OVERLAP_S = 60
MAX_ANOMALIES = 20

Metric = Literal["cpu", "mem", "workload", "latency"]


@dataclass(frozen=True)
class Case:
    """Everything the investigation may see."""

    title: str
    frame: pd.DataFrame  # one row per second, one column per metric
    services: tuple[str, ...]
    calls: tuple[tuple[str, str], ...]  # caller, callee


class ToolError(Exception):
    """The message goes back to the model."""


class ServiceArguments(BaseModel):
    service: str


class MetricArguments(BaseModel):
    service: str
    metric: Metric


class WindowArguments(MetricArguments):
    first_start: int = Field(description="seconds since the start of the recording")
    first_end: int = Field(description="exclusive")
    second_start: int
    second_end: int = Field(description="exclusive")


class CorrelationArguments(BaseModel):
    first_service: str
    first_metric: Metric
    second_service: str
    second_metric: Metric


def short(value: float) -> float:
    """Three significant digits, so that text and stored values show the same number."""
    return float(f"{value:.3g}")


def show(value: float) -> str:
    return f"{short(value):.10g}"


def describe_onset(frame: pd.DataFrame, onset: int) -> Evidence:
    second = onset - int(frame.index[0])
    return Evidence(
        kind="metric",
        service=None,
        observed_at=onset,
        summary=f"The incident started about {second} s after the start of the recording",
        values={"onset_s": second},
        source="find_onset",
    )


def describe_anomaly(anomaly: Anomaly, start: int) -> Evidence:
    values = {"score": short(anomaly.score)}
    if anomaly.baseline:
        values["times_baseline"] = short(anomaly.observed / anomaly.baseline)
        change = f"is typically {show(anomaly.observed / anomaly.baseline)} times its baseline"
    else:
        change = "rose from zero"
    text = f"{anomaly.service} {anomaly.metric} {change} (score {show(anomaly.score)})"
    if anomaly.first_seen is not None:
        values["first_unusual_s"] = anomaly.first_seen - start
        text += f", first unusual at {anomaly.first_seen - start} s"
    return Evidence(
        kind="metric",
        service=anomaly.service,
        observed_at=anomaly.first_seen,
        summary=text,
        values=values,
        source=SustainedShift.name,
    )


def describe_shared_dependencies(
    calls: Sequence[tuple[str, str]], anomalies: Sequence[Anomaly]
) -> list[Evidence]:
    """Services whose callers became slow together.

    A caller waits for the services it calls. So several slow callers of one service point
    to that service, or to the way there, even if its own metrics look normal.
    """
    slow = {anomaly.service for anomaly in anomalies if anomaly.metric == "latency"}
    strongest: dict[str, float] = {}
    for anomaly in anomalies:
        strongest[anomaly.service] = max(strongest.get(anomaly.service, 0.0), anomaly.score)
    found = []
    for callee in sorted({callee for _, callee in calls}):
        callers = [caller for caller, called in calls if called == callee]
        affected = sorted(set(callers) & slow)
        if len(affected) < 2:
            continue
        values: dict[str, float] = {"slow_callers": len(affected), "callers": len(callers)}
        text = (
            f"{len(affected)} of the {len(callers)} callers of {callee} have unusual latency: "
            f"{', '.join(affected)}. "
        )
        if callee in strongest:
            values["own_score"] = short(strongest[callee])
            text += f"Its own strongest change has score {show(strongest[callee])}"
        else:
            text += "None of its own metrics is unusual"
        found.append(
            Evidence(
                kind="topology",
                service=callee,
                summary=text,
                values=values,
                source="shared_dependencies",
            )
        )
    return sorted(found, key=lambda item: -item.values["slow_callers"])


class Toolbox:
    def __init__(self, case: Case, onset: int) -> None:
        self._case = case
        self._start = int(case.frame.index[0])
        self._onset = onset
        before = case.frame[case.frame.index < onset]
        after = case.frame[case.frame.index >= onset]
        baseline = before.median()
        self._relative = case.frame / baseline.where(baseline != 0)
        self._scores = SustainedShift().score(before, after)
        self._tools: dict[str, tuple[Tool, Callable[[Any], tuple[Evidence, dict[str, Any]]]]] = {}
        for name, description, arguments, work in (
            (
                "get_service_metrics",
                f"One metric over time, as at most {MAX_POINTS} averages relative to its baseline.",
                MetricArguments,
                self._get_service_metrics,
            ),
            (
                "compare_time_windows",
                "Compare the typical level of one metric in two time windows.",
                WindowArguments,
                self._compare_time_windows,
            ),
            (
                "detect_anomalies",
                "How unusual every metric of one service became, including the normal ones.",
                ServiceArguments,
                self._detect_anomalies,
            ),
            (
                "calculate_correlations",
                "Whether two metrics move together, and which one moves first.",
                CorrelationArguments,
                self._calculate_correlations,
            ),
            (
                "get_service_dependencies",
                "The callers and callees of one service, and which of them are slow.",
                ServiceArguments,
                self._get_service_dependencies,
            ),
        ):
            self._tools[name] = (Tool(name, description, arguments), work)

    @property
    def tools(self) -> tuple[Tool, ...]:
        return tuple(tool for tool, _ in self._tools.values())

    def run(self, name: str, arguments: str) -> tuple[Evidence, dict[str, Any]]:
        """Return the evidence, and further output that is only shown to the model."""
        if name not in self._tools:
            raise ToolError(f"there is no tool {name!r}")
        tool, work = self._tools[name]
        try:
            parsed = tool.arguments.model_validate_json(arguments)
        except ValidationError as error:
            fields = sorted({".".join(map(str, e["loc"])) or "all" for e in error.errors()})
            raise ToolError(f"invalid arguments: {', '.join(fields)}") from None
        evidence, extra = work(parsed)
        # The parsed arguments, so that the same question always has the same source.
        source = f"{name}({json.dumps(parsed.model_dump(), sort_keys=True)})"
        return evidence.model_copy(update={"source": source}), extra

    def _known(self, service: str) -> str:
        if service not in self._case.services:
            raise ToolError(f"unknown service; choose from {', '.join(self._case.services)}")
        return service

    def _series(self, service: str, metric: str) -> pd.Series:
        column = f"{self._known(service)}_{metric}"
        if column not in self._relative:
            raise ToolError(f"{service} has no {metric} metric")
        series = self._relative[column]
        if series.isna().all():
            raise ToolError(f"{service} {metric} has no usable baseline")
        return series

    def _get_service_metrics(self, wanted: MetricArguments) -> tuple[Evidence, dict[str, Any]]:
        series = self._series(wanted.service, wanted.metric)
        reduced = downsample(series.to_frame("value"), MAX_POINTS)["value"].dropna()
        seconds = (reduced.index.to_numpy(dtype="int64") - self._start).tolist()
        points = list(zip(seconds, reduced.tolist(), strict=True))
        levels = [level for _, level in points]
        peak = max(points, key=lambda point: point[1])
        values = {
            "lowest": short(min(levels)),
            "highest": short(peak[1]),
            "highest_at_s": peak[0],
            "last": short(levels[-1]),
        }
        evidence = Evidence(
            kind="metric",
            service=wanted.service,
            summary=(
                f"{wanted.service} {wanted.metric} ranged from {show(min(levels))} to "
                f"{show(peak[1])} times its baseline and ended at {show(levels[-1])}"
            ),
            values=values,
            source="",
        )
        return evidence, {"points": [[at, short(level)] for at, level in points]}

    def _compare_time_windows(self, wanted: WindowArguments) -> tuple[Evidence, dict[str, Any]]:
        series = self._series(wanted.service, wanted.metric)
        levels = []
        for start, end in (
            (wanted.first_start, wanted.first_end),
            (wanted.second_start, wanted.second_end),
        ):
            if not 0 <= start < end <= len(series):
                raise ToolError(f"windows must lie between 0 and {len(series)} s")
            part = series.iloc[start:end].dropna()
            if part.empty:
                raise ToolError(f"no data between {start} and {end} s")
            levels.append(float(part.median()))
        first, second = levels
        evidence = Evidence(
            kind="metric",
            service=wanted.service,
            summary=(
                f"{wanted.service} {wanted.metric} was typically {show(first)} times its baseline "
                f"from {wanted.first_start} to {wanted.first_end} s, and {show(second)} times "
                f"from {wanted.second_start} to {wanted.second_end} s"
            ),
            values={
                "first": short(first),
                "second": short(second),
                "first_start_s": wanted.first_start,
                "first_end_s": wanted.first_end,
                "second_start_s": wanted.second_start,
                "second_end_s": wanted.second_end,
            },
            source="",
        )
        return evidence, {}

    def _detect_anomalies(self, wanted: ServiceArguments) -> tuple[Evidence, dict[str, Any]]:
        prefix = f"{self._known(wanted.service)}_"
        scores = {
            str(column).removeprefix(prefix): float(score)
            for column, score in self._scores.items()
            if str(column).startswith(prefix)
        }
        if not scores:
            raise ToolError(f"{wanted.service} has no usable metrics")
        text = ", ".join(f"{metric} {show(score)}" for metric, score in scores.items())
        evidence = Evidence(
            kind="metric",
            service=wanted.service,
            summary=f"Scores of {wanted.service}: {text}. {NOTABLE_SCORE:g} or more is unusual",
            values={f"{metric}_score": short(score) for metric, score in scores.items()}
            | {"unusual_from": NOTABLE_SCORE},
            source="",
        )
        return evidence, {}

    def _calculate_correlations(
        self, wanted: CorrelationArguments
    ) -> tuple[Evidence, dict[str, Any]]:
        first = self._series(wanted.first_service, wanted.first_metric)
        second = self._series(wanted.second_service, wanted.second_metric)
        names = [
            f"{wanted.first_service} {wanted.first_metric}",
            f"{wanted.second_service} {wanted.second_metric}",
        ]
        if names[0] == names[1]:
            raise ToolError("choose two different metrics")
        # A positive lag means that the first metric moves before the second one.
        found = {
            lag: float(first.corr(second.shift(-lag), min_periods=MIN_OVERLAP_S))
            for lag in range(-MAX_LAG_S, MAX_LAG_S + 1)
        }
        found = {lag: value for lag, value in found.items() if np.isfinite(value)}
        if not found:
            raise ToolError("too little data in common, or a metric never changes")
        lag = max(found, key=lambda candidate: (abs(found[candidate]), -abs(candidate)))
        if lag:
            leader, follower = names if lag > 0 else reversed(names)
            order = f"when {leader} leads {follower} by {abs(lag)} s"
        else:
            order = "without a delay"
        evidence = Evidence(
            kind="metric",
            service=wanted.first_service,
            summary=(
                f"{names[0]} and {names[1]} correlate most strongly, at {show(found[lag])}, {order}"
            ),
            values={"correlation": short(found[lag]), "lag_s": abs(lag)},
            source="",
        )
        return evidence, {}

    def _get_service_dependencies(
        self, wanted: ServiceArguments
    ) -> tuple[Evidence, dict[str, Any]]:
        service = self._known(wanted.service)
        callers = [caller for caller, callee in self._case.calls if callee == service]
        callees = [callee for caller, callee in self._case.calls if caller == service]
        if not callers and not callees:
            raise ToolError(f"no calls to or from {service} are known")

        def described(names: list[str]) -> str:
            scores = [(name, self._scores.get(f"{name}_latency")) for name in names]
            return ", ".join(
                name if score is None else f"{name} ({show(score)})" for name, score in scores
            )

        values: dict[str, float] = {"callers": len(callers), "callees": len(callees)}
        for name in callers + callees:
            if (score := self._scores.get(f"{name}_latency")) is not None:
                values[f"{name}_latency_score"] = short(score)
        evidence = Evidence(
            kind="topology",
            service=service,
            summary=(
                f"{service} is called by {described(callers) or 'nobody'} and calls "
                f"{described(callees) or 'nobody'}. In brackets: latency score"
            ),
            values=values,
            source="",
        )
        return evidence, {}
