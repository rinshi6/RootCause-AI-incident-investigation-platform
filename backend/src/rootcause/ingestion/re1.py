"""Read RE1 cases straight from the zip, without extracting it."""

import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

_DATA = re.compile(r"RE1-OB/(?P<service>[a-z]+)_(?P<fault>[a-z]+)/(?P<repetition>\d+)/data\.csv")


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
    with zipfile.ZipFile(archive) as bundle:
        for name in sorted(bundle.namelist()):
            # An allowlist: any other file, such as one naming the root cause, is ignored.
            if (match := _DATA.fullmatch(name)) is None:
                continue
            source = name.removesuffix("/data.csv")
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
