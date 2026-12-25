import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest

from rootcause.evaluation import final, review
from rootcause.evaluation.model import (
    OutcomeStore,
    choose_variant,
    evaluate,
    select_cases,
    summarize,
)
from rootcause.evaluation.statistics import Case
from rootcause.llm.client import ModelClient

from ..fake_openai import FakeOpenAI, completed
from .test_workflow import ONSET, advice, answer, make_case


def labelled(case_id: str, service: str = "productcatalogservice", fault: str = "loss") -> Case:
    return Case(case_id, "development", service, fault, ONSET, make_case().frame)


async def test_variants_are_scored_on_the_same_cases() -> None:
    server = FakeOpenAI(answer(), advice())
    client = ModelClient(server.api, "gpt-6-luna")
    limit = Decimal("0.05")
    outcomes = await evaluate([labelled("case-1")], ["llm_no_rag"], client, limit)
    assert [(o.variant, o.rank) for o in outcomes] == [("statistical", None), ("llm_no_rag", 1)]
    assert [(o.answered_by, o.calls) for o in outcomes] == [("statistics", 0), ("model", 2)]

    # The data gives neither the label nor the dataset away.
    sent = json.dumps(server.requests[0]["input"]).lower()
    assert not any(word in sent for word in ("case-1", "re1", "rcaeval", "loss", "development"))

    # An invalid answer counts as what the user gets: the statistical ranking.
    failing = ModelClient(FakeOpenAI(completed("{}")).api, "gpt-6-luna")
    outcomes += await evaluate([labelled("case-2")], ["llm_no_rag"], failing, limit)
    assert (outcomes[-1].rank, outcomes[-1].answered_by) == (None, "statistics")

    result = summarize(outcomes)
    assert (result["llm_no_rag"]["ac1"], result["statistical"]["ac1"]) == (0.5, 0)
    assert result["llm_no_rag"]["reasons"] == {"model_output_invalid": 1}
    assert Decimal(result["llm_no_rag"]["cost_usd"]) == sum(o.cost_usd for o in outcomes)
    assert Decimal(result["statistical"]["cost_usd"]) == 0


@pytest.mark.parametrize(("count", "expected"), [(None, 6), (3, 3), (99, 6)])
def test_a_small_sample_covers_different_experiments(count: int | None, expected: int) -> None:
    cases = [
        labelled(f"{service}-{run}", service)
        for service in ("adservice", "cartservice", "redis")
        for run in (1, 2)
    ]
    chosen = select_cases(cases, "development", count)
    assert len(chosen) == expected
    assert len({case.service for case in chosen}) == 3
    assert select_cases(cases, "validation", count) == []


def scores(**mrr: float) -> dict[str, Any]:
    names = ("llm_no_rag", "llm_vector_rag", "llm_hybrid_rag", "llm_agentic_rag")
    return {name: {"mrr": mrr.get(name, 0.5)} for name in names}


async def test_an_interrupted_run_continues_where_it_stopped(tmp_path: Path) -> None:
    store = OutcomeStore(tmp_path, {"model": "gpt-6-luna"})
    cases = [labelled("case-1"), labelled("case-2")]
    limit = Decimal("0.05")

    async def attempt(*replies: Any, budget: str = "1") -> tuple[int, int]:
        server = FakeOpenAI(*replies)

        async def no_wait(_: float) -> None: ...

        client = ModelClient(server.api, "gpt-6-luna", sleep=no_wait)
        found = await evaluate(
            cases, ["llm_no_rag"], client, limit, store=store, budget_usd=Decimal(budget)
        )
        return sum(o.variant != "statistical" for o in found), len(server.requests)

    # An investigation that might not fit into the budget is not started.
    assert await attempt(budget="0.04") == (0, 0)
    # A server that is down says nothing about the method, so nothing is kept.
    finished, _ = await attempt(*(httpx2.Response(500) for _ in range(20)))
    assert finished == 0
    assert store.load("case-1", "llm_no_rag") is None

    first = [labelled("case-1")]
    server = FakeOpenAI(answer(), advice())
    client = ModelClient(server.api, "gpt-6-luna")
    (_, outcome) = await evaluate(first, ["llm_no_rag"], client, limit, store=store)
    assert (outcome.rank, outcome.rejected, outcome.input_tokens) == (1, 0, 2000)
    assert outcome.claims[0].evidence

    # Only the second case is paid for now, and then nothing at all.
    assert await attempt(answer(), advice()) == (2, 2)
    assert await attempt() == (2, 0)
    # Another model, prompt or version of the code has its own answers.
    assert OutcomeStore(tmp_path, {"model": "other"}).load("case-1", "llm_no_rag") is None


def test_the_simpler_variant_wins_when_it_is_close() -> None:
    assert choose_variant(scores(llm_agentic_rag=0.9)) == "llm_agentic_rag"
    assert choose_variant(scores(llm_agentic_rag=0.519)) == "llm_no_rag"
    assert choose_variant(scores(llm_hybrid_rag=0.8, llm_agentic_rag=0.81)) == "llm_hybrid_rag"


def test_the_final_evaluation_follows_the_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    changed = dict.fromkeys(("diff", "status"), "")
    monkeypatch.setattr(final, "_git", lambda command, *_: changed[command])
    output = tmp_path / "final.json"
    final.check_plan(output)
    for command, message in (("diff", "methods changed"), ("status", "commit the plan")):
        changed[command] = "backend/src/rootcause/anomaly/detectors.py"
        with pytest.raises(final.PlanError, match=message):
            final.check_plan(output)
        changed[command] = ""
    output.write_text("{}")
    with pytest.raises(final.PlanError, match="already scored"):
        final.check_plan(output)

    def compared(time: str, cases: int, results: dict[str, Any]) -> None:
        path = tmp_path / f"model-gpt-6-luna-validation-20261226-{time}.json"
        path.write_text(json.dumps({"cases": cases, "results": results}), "utf-8")

    compared("100000", 5, scores(llm_agentic_rag=1.0))
    with pytest.raises(final.PlanError, match="compare all variants"):
        final.chosen_variant(tmp_path)
    compared("090000", 25, scores(llm_vector_rag=0.8))
    assert final.chosen_variant(tmp_path) == "llm_vector_rag"


async def test_people_judge_explanations_without_knowing_the_result(tmp_path: Path) -> None:
    client = ModelClient(FakeOpenAI(answer(), advice()).api, "gpt-6-luna")
    store = OutcomeStore(tmp_path / "outcomes", {})
    await evaluate([labelled("case-1")], ["llm_no_rag"], client, Decimal("0.05"), store=store)
    table = tmp_path / "eval" / "review.csv"
    others = tmp_path / "others.csv"
    assert review.make(tmp_path / "outcomes", others, 30, "llm_vector_rag") == 0
    assert review.make(tmp_path / "outcomes", table, 30, "llm_no_rag") == 1
    text = table.read_text("utf-8-sig")
    assert "E-0" in text
    assert not any(word in text for word in ("case-1", "rank", "loss"))
    with pytest.raises(ValueError, match="exists"):
        review.make(tmp_path / "outcomes", table, 30, "llm_no_rag")

    with pytest.raises(ValueError, match="use only"):
        review.score(table)
    lines = text.rstrip().rsplit(",,", 1)
    table.write_text(f"{lines[0]},Unsupported,\n", "utf-8-sig")
    assert review.score(table)["unsupported_rate"] == 1.0
