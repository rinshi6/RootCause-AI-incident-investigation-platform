"""Dataset commands: `uv run python -m rootcause.processing --help`."""

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from rootcause.ingestion.archives import ARCHIVES, fetch
from rootcause.ingestion.re1 import read_cases
from rootcause.processing.build import build
from rootcause.processing.leakage import SERVICE_LIMIT, check
from rootcause.processing.manifest import verify
from rootcause.processing.profile import profile

DATASET = "re1-ob"  # the only one with a converter so far


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m rootcause.processing")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser("download", help="download an archive and check its MD5")
    download.add_argument("dataset", choices=sorted(ARCHIVES))
    commands.add_parser("profile", help=f"describe the raw {DATASET} archive")
    commands.add_parser("build", help=f"convert {DATASET} to label-free Parquet")
    commands.add_parser("check", help="verify the processed files and test for leakage")
    args = parser.parse_args()
    data: Path = args.data_dir
    raw, processed, evaluation = data / "raw", data / "processed" / DATASET, data / "eval" / DATASET

    if args.command == "download":
        print(fetch(ARCHIVES[args.dataset], raw))
        return 0

    if args.command == "check":
        print(f"{verify(processed)} files match the manifest")
        accuracy = check(processed, pd.read_parquet(evaluation / "labels.parquet"))
        service = accuracy["root_cause_service"]
        print(f"service guessed from innocent data: {service:.2f} (limit {SERVICE_LIMIT:.2f})")
        print(f"fault type, for information only:   {accuracy['fault_type']:.2f}")
        return int(service > SERVICE_LIMIT)

    archive = ARCHIVES[DATASET]
    cases = read_cases(fetch(archive, raw))
    if args.command == "profile":
        report = json.dumps(profile(cases), indent=2)
        evaluation.mkdir(parents=True, exist_ok=True)
        (evaluation / "profile.json").write_text(report + "\n", "utf-8", newline="\n")
        print(report)
        return 0

    rejected = build(DATASET, archive.md5, cases, data)
    print(f"wrote {verify(processed)} cases to {processed}, rejected {len(rejected)}")
    for reason in rejected:
        print(f"  {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
