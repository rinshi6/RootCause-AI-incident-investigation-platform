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
from rootcause.processing.systems import SYSTEMS


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m rootcause.processing")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser("download", help="download an archive and check its MD5")
    download.add_argument("dataset", choices=sorted(ARCHIVES))
    for name, text in {
        "profile": "describe the raw archive",
        "build": "convert the archive to label-free Parquet",
        "check": "verify the processed files and test for leakage",
    }.items():
        command = commands.add_parser(name, help=text)
        command.add_argument("dataset", nargs="?", choices=sorted(SYSTEMS), default="re1-ob")
    args = parser.parse_args()
    data: Path = args.data_dir
    dataset: str = args.dataset
    raw, processed, evaluation = data / "raw", data / "processed" / dataset, data / "eval" / dataset

    if args.command == "download":
        print(fetch(ARCHIVES[dataset], raw))
        return 0

    if args.command == "check":
        print(f"{verify(processed)} files match the manifest")
        accuracy = check(processed, pd.read_parquet(evaluation / "labels.parquet"))
        service = accuracy["root_cause_service"]
        print(f"service guessed from innocent data: {service:.2f} (limit {SERVICE_LIMIT:.2f})")
        print(f"fault type, for information only:   {accuracy['fault_type']:.2f}")
        return int(service > SERVICE_LIMIT)

    archive, system = ARCHIVES[dataset], SYSTEMS[dataset]
    cases = read_cases(fetch(archive, raw))
    if args.command == "profile":
        report = json.dumps(profile(cases, system), indent=2)
        evaluation.mkdir(parents=True, exist_ok=True)
        (evaluation / "profile.json").write_text(report + "\n", "utf-8", newline="\n")
        print(report)
        return 0

    rejected = build(dataset, archive.md5, cases, data, system)
    print(f"wrote {verify(processed)} cases to {processed}, rejected {len(rejected)}")
    for reason in rejected:
        print(f"  {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
