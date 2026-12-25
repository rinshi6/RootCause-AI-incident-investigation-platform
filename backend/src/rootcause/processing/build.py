"""Build the processed dataset: telemetry on one side, labels on the other.

data/raw/                      archives; file names inside contain the labels
data/processed/{dataset}/      telemetry and manifest; the only part inference may read
data/eval/{dataset}/           labels, quality report, profile
data/eval/id_salt              secret that links case IDs to raw paths
"""

import hashlib
import json
import secrets
import shutil
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from rootcause.ingestion.re1 import RawCase
from rootcause.processing.canonical import (
    SYNTHETIC_START,
    WINDOW_S,
    CaseError,
    canonicalize,
    lead_seconds,
    opaque_id,
    rename_columns,
)
from rootcause.processing.splits import split_for
from rootcause.processing.systems import ONLINE_BOUTIQUE, System

# Raise this whenever the output changes, so that old results stay distinguishable.
PIPELINE_VERSION = 1


def load_or_create_salt(eval_dir: Path) -> bytes:
    """Keep the salt with the labels. Losing it changes every case ID."""
    path = eval_dir / "id_salt"
    if not path.exists():
        eval_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="ascii")
    return bytes.fromhex(path.read_text(encoding="ascii"))


def write_window(window: pd.DataFrame, path: Path) -> str:
    """Write one case and return the SHA-256 of the file."""
    # Built by hand so that no pandas metadata ends up in the file.
    table = pa.table({"time": window.index.to_numpy()} | {c: window[c].to_numpy() for c in window})
    pq.write_table(table, path, compression="zstd")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _quality(case: RawCase, window: pd.DataFrame, system: System) -> dict[str, Any]:
    raw = case.frame
    return {
        "duplicate_seconds": int(raw["time"].dropna().duplicated().sum()),
        "rows_without_time": int(raw["time"].isna().sum()),
        "missing_values_raw": int(rename_columns(raw, system).isna().sum().sum()),
        "missing_values_window": int(window.isna().sum().sum()),
        "constant_columns_window": int((window.nunique() <= 1).sum()),
    }


def _write_json(path: Path, content: Any) -> None:
    path.write_text(json.dumps(content, indent=2, sort_keys=True) + "\n", "utf-8", newline="\n")


def build(
    dataset: str,
    archive_md5: str,
    cases: Iterable[RawCase],
    data_dir: Path,
    system: System = ONLINE_BOUTIQUE,
) -> list[str]:
    """Convert all cases and return the reasons for any that were rejected."""
    eval_dir = data_dir / "eval"
    salt = load_or_create_salt(eval_dir)
    labels, quality, rejected = [], [], []
    windows: dict[str, pd.DataFrame] = {}
    for case in cases:
        case_id, lead = opaque_id(case.source, salt), lead_seconds(case.source)
        try:
            window = canonicalize(case.frame, case.onset, lead, system)
        except CaseError as error:
            rejected.append(f"{case.source}: {error}")
            continue
        windows[case_id] = window
        labels.append(
            {
                "case_id": case_id,
                "split": "test" if system.external else split_for(case.service, case.fault),
                "root_cause_service": case.service,
                "fault_type": case.fault,
                "repetition": case.repetition,
                "onset_offset_s": lead,
                "source": case.source,
            }
        )
        quality.append({"case_id": case_id, "source": case.source} | _quality(case, window, system))

    # Build beside the target and swap at the end: a crash leaves the old version intact.
    target = data_dir / "processed" / dataset
    staging = target.with_name(f"{dataset}.staging")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    # Sorted by opaque ID, so that file order and modification times reveal nothing.
    files = [
        {
            "case_id": case_id,
            "sha256": write_window(windows[case_id], staging / f"{case_id}.parquet"),
        }
        for case_id in sorted(windows)
    ]
    _write_json(
        staging / "manifest.json",
        {
            "dataset": dataset,
            "pipeline_version": PIPELINE_VERSION,
            "archive_md5": archive_md5,
            "start_time": SYNTHETIC_START,
            "window_s": WINDOW_S,
            "columns": system.columns,
            "cases": files,
        },
    )
    shutil.rmtree(target, ignore_errors=True)
    staging.rename(target)

    labels_dir = eval_dir / dataset
    labels_dir.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(labels).sort_values("case_id", ignore_index=True)
    table.to_parquet(labels_dir / "labels.parquet")
    _write_json(labels_dir / "quality.json", {"rejected": rejected, "cases": quality})
    return rejected
