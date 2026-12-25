"""What an investigation knows, what it concludes, and which conclusions are acceptable.

Code creates every piece of evidence and gives it its ID. The model can only refer to it.
"""

import re
from collections.abc import Collection, Sequence
from typing import Literal

from pydantic import BaseModel, Field

from rootcause.anomaly.analysis import Anomaly

FaultType = Literal["cpu", "memory", "disk", "network_delay", "packet_loss"]
Support = Literal["strong", "moderate", "weak"]
MAX_HYPOTHESES = 5
# How an investigation is carried out. See "Variants" in ARCHITECTURE.md.
Variant = Literal[
    "statistical", "llm_no_rag", "llm_vector_rag", "llm_hybrid_rag", "llm_agentic_rag"
]


class Evidence(BaseModel):
    id: str = ""  # "E-07", see `number`
    kind: Literal["metric", "topology", "history"]
    service: str | None
    observed_at: int | None = None  # Unix time
    summary: str
    values: dict[str, float]  # the only numbers that an explanation may contain
    source: str  # which code produced it, with its arguments


def number(evidence: Sequence[Evidence], start: int = 1) -> list[Evidence]:
    return [
        item.model_copy(update={"id": f"E-{position:02}"})
        for position, item in enumerate(evidence, start)
    ]


class Hypothesis(BaseModel):
    """One suspected service, as the model writes it."""

    service: str
    fault_type: FaultType | None = Field(description="null when the evidence does not show it")
    support: Support = Field(description="how well the evidence supports this")
    reasoning: str = Field(description="two or three sentences")
    supporting: list[str] = Field(description="evidence IDs, at least one")
    contradicting: list[str] = Field(description="IDs of evidence that speaks against it")


class RootCauseAnswer(BaseModel):
    abstained: bool = Field(description="true when the evidence points to no service")
    abstain_reason: str | None
    hypotheses: list[Hypothesis] = Field(description="most likely first, at most 5")
    symptoms: list[str] = Field(description="services that only suffer from the root cause")


class ActionChoice(BaseModel):
    action_id: str
    service: str
    reason: str = Field(description="one sentence")


class Advice(BaseModel):
    summary: str = Field(description="three sentences for the engineer on call")
    actions: list[ActionChoice] = Field(description="most useful first, at most 3")


class Suspect(BaseModel):
    """A suspected service in the result, named by the model or by the statistics."""

    service: str
    score: float  # always the statistical one
    fault_type: FaultType | None = None
    support: Support | None = None  # the statistics make no such claim
    reasoning: str
    supporting: list[str]
    contradicting: list[str] = []


class Gap(BaseModel):
    """A step that failed. The rest of the investigation went on without it."""

    step: str
    code: str


class Result(BaseModel):
    onset: int | None = None
    abstained: bool
    abstain_reason: str | None = None
    answered_by: Literal["statistics", "model"]
    fallback_reason: str | None = None  # why the model's answer was not used
    summary: str | None = None  # written by the model, if at all
    suspects: list[Suspect] = []
    symptoms: list[str] = []
    actions: list[ActionChoice] = []
    evidence: list[Evidence] = []
    anomalies: list[Anomaly] = []
    gaps: list[Gap] = []


# Not part of a name such as "p95" or "E-07". A unit may follow, as in "30s" or "12%".
_NUMBER = re.compile(r"(?<![\w.])(?<![A-Za-z]-)\d[\d,]*(?:\.\d+)?(?:k(?![a-z]))?")


_REFERENCE = re.compile(r"\bE-\d+")


def _round_to(value: float, digits: int) -> float:
    return float(f"{value:.{digits}g}")


