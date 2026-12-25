"""Compare ways to search past incidents: `uv run python -m rootcause.evaluation.retrieval`.

Without `--pay` it compares the free methods. With it, texts that were never embedded
before are embedded once and kept in `data/cache`, so a second run costs nothing.

What counts as relevant is our own definition and not a label of the dataset: grade 2 for
the same kind of fault, grade 1 for the same service with another fault.
"""

import argparse
import hashlib
import json
import random
import sys
import time
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np

from rootcause.anomaly.analysis import analyze
from rootcause.core.aio import run
from rootcause.core.config import get_settings
from rootcause.core.logging import configure_logging
from rootcause.evaluation import statistics
from rootcause.evaluation.knowledge import FAULTS, Entry, past_incidents
from rootcause.evaluation.scoring import grouped_interval, ndcg_at
from rootcause.llm.client import EMBEDDING_MODEL, ModelClient, create_model_client
from rootcause.llm.errors import ModelNotConfiguredError
from rootcause.llm.ledger import MemoryLedger
from rootcause.retrieval.search import Method, PastIncident, Question, search
from rootcause.retrieval.symptoms import Symptoms, describe_symptoms

K = 5
SHUFFLES = 200
BATCH = 100
EMBEDDING_LIMIT_USD = Decimal("0.01")
METHODS: dict[str, tuple[Method, bool]] = {
    "keyword": ("keyword", False),
    "keyword_reranked": ("keyword", True),
    "vector": ("vector", False),
    "vector_reranked": ("vector", True),
    "hybrid": ("hybrid", False),
    "hybrid_reranked": ("hybrid", True),
}

Vectors = Mapping[str, Sequence[float]]  # by text


class MemoryLibrary:
    """The same search as in the database, without one."""

    def __init__(self, incidents: Sequence[PastIncident], vectors: Vectors) -> None:
        self._incidents = list(incidents)
        self._vectors = vectors

    async def incidents(self) -> list[PastIncident]:
        return self._incidents

    async def nearest(self, vector: Sequence[float], limit: int) -> list[uuid.UUID]:
        closest = {
            incident.id: max(
                float(np.dot(vector, self._vectors[text])) for text in incident.sections.values()
            )
            for incident in self._incidents
            if all(text in self._vectors for text in incident.sections.values())
        }
        return sorted(closest, key=lambda key: -closest[key])[:limit]


def library_for(case: statistics.Case, entries: Sequence[Entry], vectors: Vectors) -> MemoryLibrary:
    """Hide the whole experiment: its repetitions are nearly copies of this case.

    For validation cases this hides nothing, because no experiment is in both splits.
    """
    own = (case.service, FAULTS[case.fault][0])
    return MemoryLibrary(
        [
            entry.incident
            for entry in entries
            if (entry.incident.root_cause_service, entry.incident.fault_type) != own
        ],
        vectors,
    )


class EmbeddingCache:
    def __init__(self, directory: Path) -> None:
        self._path = directory / f"{EMBEDDING_MODEL}.json"
        self._known: dict[str, list[float]] = (
            json.loads(self._path.read_text("utf-8")) if self._path.exists() else {}
        )

    @staticmethod
    def _key(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    def vectors(self, texts: Collection[str]) -> dict[str, list[float]]:
        """Those that are known already."""
        return {t: self._known[self._key(t)] for t in texts if self._key(t) in self._known}

    async def complete(
        self, texts: Collection[str], model: ModelClient, ledger: MemoryLedger
    ) -> dict[str, list[float]]:
        missing = sorted({text for text in texts if self._key(text) not in self._known})
        for start in range(0, len(missing), BATCH):
            batch = missing[start : start + BATCH]
            for text, vector in zip(
                batch, await model.embed(batch, "embedding", ledger), strict=True
            ):
                self._known[self._key(text)] = vector
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._known), "utf-8")
        return self.vectors(texts)


@dataclass(frozen=True)
class Query:
    case: statistics.Case
    symptoms: Symptoms

    def grade(self, incident: PastIncident) -> int:
        if incident.fault_type == FAULTS[self.case.fault][0]:
            return 2
        return int(incident.root_cause_service == self.case.service)


def make_queries(cases: Sequence[statistics.Case]) -> list[Query]:
    """Cases without an alarm lead to no search, so there is nothing to score."""
    analyses = [(case, analyze(case.frame)) for case in cases]
    return [
        Query(case, describe_symptoms(analysis.anomalies))
        for case, analysis in analyses
        if analysis.onset is not None
    ]


