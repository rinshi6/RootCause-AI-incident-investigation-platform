"""Read RE1 cases straight from the zip, without extracting it."""

import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

# RE1-SS has hundreds of raw columns in `data.csv`. Its `simple_data.csv` has the few that
# RE1-OB has, under the same names.
_FILES = {"RE1-OB": "data.csv", "RE1-SS": "simple_data.csv"}


@dataclass(frozen=True)
class RawCase:
    """One failure case. All fields except `frame` are labels, or reveal them."""

    source: str
    service: str
    fault: str
    repetition: int
    onset: int
    frame: pd.DataFrame


def read_cases(archive: Path) -> Iterator[RawCase]:
    """Yield one case at a time, so that only one is held in memory."""
    dataset, wanted = archive.stem, _FILES[archive.stem]
    # An allowlist: any other file, such as one naming the root cause, is ignored.
    pattern = re.compile(
        rf"{dataset}/(?P<service>[a-z]+)_(?P<fault>[a-z]+)/(?P<repetition>\d+)/{re.escape(wanted)}"
    )
    with zipfile.ZipFile(archive) as bundle:
        for name in sorted(bundle.namelist()):
            if (match := pattern.fullmatch(name)) is None:
                continue
            source = name.removesuffix(f"/{wanted}")
            with bundle.open(name) as file:
                frame = pd.read_csv(file)
            yield RawCase(
                source=source,
                service=match["service"],
                fault=match["fault"],
                repetition=int(match["repetition"]),
                onset=int(bundle.read(f"{source}/inject_time.txt")),
                frame=frame,
            )