def _is_shown_by(written: str, values: Collection[float]) -> bool:
    """Allow honest rounding: 84 for 84.12, or 101000 for 101234, but not 85 or 80."""
    thousands = written.endswith("k")
    text = written.rstrip("k").replace(",", "")
    stated = float(text) * (1000 if thousands else 1)
    decimals = len(text.partition(".")[2])
    digits = max(2, len(text.replace(".", "").strip("0")))
    half_unit = 0.5 * 10**-decimals * (1000 if thousands else 1)
    for value in map(abs, values):
        if abs(stated - value) <= half_unit * (1 + 1e-9):
            return True
        if _round_to(value, digits) == stated:
            return True
    return False


def wrong_numbers(text: str, evidence: Collection[Evidence]) -> list[str]:
    """Numbers in the text that no value of this evidence explains."""
    values = [value for item in evidence for value in item.values.values()]
    return [n for n in _NUMBER.findall(text) if not _is_shown_by(n, values)]


def _wrong_references(text: str, allowed: Collection[str]) -> list[str]:
    """Evidence that the text mentions although it may not."""
    return sorted(set(_REFERENCE.findall(text)) - set(allowed))


def check_answer(
    answer: RootCauseAnswer, evidence: Sequence[Evidence], services: Collection[str]
) -> list[str]:
    """Everything that is wrong, in words the model can act on. Empty means accepted.

    This catches invented references, services and numbers. It cannot tell whether the
    reasoning is right.
    """
    if answer.abstained:
        if answer.hypotheses or not answer.abstain_reason:
            return ["an abstention needs a reason and no hypotheses"]
        return [
            f"abstain_reason: {n} is not a value of any evidence"
            for n in wrong_numbers(answer.abstain_reason, evidence)
        ] + [
            f"abstain_reason: evidence {name!r} does not exist"
            for name in _wrong_references(answer.abstain_reason, [item.id for item in evidence])
        ]

    problems = []
    if not 1 <= len(answer.hypotheses) <= MAX_HYPOTHESES:
        problems.append(f"give between 1 and {MAX_HYPOTHESES} hypotheses, or abstain")
    named = [hypothesis.service for hypothesis in answer.hypotheses]
    if len(set(named)) < len(named):
        problems.append("name each service in only one hypothesis")
    problems += [f"unknown service {name!r}" for name in {*named, *answer.symptoms} - {*services}]

    known = {item.id: item for item in evidence}
    for hypothesis in answer.hypotheses:
        label = f"hypothesis {hypothesis.service!r}"
        cited = {*hypothesis.supporting, *hypothesis.contradicting}
        problems += [f"{label}: evidence {name!r} does not exist" for name in cited - {*known}]
        problems += [
            f"{label}: evidence {name!r} cannot be both supporting and contradicting"
            for name in {*hypothesis.supporting} & {*hypothesis.contradicting}
        ]
        problems += [
            f"{label}: the reasoning mentions {name}, which this hypothesis does not cite"
            for name in _wrong_references(hypothesis.reasoning, cited)
        ]
        support = [known[name] for name in hypothesis.supporting if name in known]
        if not any(item.service == hypothesis.service for item in support):
            problems.append(f"{label}: no supporting evidence is about this service")
        problems += [
            f"{label}: {n} is not a value of the evidence it cites"
            for n in wrong_numbers(
                hypothesis.reasoning, [known[name] for name in cited if name in known]
            )
        ]
    return sorted(problems)


def check_advice(
    advice: Advice,
    evidence: Sequence[Evidence],
    suspects: Collection[str],
    actions: Collection[str],
) -> list[str]:
    problems = [
        f"{n} is not a value of any evidence"
        for text in (advice.summary, *(choice.reason for choice in advice.actions))
        for n in wrong_numbers(text, evidence)
    ]
    problems += [
        f"evidence {name!r} does not exist"
        for text in (advice.summary, *(choice.reason for choice in advice.actions))
        for name in _wrong_references(text, [item.id for item in evidence])
    ]
    for choice in advice.actions:
        if choice.action_id not in actions:
            problems.append(f"action {choice.action_id!r} is not approved")
        if choice.service not in suspects:
            problems.append(f"{choice.service!r} is not a suspected service")
    return problems