def score_ranking(grades: Sequence[int], available: Sequence[int]) -> dict[str, float]:
    """`grades` in the order of the result, `available` of everything that could be found."""
    hits = sum(grade > 0 for grade in grades[:K])

    def reciprocal(minimum: int) -> float:
        return next((1 / rank for rank, g in enumerate(grades, start=1) if g >= minimum), 0.0)

    return {
        "precision": hits / K,
        "recall": hits / sum(grade > 0 for grade in available),
        "mrr": reciprocal(1),
        "mrr_same_fault": reciprocal(2),
        "ndcg": ndcg_at(K, grades, available),
    }


async def evaluate(
    queries: Sequence[Query],
    entries: Sequence[Entry],
    vectors: Vectors,
    methods: Mapping[str, tuple[Method, bool]] = METHODS,
) -> dict[str, dict[str, Any]]:
    async def embed(text: str) -> list[float]:
        return list(vectors[text])

    shuffler = random.Random(0)  # noqa: S311
    rows: dict[str, list[dict[str, float]]] = {name: [] for name in ("random", *methods)}
    for query in queries:
        library = library_for(query.case, entries, vectors)
        available = [query.grade(incident) for incident in await library.incidents()]
        shuffles = [
            score_ranking(shuffler.sample(available, len(available)), available)
            for _ in range(SHUFFLES)
        ]
        rows["random"].append(
            {name: float(np.mean([s[name] for s in shuffles])) for name in shuffles[0]}
        )
        for name, (method, rerank) in methods.items():
            question = Question(query.symptoms.text, query.symptoms.pattern if rerank else None)
            found = await search(library, question, method, embed)
            rows[name].append(score_ranking([query.grade(i) for i in found], available))
    pairs = [f"{query.case.service}/{query.case.fault}" for query in queries]
    return {
        name: {metric: float(np.mean([s[metric] for s in scores])) for metric in scores[0]}
        | {"ndcg_interval": grouped_interval([s["ndcg"] for s in scores], pairs)}
        for name, scores in rows.items()
    }


def main() -> str | None:
    parser = argparse.ArgumentParser(prog="python -m rootcause.evaluation.retrieval")
    parser.add_argument("--split", choices=["development", "validation"], default="development")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--pay", action="store_true", help="embed new texts, which costs money")
    args = parser.parse_args()

    cases = statistics.load_cases(args.data_dir, "re1-ob")
    entries = past_incidents([case for case in cases if case.split == "development"])
    chosen = [case for case in cases if case.split == args.split]
    queries = make_queries(chosen)
    texts = {query.symptoms.text for query in queries}
    texts |= {text for entry in entries for text in entry.incident.sections.values()}

    cache = EmbeddingCache(args.data_dir / "cache")
    ledger = MemoryLedger(EMBEDDING_LIMIT_USD)
    vectors = cache.vectors(texts)
    print(f"{len(texts) - len(vectors)} of {len(texts)} texts have no embedding yet")
    if args.pay:
        try:
            model = create_model_client(get_settings())
        except ModelNotConfiguredError as error:
            return str(error)
        configure_logging("ERROR")
        vectors = run(cache.complete(texts, model, ledger))
    complete = len(vectors) == len(texts)
    methods = {n: m for n, m in METHODS.items() if complete or m[0] == "keyword"}
    if not complete:
        print("So only the free methods are compared. --pay adds the others, for at most $0.01.")

    results = run(evaluate(queries, entries, vectors, methods))
    report = (
        {
            "split": args.split,
            "k": K,
            "cases": len(chosen),
            "queries": len(queries),
            "past_incidents": len(entries),
            "embedding_model": EMBEDDING_MODEL if complete else None,
            "cost_usd": str(ledger.total_usd),
        }
        | statistics.provenance(args.data_dir, "re1-ob")
        | {"results": results}
    )
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    output = Path("experiments") / f"retrieval-{args.split}-{stamp}.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=1) + "\n", "utf-8", newline="\n")

    print(f"{len(queries)} searches in {len(entries)} past incidents")
    print(f"{'':17}  P@5   R@5   MRR   NDCG@5               MRR, same fault")
    for name, scores in results.items():
        low, high = scores["ndcg_interval"]
        print(
            f"{name:17}  {scores['precision']:.2f}  {scores['recall']:.2f}  {scores['mrr']:.2f}"
            f"  {scores['ndcg']:.2f} ({low:.2f} to {high:.2f})  {scores['mrr_same_fault']:.2f}"
        )
    print(f"spent ${ledger.total_usd}, wrote {output}")
    return None


if __name__ == "__main__":
    sys.exit(main())
