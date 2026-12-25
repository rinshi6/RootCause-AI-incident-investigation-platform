"""Compare the variants: `uv run python -m rootcause.evaluation.model`.

Without `--pay` it only shows what a run may cost at most. Test cases are not offered here:
`rootcause.evaluation.final` scores them once.

Every finished investigation is kept in `data/cache`. Running the same command again repeats
nothing that is already paid for, as long as the code, the prompts and the model are the same.
"""

import argparse
import asyncio
import hashlib
import json
import sys
import time
import uuid
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Any, get_args

import numpy as np
from pydantic import BaseModel, ConfigDict

from rootcause.core.aio import run
from rootcause.core.config import Settings, get_settings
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
# The simplest one first. The plan in docs/06-evaluation.md uses this order.
MODEL_VARIANTS: tuple[Variant, ...] = tuple(v for v in get_args(Variant) if v != BASELINE)
CLOSE = 0.02  # a smaller lead in MRR does not justify a more complicated variant
# Trouble on the way to the model says nothing about the method, so such a case is repeated.
INTERRUPTED = {"model_unavailable", "model_rejected"}
# Everything that decides an answer. If any of it changes, stored answers are not used.
DECIDES = ("anomaly", "investigation", "llm", "retrieval", "evaluation/knowledge.py")


class Claim(BaseModel):
    """What the model says about one service, with the evidence it cites, for human review."""

    model_config = ConfigDict(frozen=True)

    service: str
    support: str | None
    reasoning: str
    evidence: tuple[str, ...]


class Outcome(BaseModel):
    model_config = ConfigDict(frozen=True)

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
    input_tokens: int
    output_tokens: int
    rejected: int  # answers that broke a rule
    claims: tuple[Claim, ...]

    @property
    def interrupted(self) -> bool:
        codes = {self.reason, *(gap.partition(": ")[2] for gap in self.gaps)}
        return bool(codes & INTERRUPTED)


class OutcomeStore:
    """Finished investigations on disk, so that an interrupted run can continue.

    The files name the case and contain the answer. They stay in the ignored data folder.
    """

    def __init__(self, directory: Path, settings: dict[str, str]) -> None:
        self._directory = directory
        self._settings = settings

    def _path(self, case_id: str, variant: Variant) -> Path:
        key = json.dumps(self._settings | {"case": case_id, "variant": variant}, sort_keys=True)
        return self._directory / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"

    def load(self, case_id: str, variant: Variant) -> Outcome | None:
        path = self._path(case_id, variant)
        return Outcome.model_validate_json(path.read_text("utf-8")) if path.exists() else None

    def save(self, outcome: Outcome) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._path(outcome.case_id, outcome.variant)
        partial = path.with_suffix(".part")
        partial.write_text(outcome.model_dump_json(indent=1), "utf-8")
        partial.replace(path)  # a crash never leaves half a file


class _Counter(NoRecorder):
    checks = 0

    async def started(self, step: str) -> uuid.UUID:
        self.checks += step == "verify"
        return await super().started(step)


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
    counter = _Counter()
    context = Context(case, variant, model, ledger, counter, library)
    started = time.monotonic()
    result = await run_workflow(build_workflow(), context)
    history = {item.id for item in result.evidence if item.kind == "history"}
    texts = {item.id: item.summary for item in result.evidence}
    accepted = result.answered_by == "model"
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
        input_tokens=sum(receipt.usage.input_tokens for receipt in ledger.receipts),
        output_tokens=sum(receipt.usage.output_tokens for receipt in ledger.receipts),
        rejected=counter.checks - accepted if counter.checks else 0,
        claims=tuple(
            Claim(
                service=suspect.service,
                support=suspect.support,
                reasoning=suspect.reasoning,
                evidence=tuple(
                    f"{name}: {texts[name]}"
                    for name in (*suspect.supporting, *suspect.contradicting)
                ),
            )
            for suspect in result.suspects
            if accepted
        ),
    )


