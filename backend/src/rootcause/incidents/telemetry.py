"""Read telemetry from Parquet. Blocking: call it through `asyncio.to_thread`."""

import hashlib
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from rootcause.core.errors import TelemetryError
from rootcause.incidents.models import TelemetryFile


def read_metrics(root: Path, file: TelemetryFile, until: datetime) -> pd.DataFrame:
    """Rows before `until`, the simulated present. Later rows never leave this function."""
    try:
        content = (root / file.path).read_bytes()
    except OSError as error:
        raise TelemetryError("the telemetry file cannot be read") from error
    if hashlib.sha256(content).hexdigest() != file.sha256:
        raise TelemetryError("the telemetry file changed after it was imported")
    # Parse the bytes that were checked, not the file, which could change in between.
    table = pq.read_table(pa.BufferReader(content))
    frame: pd.DataFrame = table.to_pandas().set_index("time")
    return frame[frame.index < until.timestamp()]


def downsample(frame: pd.DataFrame, points: int) -> pd.DataFrame:
    """Average equal blocks of seconds so that at most `points` rows remain."""
    if len(frame) <= points:
        return frame
    seconds = -(-len(frame) // points)
    start = frame.index[0]
    return frame.groupby(start + (frame.index - start) // seconds * seconds).mean()
