import json
from decimal import Decimal

import pytest

from rootcause.evaluation.model import evaluate, select_cases, summarize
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