async def evaluate(
    cases: Sequence[statistics.Case],
    variants: Sequence[Variant],
    model: ModelClient,
    limit_usd: Decimal,
    entries: Sequence[Entry] = (),
    vectors: Vectors = MappingProxyType({}),
    store: OutcomeStore | None = None,
    budget_usd: Decimal | None = None,
) -> list[Outcome]:
    """Every variant on the same cases. The statistics are always included and cost nothing.

    A case is left out if the model could not be reached, or if it might exceed the budget of
    the whole run. The caller has to compare the number of outcomes.
    """
    slots = asyncio.Semaphore(PARALLEL)
    booked = Decimal(0)  # the real cost of finished cases, and the limit of running ones

    async def one(case: statistics.Case, variant: Variant) -> Outcome | None:
        nonlocal booked
        paid = variant != BASELINE
        if paid and store and (known := store.load(case.case_id, variant)):
            return known
        async with slots:
            limit = limit_usd if paid else Decimal(0)
            if budget_usd is not None and booked + limit > budget_usd:
                return None
            booked += limit
            library = library_for(case, entries, vectors)
            outcome = await evaluate_case(case, variant, model, limit_usd, library)
            booked += outcome.cost_usd - limit
            if outcome.interrupted:
                return None
            if paid and store:
                store.save(outcome)
            return outcome

    everything = dict.fromkeys((BASELINE, *variants))
    found = await asyncio.gather(*(one(c, variant) for c in cases for variant in everything))
    return [outcome for outcome in found if outcome is not None]


def _by_support(own: Sequence[Outcome]) -> dict[str, dict[str, int]]:
    """How often the first suspect is right, for each word the model used about its support."""
    counts: dict[str, dict[str, int]] = {}
    for outcome in own:
        if outcome.claims and (word := outcome.claims[0].support):
            count = counts.setdefault(word, {"cases": 0, "right": 0})
            count["cases"] += 1
            count["right"] += outcome.rank == 1
    return counts


def _summarize_variant(own: Sequence[Outcome], baseline: Sequence[Outcome]) -> dict[str, Any]:
    ranks = [o.rank for o in own]
    hits = [rank == 1 for rank in ranks]
    pairs = [o.pair for o in own]
    return {
        # What a user gets, so answers that fell back to the statistics are included.
        "ac1": accuracy_at(1, ranks),
        "ac3": accuracy_at(3, ranks),
        "ac5": accuracy_at(5, ranks),
        "mrr": mean_reciprocal_rank(ranks),
        "ac1_interval": grouped_interval(hits, pairs),
        "p_value_vs_statistical": paired_p_value(hits, [o.rank == 1 for o in baseline], pairs),
        "answered_by": dict(Counter(o.answered_by for o in own)),
        "reasons": dict(Counter(o.reason for o in own if o.reason)),
        "gaps": dict(Counter(gap for o in own for gap in o.gaps)),
        "cites_history": sum(o.cites_history for o in own),
        "cost_usd": str(sum((o.cost_usd for o in own), Decimal(0))),
        "calls_per_case": float(np.mean([o.calls for o in own])),
        "tokens_per_case": {
            "input": float(np.mean([o.input_tokens for o in own])),
            "output": float(np.mean([o.output_tokens for o in own])),
        },
        "rejected_answers": sum(o.rejected for o in own),
        "right_by_support": _by_support(own),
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


def choose_variant(results: dict[str, Any]) -> Variant:
    """The rule from docs/06-evaluation.md: highest MRR, but the simpler one if it is close."""
    best = max(results[name]["mrr"] for name in MODEL_VARIANTS)
    return next(name for name in MODEL_VARIANTS if results[name]["mrr"] >= best - CLOSE)


def run_variants(
    cases: Sequence[statistics.Case],
    variants: Sequence[Variant],
    settings: Settings,
    data_dir: Path,
    limit_usd: Decimal,
    budget_usd: Decimal,
) -> dict[str, Any]:
    """Make the paid calls and return the content of a result file."""
    model = create_model_client(settings)
    configure_logging("ERROR")
    # Always from this dataset: only its development cases may become past incidents.
    entries = past_incidents(
        [c for c in statistics.load_cases(data_dir, "re1-ob") if c.split == "development"]
    )
    ledger = MemoryLedger(EMBEDDING_LIMIT_USD)
    store = OutcomeStore(
        data_dir / "cache" / "outcomes",
        {
            "model": settings.openai_model,
            "effort": settings.openai_effort,
            "limit_usd": str(limit_usd),
            "code": statistics.code_sha256(*DECIDES),
        },
    )

    async def work() -> list[Outcome]:
        vectors: Vectors = {}
        if set(variants) - {"llm_no_rag"}:
            texts = {text for entry in entries for text in entry.incident.sections.values()}
            vectors = await EmbeddingCache(data_dir / "cache").complete(texts, model, ledger)
        return await evaluate(
            cases, variants, model, limit_usd, entries, vectors, store, budget_usd
        )

    outcomes = run(work())
    missing = len(cases) * (1 + len(set(variants))) - len(outcomes)
    if missing:
        raise IncompleteRunError(
            f"{missing} investigations are missing, because the budget is used up or the model "
            "could not be reached. The others are kept: run the same command again."
        )
    return {
        "cases": len(cases),
        "model": settings.openai_model,
        "effort": settings.openai_effort,
        "limit_usd": str(limit_usd),
        "past_incidents": len(entries),
        "embedding_cost_usd": str(ledger.total_usd),
        "prompts": {"root_cause": ROOT_CAUSE, "history": HISTORY, "advice": ADVICE},
        "results": summarize(outcomes),
    }


class IncompleteRunError(Exception):
    pass


def show(results: dict[str, Any]) -> None:
    for name, scores in results.items():
        low, high = scores["ac1_interval"]
        print(
            f"{name:15}  AC@1 {scores['ac1']:.2f} ({low:.2f} to {high:.2f})"
            f"  AC@3 {scores['ac3']:.2f}  MRR {scores['mrr']:.3f}"
            f"  p {scores['p_value_vs_statistical']:.3f}  ${scores['cost_usd']}"
            f"  answered by {scores['answered_by']}, reasons {scores['reasons']},"
            f" gaps {scores['gaps']}, rejected {scores['rejected_answers']},"
            f" cites history {scores['cites_history']}"
        )


def write_report(output: Path, report: dict[str, Any]) -> None:
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=1) + "\n", "utf-8", newline="\n")
    print(f"wrote {output}")


