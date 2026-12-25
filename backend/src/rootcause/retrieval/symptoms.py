"""Describe what the analyzers measured, in words that two incidents can have in common.

Past incidents and the current one go through the same function. Otherwise the search would
compare writing styles instead of incidents. Exact numbers are left out: they are never
equal, and embeddings do not understand their size.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from rootcause.anomaly.analysis import Anomaly

_METRICS = {"cpu": "CPU", "mem": "memory", "latency": "latency", "workload": "request load"}
MAX_LISTED = 4


@dataclass(frozen=True)
class Symptoms:
    text: str
    # Strength of each kind of change, without service names. The same fault looks alike in
    # different services, but words and embeddings mostly notice the names.
    pattern: dict[str, float]


def _strength(score: float) -> str:
    return "slightly" if score < 6 else "clearly" if score < 30 else "extremely"


def _kinds(anomalies: Sequence[Anomaly]) -> str:
    found = {anomaly.metric for anomaly in anomalies}
    return " and ".join(name for metric, name in _METRICS.items() if metric in found)


def describe_symptoms(anomalies: Sequence[Anomaly]) -> Symptoms:
    """Only says what was unusual: a list of normal things would look alike everywhere."""
    if not anomalies:
        return Symptoms("No metric was unusual.", {})
    strongest_first = sorted(anomalies, key=lambda anomaly: -anomaly.score)
    first = strongest_first[0].service
    own = [anomaly for anomaly in strongest_first if anomaly.service == first]
    others = [anomaly for anomaly in strongest_first if anomaly.service != first]

    lines = [f"The most affected service has unusual {_kinds(own)}."]
    if others:
        lines.append(f"Other services have unusual {_kinds(others)}.")
    else:
        lines.append("No other service is affected.")
    lines.append(f"Most affected service: {first}.")
    for metric, name in _METRICS.items():
        same = [anomaly for anomaly in strongest_first if anomaly.metric == metric]
        listed = [
            f"{anomaly.service} ({_strength(anomaly.score)} "
            f"{'higher' if anomaly.observed >= anomaly.baseline else 'lower'})"
            for anomaly in same[:MAX_LISTED]
        ]
        if listed:
            more = f" and {len(same) - MAX_LISTED} more" if len(same) > MAX_LISTED else ""
            lines.append(f"Unusual {name}: {', '.join(listed)}{more}.")

    pattern: dict[str, float] = {}
    for group, members in (("own", own), ("other", others)):
        for anomaly in members:
            kind = f"{group} {anomaly.metric}"
            pattern[kind] = max(pattern.get(kind, 0.0), math.log1p(anomaly.score))
    return Symptoms("\n".join(lines), pattern)
