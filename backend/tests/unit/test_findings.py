from typing import Any

import pytest

from rootcause.anomaly.analysis import Anomaly
from rootcause.investigation.findings import (
    ActionChoice,
    Advice,
    Evidence,
    Hypothesis,
    RootCauseAnswer,
    check_advice,
    check_answer,
    wrong_numbers,
)
from rootcause.investigation.runbooks import approved_actions, choose_actions

SERVICES = ("cart", "frontend", "redis")
EVIDENCE = [
    Evidence(
        id="E-01",
        kind="metric",
        service="cart",
        summary="cart cpu",
        values={"score": 84.12, "bytes": 101_234.0, "share": 0.5},
        source="test",
    ),
    Evidence(
        id="E-02",
        kind="metric",
        service="frontend",
        summary="frontend latency",
        values={"score": 7.0},
        source="test",
    ),
]


def hypothesis(**changes: Any) -> Hypothesis:
    fields: dict[str, Any] = {
        "service": "cart",
        "fault_type": "cpu",
        "support": "strong",
        "reasoning": "The CPU score is 84.",
        "supporting": ["E-01"],
        "contradicting": [],
    }
    return Hypothesis(**(fields | changes))


def answer(*hypotheses: Hypothesis, **changes: Any) -> RootCauseAnswer:
    fields: dict[str, Any] = {
        "abstained": False,
        "abstain_reason": None,
        "hypotheses": list(hypotheses),
        "symptoms": [],
    }
    return RootCauseAnswer(**(fields | changes))


@pytest.mark.parametrize(
    "text",
    [
        "score 84",
        "score 84.1",
        "score 84.12, as E-01 shows",
        "101,234 bytes",
        "101000 bytes",
        "101k bytes",
        "0.5 of it",
        "84s",
        "p95 and http2 are names",
        "ninety",  # known limit: words are not checked
    ],
)
def test_true_numbers_pass(text: str) -> None:
    assert wrong_numbers(text, EVIDENCE) == []


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        ("score 85", ["85"]),
        ("score 84.2", ["84.2"]),
        ("score 80", ["80"]),
        ("900ms slower", ["900"]),
        ("102k bytes", ["102k"]),
        ("rose from 84 to 840", ["840"]),
    ],
)
def test_planted_numbers_are_found(text: str, wrong: list[str]) -> None:
    assert wrong_numbers(text, EVIDENCE) == wrong


def test_a_sound_answer_is_accepted() -> None:
    second = hypothesis(
        service="frontend", supporting=["E-02"], contradicting=["E-01"], reasoning="7, not 84."
    )
    assert check_answer(answer(hypothesis(), second), EVIDENCE, SERVICES) == []


@pytest.mark.parametrize(
    ("given", "problem"),
    [
        (answer(hypothesis(supporting=["E-01", "E-99"])), "'E-99' does not exist"),
        (answer(hypothesis(contradicting=["E-99"])), "'E-99' does not exist"),
        (answer(hypothesis(reasoning="The score is 900.")), "900 is not a value"),
        # True, but it belongs to evidence that this hypothesis does not cite.
        (answer(hypothesis(reasoning="The frontend has 7.")), "7 is not a value"),
        (answer(hypothesis(supporting=[])), "no supporting evidence"),
        (answer(hypothesis(reasoning="See E-02.")), "mentions E-02"),
        (answer(hypothesis(contradicting=["E-01"])), "both supporting and contradicting"),
        (answer(abstained=True, abstain_reason="See E-99."), "'E-99' does not exist"),
        (answer(hypothesis(supporting=["E-02"], reasoning="")), "no supporting evidence"),
        (answer(hypothesis(service="payments")), "unknown service 'payments'"),
        (answer(hypothesis(), symptoms=["payments"]), "unknown service 'payments'"),
        (answer(hypothesis(), hypothesis()), "only one hypothesis"),
        (answer(), "between 1 and 5"),
        (answer(hypothesis(), abstained=True, abstain_reason="unsure"), "no hypotheses"),
        (answer(abstained=True), "needs a reason"),
        (answer(abstained=True, abstain_reason="only 3 metrics"), "3 is not a value"),
    ],
)
def test_unsound_answers_are_rejected(given: RootCauseAnswer, problem: str) -> None:
    problems = check_answer(given, EVIDENCE, SERVICES)
    assert any(problem in text for text in problems), problems


def test_advice_is_limited_to_approved_actions_and_suspects() -> None:
    def advice(action: str, service: str, summary: str = "Score 84.") -> Advice:
        choice = ActionChoice(action_id=action, service=service, reason="It fits.")
        return Advice(summary=summary, actions=[choice])

    def problems(given: Advice) -> list[str]:
        return check_advice(given, EVIDENCE, ["cart"], approved_actions())

    assert problems(advice("relieve-cpu", "cart")) == []
    assert "not approved" in problems(advice("delete-everything", "cart"))[0]
    assert "not a suspected" in problems(advice("relieve-cpu", "redis"))[0]
    assert "99 is not" in problems(advice("relieve-cpu", "cart", "Down for 99 s."))[0]
    assert "'E-99' does not" in problems(advice("relieve-cpu", "cart", "See E-99."))[0]
    assert problems(advice("relieve-cpu", "cart", "See E-01.")) == []


def test_rules_choose_actions_by_the_strongest_change() -> None:
    anomalies = [
        Anomaly("cart", "mem", 5.0, 1.0, 2.0, None),
        Anomaly("cart", "cpu", 9.0, 1.0, 2.0, None),
        Anomaly("redis", "mem", 99.0, 1.0, 2.0, None),
        Anomaly("frontend", "workload", 9.0, 1.0, 2.0, None),
    ]
    chosen = [choice.action_id for choice in choose_actions("cart", anomalies)]
    assert chosen == ["relieve-cpu", "roll-back-release"]
    # No approved action treats a change in request load.
    assert choose_actions("frontend", anomalies) == []
    assert choose_actions("unknown", anomalies) == []