def add_cost_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument(
        "--limit-usd", type=Decimal, default=Decimal("0.02"), help="per case and variant"
    )
    parser.add_argument(
        "--budget-usd", type=Decimal, default=Decimal("0.20"), help="for the whole run"
    )
    parser.add_argument("--pay", action="store_true", help="make real, paid calls")


def main() -> str | None:
    parser = argparse.ArgumentParser(prog="python -m rootcause.evaluation.model")
    parser.add_argument("--split", choices=["development", "validation"], default="development")
    parser.add_argument("--cases", type=int, help="only this many, spread over the experiments")
    parser.add_argument(
        "--variants", nargs="+", choices=MODEL_VARIANTS, default=list(MODEL_VARIANTS)
    )
    add_cost_arguments(parser)
    args = parser.parse_args()
    if args.cases is not None and args.cases < 1:
        return "--cases must be at least 1"

    settings = get_settings()
    cases = select_cases(statistics.load_cases(args.data_dir, "re1-ob"), args.split, args.cases)
    print(
        f"{len(cases)} {args.split} cases with {settings.openai_model}: {', '.join(args.variants)}"
    )
    print(f"This costs at most ${args.budget_usd + EMBEDDING_LIMIT_USD}.")
    if not args.pay:
        print("Nothing was sent. Add --pay to run it.")
        return None
    try:
        report = run_variants(
            cases, args.variants, settings, args.data_dir, args.limit_usd, args.budget_usd
        )
    except (ModelNotConfiguredError, IncompleteRunError) as error:
        return str(error)
    show(report["results"])
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    write_report(
        Path("experiments") / f"model-{settings.openai_model}-{args.split}-{stamp}.json",
        {"split": args.split} | statistics.provenance(args.data_dir, "re1-ob") | report,
    )
    if args.split == "validation" and set(args.variants) == set(MODEL_VARIANTS):
        print(f"chosen for the final evaluation: {choose_variant(report['results'])}")
    return None


if __name__ == "__main__":
    sys.exit(main())
