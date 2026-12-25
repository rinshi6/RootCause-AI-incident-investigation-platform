"""Compare the model with the statistics: `uv run python -m rootcause.evaluation.model`.

Without `--pay` it only shows what a run may cost at most. The test split cannot be
selected here, for the same reason as in `rootcause.evaluation.statistics`.
"""

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np

from rootcause.core.aio import run
from rootcause.core.config import get_settings
from rootcause.core.logging import configure_logging
from rootcause.evaluation import statistics
from rootcause.evaluation.scoring import (
    accuracy_at,
    grouped_interval,
    mean_reciprocal_rank,
    paired_p_value,
    rank_of,
)
from rootcause.incidents.topology import known_calls
from rootcause.investigation.prompts import ADVICE, ROOT_CAUSE
from rootcause.investigation.tools import Case
from rootcause.investigation.workflow import Context, NoRecorder, build_workflow, run_workflow
from rootcause.llm.client import ModelClient, create_model_client
from rootcause.llm.errors import ModelNotConfiguredError
from rootcause.llm.ledger import MemoryLedger

PARALLEL = 4


@dataclass(frozen=True)
class Outcome:
    case_id: str
    pair: str  # service and fault: the unit that the intervals draw
    model_rank: int | None
    statistics_rank: int | None
    answered_by: str
    reason: str | None  # for a fallback or an abstention
    cost_usd: Decimal
    calls: int
    seconds: float


async def evaluate_case(
    labelled: statistics.Case, model: ModelClient, limit_usd: Decimal
) -> Outcome:
    services = tuple(sorted({str(c).partition("_")[0] for c in labelled.frame.columns}))
    # Nothing in here may hint at the label.
    case = Case("Replayed incident", labelled.frame, services, tuple(known_calls(services)))
    ledger = MemoryLedger(limit_usd)
    workflow = build_workflow()
    baseline = await run_workflow(workflow, Context(case, False, None, ledger, NoRecorder()))
    started = time.monotonic()
    result = await run_workflow(workflow, Context(case, True, model, ledger, NoRecorder()))
    return Outcome(
        case_id=labelled.case_id,
        pair=f"{labelled.service}/{labelled.fault}",
        model_rank=rank_of(labelled.service, [s.service for s in result.suspects]),
        statistics_rank=rank_of(labelled.service, [s.service for s in baseline.suspects]),
        answered_by=result.answered_by,
        reason=result.fallback_reason or result.abstain_reason,
        cost_usd=ledger.total_usd,
        calls=len(ledger.receipts),
        seconds=time.monotonic() - started,
    )


async def evaluate(
    cases: Sequence[statistics.Case], model: ModelClient, limit_usd: Decimal
) -> list[Outcome]:
    slots = asyncio.Semaphore(PARALLEL)

    async def one(case: statistics.Case) -> Outcome:
        async with slots:
            return await evaluate_case(case, model, limit_usd)

    return list(await asyncio.gather(*(one(case) for case in cases)))


def _scores(ranks: Sequence[int | None], pairs: Sequence[str]) -> dict[str, Any]:
    return {
        "ac1": accuracy_at(1, ranks),
        "ac3": accuracy_at(3, ranks),
        "mrr": mean_reciprocal_rank(ranks),
        "ac1_interval": grouped_interval([rank == 1 for rank in ranks], pairs),
    }


def summarize(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    pairs = [o.pair for o in outcomes]
    model = [o.model_rank for o in outcomes]
    baseline = [o.statistics_rank for o in outcomes]
    return {
        "cases": len(outcomes),
        # What a user gets, so answers that fell back to the statistics are included.
        "model": _scores(model, pairs),
        "statistics": _scores(baseline, pairs),
        "p_value": paired_p_value([r == 1 for r in model], [r == 1 for r in baseline]),
        "answered_by": dict(Counter(o.answered_by for o in outcomes)),
        "reasons": dict(Counter(o.reason for o in outcomes if o.reason)),
        "cost_usd": str(sum((o.cost_usd for o in outcomes), Decimal(0))),
        "calls_per_case": float(np.mean([o.calls for o in outcomes])),
        "seconds": {
            "median": float(np.median([o.seconds for o in outcomes])),
            "p95": float(np.quantile([o.seconds for o in outcomes], 0.95)),
        },
        "ranks": {
            o.case_id: {"model": o.model_rank, "statistics": o.statistics_rank} for o in outcomes
        },
    }


def select_cases(
    cases: Sequence[statistics.Case], split: str, count: int | None
) -> list[statistics.Case]:
    """With `count`, spread over the experiments instead of repeating the first ones."""
    chosen = [case for case in cases if case.split == split]
    if count is None or count >= len(chosen):
        return chosen
    chosen.sort(key=lambda case: (case.service, case.fault, case.case_id))
    return [chosen[position * len(chosen) // count] for position in range(count)]


def main() -> str | None:
    parser = argparse.ArgumentParser(prog="python -m rootcause.evaluation.model")
    parser.add_argument("--split", choices=["development", "validation"], default="development")
    parser.add_argument("--cases", type=int, help="only this many, spread over the experiments")
    parser.add_argument("--limit-usd", type=Decimal, default=Decimal("0.05"), help="per case")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--pay", action="store_true", help="make real, paid calls")
    args = parser.parse_args()
    if args.cases is not None and args.cases < 1:
        return "--cases must be at least 1"

    settings = get_settings()
    cases = select_cases(statistics.load_cases(args.data_dir, "re1-ob"), args.split, args.cases)
    print(f"{len(cases)} {args.split} cases with {settings.openai_model}")
    print(f"This may cost up to ${len(cases) * args.limit_usd}.")
    if not args.pay:
        print("Nothing was sent. Add --pay to run it.")
        return None

    try:
        model = create_model_client(settings)
    except ModelNotConfiguredError as error:
        return str(error)
    configure_logging("ERROR")
    result = summarize(run(evaluate(cases, model, args.limit_usd)))
    report = (
        {
            "split": args.split,
            "model": settings.openai_model,
            "effort": settings.openai_effort,
            "limit_usd": str(args.limit_usd),
            "prompts": {"root_cause": ROOT_CAUSE, "advice": ADVICE},
        }
        | statistics.provenance(args.data_dir, "re1-ob")
        | {"results": result}
    )
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    output = Path("experiments") / f"model-{settings.openai_model}-{args.split}-{stamp}.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=1) + "\n", "utf-8", newline="\n")

    for name in ("model", "statistics"):
        scores = result[name]
        low, high = scores["ac1_interval"]
        print(
            f"{name:10}  AC@1 {scores['ac1']:.2f} ({low:.2f} to {high:.2f})"
            f"  AC@3 {scores['ac3']:.2f}  MRR {scores['mrr']:.2f}"
        )
    print(f"p-value of the difference: {result['p_value']:.3f}")
    print(f"answered by {result['answered_by']}, reasons {result['reasons']}")
    print(f"spent ${result['cost_usd']}, wrote {output}")
    return None


if __name__ == "__main__":
    sys.exit(main())
