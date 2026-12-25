"""Compare the variants: `uv run python -m rootcause.evaluation.model`.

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
from types import MappingProxyType
from typing import Any, get_args

import numpy as np

from rootcause.core.aio import run
from rootcause.core.config import get_settings
from rootcause.core.logging import configure_logging
from rootcause.evaluation import statistics
from rootcause.evaluation.knowledge import Entry, past_incidents
from rootcause.evaluation.retrieval import (
    EMBEDDING_LIMIT_USD,
    EmbeddingCache,
    Vectors,
    library_for,
)
from rootcause.evaluation.scoring import (
    accuracy_at,
    grouped_interval,
    mean_reciprocal_rank,
    paired_p_value,
    rank_of,
)
from rootcause.incidents.topology import known_calls
from rootcause.investigation.findings import Variant
from rootcause.investigation.prompts import ADVICE, HISTORY, ROOT_CAUSE
from rootcause.investigation.tools import Case
from rootcause.investigation.workflow import Context, NoRecorder, build_workflow, run_workflow
from rootcause.llm.client import ModelClient, create_model_client
from rootcause.llm.errors import ModelNotConfiguredError
from rootcause.llm.ledger import MemoryLedger
from rootcause.retrieval.search import Library

PARALLEL = 4
BASELINE: Variant = "statistical"
MODEL_VARIANTS: tuple[Variant, ...] = tuple(v for v in get_args(Variant) if v != BASELINE)


@dataclass(frozen=True)
class Outcome:
    case_id: str
    pair: str  # service and fault: the unit that the intervals draw
    variant: Variant
    rank: int | None
    answered_by: str
    reason: str | None  # for a fallback or an abstention
    gaps: tuple[str, ...]
    cites_history: bool
    cost_usd: Decimal
    calls: int
    seconds: float


async def evaluate_case(
    labelled: statistics.Case,
    variant: Variant,
    model: ModelClient,
    limit_usd: Decimal,
    library: Library,
) -> Outcome:
    services = tuple(sorted({str(c).partition("_")[0] for c in labelled.frame.columns}))
    # Nothing in here may hint at the label.
    case = Case("Replayed incident", labelled.frame, services, tuple(known_calls(services)))
    ledger = MemoryLedger(limit_usd)
    context = Context(case, variant, model, ledger, NoRecorder(), library)
    started = time.monotonic()
    result = await run_workflow(build_workflow(), context)
    history = {item.id for item in result.evidence if item.kind == "history"}
    return Outcome(
        case_id=labelled.case_id,
        pair=f"{labelled.service}/{labelled.fault}",
        variant=variant,
        rank=rank_of(labelled.service, [s.service for s in result.suspects]),
        answered_by=result.answered_by,
        reason=result.fallback_reason or result.abstain_reason,
        gaps=tuple(f"{gap.step}: {gap.code}" for gap in result.gaps),
        cites_history=any(
            history & {*suspect.supporting, *suspect.contradicting} for suspect in result.suspects
        ),
        cost_usd=ledger.total_usd,
        calls=len(ledger.receipts),
        seconds=time.monotonic() - started,
    )


async def evaluate(
    cases: Sequence[statistics.Case],
    variants: Sequence[Variant],
    model: ModelClient,
    limit_usd: Decimal,
    entries: Sequence[Entry] = (),
    vectors: Vectors = MappingProxyType({}),
) -> list[Outcome]:
    """Every variant on the same cases. The statistics are always included and cost nothing."""
    slots = asyncio.Semaphore(PARALLEL)

    async def one(case: statistics.Case, variant: Variant) -> Outcome:
        async with slots:
            library = library_for(case, entries, vectors)
            return await evaluate_case(case, variant, model, limit_usd, library)

    everything = dict.fromkeys((BASELINE, *variants))
    return list(await asyncio.gather(*(one(c, variant) for c in cases for variant in everything)))


def _summarize_variant(own: Sequence[Outcome], baseline: Sequence[Outcome]) -> dict[str, Any]:
    ranks = [o.rank for o in own]
    hits = [rank == 1 for rank in ranks]
    return {
        # What a user gets, so answers that fell back to the statistics are included.
        "ac1": accuracy_at(1, ranks),
        "ac3": accuracy_at(3, ranks),
        "mrr": mean_reciprocal_rank(ranks),
        "ac1_interval": grouped_interval(hits, [o.pair for o in own]),
        "p_value_vs_statistical": paired_p_value(hits, [o.rank == 1 for o in baseline]),
        "answered_by": dict(Counter(o.answered_by for o in own)),
        "reasons": dict(Counter(o.reason for o in own if o.reason)),
        "gaps": dict(Counter(gap for o in own for gap in o.gaps)),
        "cites_history": sum(o.cites_history for o in own),
        "cost_usd": str(sum((o.cost_usd for o in own), Decimal(0))),
        "calls_per_case": float(np.mean([o.calls for o in own])),
        "seconds": {
            "median": float(np.median([o.seconds for o in own])),
            "p95": float(np.quantile([o.seconds for o in own], 0.95)),
        },
        "ranks": {o.case_id: o.rank for o in own},
    }


def summarize(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    by_variant: dict[Variant, list[Outcome]] = {}
    for outcome in outcomes:
        by_variant.setdefault(outcome.variant, []).append(outcome)
    baseline = by_variant[BASELINE]
    return {name: _summarize_variant(own, baseline) for name, own in by_variant.items()}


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
    parser.add_argument(
        "--variants", nargs="+", choices=MODEL_VARIANTS, default=list(MODEL_VARIANTS)
    )
    parser.add_argument(
        "--limit-usd", type=Decimal, default=Decimal("0.05"), help="per case and variant"
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--pay", action="store_true", help="make real, paid calls")
    args = parser.parse_args()
    if args.cases is not None and args.cases < 1:
        return "--cases must be at least 1"

    settings = get_settings()
    labelled = statistics.load_cases(args.data_dir, "re1-ob")
    cases = select_cases(labelled, args.split, args.cases)
    runs = len(cases) * len(args.variants)
    print(
        f"{len(cases)} {args.split} cases with {settings.openai_model}: {', '.join(args.variants)}"
    )
    print(f"This may cost up to ${runs * args.limit_usd + EMBEDDING_LIMIT_USD}.")
    if not args.pay:
        print("Nothing was sent. Add --pay to run it.")
        return None

    try:
        model = create_model_client(settings)
    except ModelNotConfiguredError as error:
        return str(error)
    configure_logging("ERROR")
    entries = past_incidents([case for case in labelled if case.split == "development"])
    ledger = MemoryLedger(EMBEDDING_LIMIT_USD)

    async def work() -> list[Outcome]:
        vectors: Vectors = {}
        if set(args.variants) - {"llm_no_rag"}:
            texts = {text for entry in entries for text in entry.incident.sections.values()}
            cache = EmbeddingCache(args.data_dir / "cache")
            vectors = await cache.complete(texts, model, ledger)
        return await evaluate(cases, args.variants, model, args.limit_usd, entries, vectors)

    results = summarize(run(work()))
    report = (
        {
            "split": args.split,
            "cases": len(cases),
            "model": settings.openai_model,
            "effort": settings.openai_effort,
            "limit_usd": str(args.limit_usd),
            "past_incidents": len(entries),
            "embedding_cost_usd": str(ledger.total_usd),
            "prompts": {"root_cause": ROOT_CAUSE, "history": HISTORY, "advice": ADVICE},
        }
        | statistics.provenance(args.data_dir, "re1-ob")
        | {"results": results}
    )
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    output = Path("experiments") / f"model-{settings.openai_model}-{args.split}-{stamp}.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=1) + "\n", "utf-8", newline="\n")

    for name, scores in results.items():
        low, high = scores["ac1_interval"]
        print(
            f"{name:15}  AC@1 {scores['ac1']:.2f} ({low:.2f} to {high:.2f})"
            f"  AC@3 {scores['ac3']:.2f}  MRR {scores['mrr']:.2f}  ${scores['cost_usd']}"
            f"  answered by {scores['answered_by']}, reasons {scores['reasons']},"
            f" gaps {scores['gaps']}, cites history {scores['cites_history']}"
        )
    print(f"embeddings of past incidents ${ledger.total_usd}, wrote {output}")
    return None


if __name__ == "__main__":
    sys.exit(main())
