"""Let a person judge the model's explanations: `uv run python -m rootcause.evaluation.review`.

Code can check that cited evidence and numbers exist. Whether the evidence really supports the
sentence is a judgement. `make` writes a table with explanations and their evidence, and `score`
counts what a person filled in. The table does not say which answer was right, because that would
influence the judgement.
"""

import argparse
import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from rootcause.evaluation.final import PlanError, chosen_variant
from rootcause.evaluation.model import Outcome
from rootcause.evaluation.scoring import grouped_interval
from rootcause.investigation.findings import Variant

VERDICTS = ("supported", "partly", "unsupported")
COLUMNS = ("id", "claim", "evidence", "verdict", "note")


def make(outcomes: Path, table: Path, count: int, variant: Variant) -> int:
    """At most one explanation per investigation of this variant, in random order."""
    if table.exists():
        raise ValueError(f"{table} exists. Move it away first, so that no judgement is lost")
    rows = []
    for path in sorted(outcomes.glob("*.json")):
        outcome = Outcome.model_validate_json(path.read_text("utf-8"))
        if outcome.variant == variant and outcome.claims:
            claim = random.Random(path.stem).choice(outcome.claims)  # noqa: S311 - a sample, no secret
            text = f"{claim.service}: {claim.reasoning}"
            rows.append((path.stem, text, "\n".join(claim.evidence), "", ""))
    random.Random(0).shuffle(rows)  # noqa: S311
    table.parent.mkdir(parents=True, exist_ok=True)
    # The byte order mark tells Excel that this is UTF-8.
    with table.open("w", encoding="utf-8-sig", newline="") as file:
        csv.writer(file).writerows([COLUMNS, *rows[:count]])
    return min(count, len(rows))


def score(table: Path) -> dict[str, Any]:
    with table.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    verdicts = [row["verdict"].strip().lower() for row in rows]
    if wrong := sorted(set(verdicts) - set(VERDICTS)):
        raise ValueError(f"use only {', '.join(VERDICTS)}, not {', '.join(map(repr, wrong))}")
    unsupported = [verdict == "unsupported" for verdict in verdicts]
    return {
        "explanations": len(rows),
        "verdicts": dict(Counter(verdicts)),
        "unsupported_rate": sum(unsupported) / len(rows),
        "unsupported_interval": grouped_interval(unsupported, [row["id"] for row in rows]),
    }


def main() -> str | None:
    parser = argparse.ArgumentParser(prog="python -m rootcause.evaluation.review")
    parser.add_argument("action", choices=["make", "score"])
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()
    table: Path = args.data_dir / "eval" / "review.csv"
    try:
        if args.action == "make":
            variant = chosen_variant(Path("experiments"))
            written = make(args.data_dir / "cache" / "outcomes", table, args.count, variant)
            print(f"wrote {written} explanations of {variant} to {table}")
            print(f"Fill in the column 'verdict' with {', '.join(VERDICTS)}, then run 'score'.")
            return None
        result = score(table)
    except (ValueError, FileNotFoundError, PlanError) as error:
        return str(error)
    output = Path("experiments") / "review.json"
    output.write_text(json.dumps(result, indent=1) + "\n", "utf-8", newline="\n")
    print(json.dumps(result, indent=1))
    print(f"wrote {output}")
    return None


if __name__ == "__main__":
    sys.exit(main())
