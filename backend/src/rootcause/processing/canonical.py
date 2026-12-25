"""One fixed shape for every case, so that the shape says nothing about the label."""

import hashlib
import hmac

import numpy as np
import pandas as pd

SERVICES = (
    "adservice",
    "cartservice",
    "checkoutservice",
    "currencyservice",
    "emailservice",
    "frontend",
    "paymentservice",
    "productcatalogservice",
    "recommendationservice",
    "redis",
    "shippingservice",
)
# Redis has no workload or latency. RE1's `_error` columns are left out on purpose:
# which of them exist depends on the fault type (docs/02-dataset-analysis.md, 6.3).
COLUMNS = tuple(
    f"{service}_{metric}"
    for service in SERVICES
    for metric in ("cpu", "mem", "workload", "latency")
    if service != "redis" or metric in ("cpu", "mem")
)
WINDOW_S = 480
MIN_LEAD_S, MAX_LEAD_S = 180, 300
MAX_FILL_S = 15
# Every case starts here. Real start times identify the experiment batch.
SYNTHETIC_START = 1_735_689_600  # 2025-01-01T00:00:00Z

_METRIC_NAMES = {
    "cpu": "cpu",
    "mem": "mem",
    "load": "workload",
    "workload": "workload",
    "latency": "latency",
    "latency-90": "latency",
}


class CaseError(Exception):
    """The case cannot be converted. The message is stored as the reason."""


def opaque_id(source: str, salt: bytes) -> str:
    """An ID that cannot be linked to the raw path without the salt."""
    return "inc_" + hmac.new(salt, source.encode(), hashlib.sha256).hexdigest()[:16]


def lead_seconds(source: str) -> int:
    """Seconds of normal data before the fault: fixed per case, spread over 180 to 300."""
    digest = hashlib.sha256(f"onset-v1|{source}".encode()).digest()
    return MIN_LEAD_S + int.from_bytes(digest[:8]) % (MAX_LEAD_S - MIN_LEAD_S + 1)


def rename_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep known services and metrics only, under one naming scheme."""
    names = {}
    for column in frame.columns:
        service, _, metric = str(column).partition("_")
        if service in SERVICES and metric in _METRIC_NAMES:
            names[column] = f"{service}_{_METRIC_NAMES[metric]}"
    return frame[list(names)].rename(columns=names)


def canonicalize(frame: pd.DataFrame, onset: int, lead: int) -> pd.DataFrame:
    """Cut `WINDOW_S` seconds with the fault `lead` seconds in, on a gap-free time axis."""
    start = onset - lead
    end = start + WINDOW_S - 1
    by_time = frame.drop_duplicates("time", keep="last").set_index("time").sort_index()
    if by_time.index[0] > start or by_time.index[-1] < end:
        raise CaseError(f"window {start}..{end} is outside {by_time.index[0]}..{by_time.index[-1]}")
    values = rename_columns(by_time)
    if missing := sorted(set(COLUMNS) - set(values.columns)):
        raise CaseError(f"missing columns: {', '.join(missing)}")
    values = values[list(COLUMNS)].astype("float64").replace([np.inf, -np.inf], np.nan)
    # Fill before cutting, so the first second can use the past. Never the future.
    seconds = pd.RangeIndex(int(by_time.index[0]), end + 1)
    window = values.reindex(seconds).ffill(limit=MAX_FILL_S).loc[start:end]
    window.index = pd.RangeIndex(SYNTHETIC_START, SYNTHETIC_START + WINDOW_S, name="time")
    return window
