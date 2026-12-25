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


async def test_model_and_statistics_are_scored_on_the_same_cases() -> None:
    server = FakeOpenAI(answer(), advice())
    client = ModelClient(server.api, "gpt-6-luna")
    (outcome,) = await evaluate([labelled("case-1")], client, Decimal("0.05"))
    assert (outcome.model_rank, outcome.statistics_rank) == (1, None)
    assert (outcome.answered_by, outcome.calls) == ("model", 2)

    # The data gives neither the label nor the dataset away.
    sent = json.dumps(server.requests[0]["input"]).lower()
    assert not any(word in sent for word in ("case-1", "re1", "rcaeval", "loss", "development"))

    # An invalid answer counts as what the user gets: the statistical ranking.
    failing = ModelClient(FakeOpenAI(completed("{}")).api, "gpt-6-luna")
    (fallback,) = await evaluate([labelled("case-2")], failing, Decimal("0.05"))
    assert (fallback.model_rank, fallback.answered_by) == (None, "statistics")

    result = summarize([outcome, fallback])
    assert (result["model"]["ac1"], result["statistics"]["ac1"]) == (0.5, 0)
    assert result["reasons"] == {"model_output_invalid": 1}
    assert Decimal(result["cost_usd"]) == outcome.cost_usd + fallback.cost_usd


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
