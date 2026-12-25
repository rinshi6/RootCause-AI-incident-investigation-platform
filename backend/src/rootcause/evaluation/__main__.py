"""Evaluate the statistical methods: `uv run python -m rootcause.evaluation`."""

import argparse
import json
import sys
from pathlib import Path

from rootcause.evaluation.statistics import evaluate, load_cases, provenance


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m rootcause.evaluation")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--windows", choices=["canonical", "full"], default="canonical")
    args = parser.parse_args()

    results = evaluate(load_cases(args.data_dir, "re1-ob", args.windows))
    report = {"windows": args.windows} | provenance(args.data_dir, "re1-ob") | results
    output = Path("experiments") / f"statistics-re1-ob-{args.windows}.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=1) + "\n", "utf-8", newline="\n")

    for split in ("development", "validation"):
        result = results[split]
        print(f"\n{split}: {result['cases']} cases, {args.windows} windows")
        print(f"{'':18}  onset given         onset detected              alarm")
        print(f"{'':18}  AC@1  AC@3  MRR     AC@1  AC@3  MRR   p         P     R     F1")
        for name, method in result["methods"].items():
            given, found, alarm = method["onset_given"], method["onset_detected"], method["alarm"]
            print(
                f"{name:18}  {given['ac1']:.2f}  {given['ac3']:.2f}  {given['mrr']:.2f}"
                f"    {found['ac1']:.2f}  {found['ac3']:.2f}  {found['mrr']:.2f}"
                f"  {found['p_value_vs_sustained_shift']:.3f}"
                f"    {alarm['precision']:.2f}  {alarm['recall']:.2f}  {alarm['f1']:.2f}"
            )
        low, high = result["methods"]["sustained_shift"]["onset_detected"]["ac1_interval"]
        print(f"sustained_shift, onset detected: 95% interval of AC@1 {low:.2f} to {high:.2f}")
        print("onset:", {key: round(value, 2) for key, value in result["onset"].items()})
        print("alarm:", {key: round(value, 2) for key, value in result["product_alarm"].items()})
    print(f"\nwrote {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
