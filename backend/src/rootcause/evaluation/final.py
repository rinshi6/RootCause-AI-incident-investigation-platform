"""Score the test cases, once: `uv run python -m rootcause.evaluation.final re1-ss`.

The plan is in docs/06-evaluation.md and was written before any result was known. This command
enforces the parts of it that a person could forget or be tempted to skip:

- The methods must be the ones from the plan, and the evaluation code must be committed.
- A set that has been scored is not scored again.
- The model variant is not an option. It is the one that won on the validation cases.
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rootcause.core.config import get_settings
from rootcause.evaluation import statistics
from rootcause.evaluation.model import (
    MODEL_VARIANTS,
    IncompleteRunError,
    add_cost_arguments,
    choose_variant,
    run_variants,
    show,
    write_report,
)
from rootcause.evaluation.retrieval import EMBEDDING_LIMIT_USD
from rootcause.investigation.findings import Variant
from rootcause.llm.errors import ModelNotConfiguredError

PLAN = "docs/06-evaluation.md"
FROZEN_COMMIT = "249af70"
FROZEN = tuple(
    f"backend/src/rootcause/{p}" for p in ("anomaly", "investigation", "llm", "retrieval")
)
# One limit per metric of Online Boutique, and the name of its frontend. They cannot be used on
# another application without tuning them for it.
ONLY_ONLINE_BOUTIQUE = ("static_threshold", "correlation")
VALIDATION_CASES = 25


class PlanError(Exception):
    """Running now would break the plan."""


def _git(*arguments: str) -> str:
    command = ["git", *arguments]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603


def check_plan(output: Path) -> None:
    if output.exists():
        raise PlanError(f"{output} exists: this set was already scored, and it is scored once")
    if changed := _git("diff", "--name-only", FROZEN_COMMIT, "--", *FROZEN):
        raise PlanError(f"the methods changed after the plan was made: {changed}")
    if changed := _git("status", "--porcelain", "--", PLAN, "backend", "uv.lock"):
        raise PlanError(f"commit the plan and the evaluation code first: {changed}")


def chosen_variant(experiments: Path) -> Variant:
    """The winner of the newest complete comparison on the validation cases."""
    for path in sorted(experiments.glob("model-*-validation-*.json"), reverse=True):
        report = json.loads(path.read_text("utf-8"))
        complete = set(MODEL_VARIANTS) <= set(report["results"])
        if complete and report.get("cases") == VALIDATION_CASES:
            return choose_variant(report["results"])
    raise PlanError("compare all variants on all validation cases first")


def score_statistics(
    development: Sequence[statistics.Case], test: Sequence[statistics.Case], external: bool
) -> dict[str, Any]:
    leave_out = ONLY_ONLINE_BOUTIQUE if external else ()
    return statistics.evaluate([*development, *test], splits=("test",), leave_out=leave_out)


def main() -> str | None:
    parser = argparse.ArgumentParser(prog="python -m rootcause.evaluation.final")
    parser.add_argument("dataset", choices=["re1-ob", "re1-ss"])
    parser.add_argument("--model", action="store_true", help="the chosen variant; costs money")
    add_cost_arguments(parser)
    args = parser.parse_args()
    dataset: str = args.dataset

    kind = "model" if args.model else "statistics"
    output = Path("experiments") / f"final-{kind}-{dataset}.json"
    try:
        check_plan(output)
        variant = chosen_variant(Path("experiments")) if args.model else None
    except PlanError as error:
        return str(error)
    test = statistics.load_cases(args.data_dir, dataset, splits=("test",))
    ran_at = datetime.now(UTC).isoformat(timespec="seconds")
    shared = {"split": "test", "ran_at": ran_at} | statistics.provenance(args.data_dir, dataset)

    if variant is None:
        known = statistics.load_cases(args.data_dir, "re1-ob")
        development = [case for case in known if case.split == "development"]
        results = score_statistics(development, test, external=dataset != "re1-ob")
        for name, method in results["test"]["methods"].items():
            found = method["onset_detected"]
            low, high = found["ac1_interval"]
            print(
                f"{name:18}  AC@1 {found['ac1']:.2f} ({low:.2f} to {high:.2f})"
                f"  AC@3 {found['ac3']:.2f}  MRR {found['mrr']:.2f}"
                f"  p {found['p_value_vs_sustained_shift']:.3f}"
            )
        print("onset:", results["test"]["onset"], "alarm:", results["test"]["product_alarm"])
        write_report(output, shared | results)
        return None

    print(f"{len(test)} test cases of {dataset} with {variant}.")
    print(f"This costs at most ${args.budget_usd + EMBEDDING_LIMIT_USD}.")
    if not args.pay:
        print("Nothing was sent. Add --pay to run it.")
        return None
    try:
        report = run_variants(
            test, [variant], get_settings(), args.data_dir, args.limit_usd, args.budget_usd
        )
    except (ModelNotConfiguredError, IncompleteRunError) as error:
        return str(error)
    show(report["results"])
    write_report(output, shared | report)
    return None


if __name__ == "__main__":
    sys.exit(main())
