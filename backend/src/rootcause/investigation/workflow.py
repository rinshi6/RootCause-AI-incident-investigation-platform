"""The investigation as a graph of small steps.

LangGraph saves the state after every step. After a crash, another worker continues with
the first unfinished step, so model calls that were paid for are not repeated.

The state therefore holds only plain data. Telemetry and connections are in the `Context`,
which every worker creates anew.
"""

import asyncio
import json
import operator
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Annotated, Any, Literal, Protocol, TypedDict, cast

import structlog
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from rootcause.anomaly.analysis import MAX_SUSPECTS, NOTABLE_SCORE, Anomaly, analyze
from rootcause.investigation import prompts
from rootcause.investigation.findings import (
    ActionChoice,
    Evidence,
    Gap,
    Result,
    RootCauseAnswer,
    Suspect,
    Variant,
    check_advice,
    check_answer,
    number,
)
from rootcause.investigation.history import SEARCH, History
from rootcause.investigation.runbooks import approved_actions, choose_actions
from rootcause.investigation.tools import (
    MAX_ANOMALIES,
    Case,
    Toolbox,
    ToolError,
    describe_anomaly,
    describe_onset,
    describe_shared_dependencies,
)
from rootcause.llm.client import ModelClient
from rootcause.llm.errors import ModelError, ModelNotConfiguredError, ModelOutputError
from rootcause.llm.ledger import Ledger
from rootcause.retrieval.search import HistoryUnavailableError, Library
from rootcause.retrieval.symptoms import describe_symptoms

log = structlog.get_logger()

ANALYZER_TIMEOUT_S = 20.0
MAX_TURNS = 6
MAX_CALLS_PER_TURN = 8

Update = dict[str, Any]


class State(TypedDict, total=False):
    # Written by parallel steps, so new entries are added instead of replacing the old ones.
    findings: Annotated[list[Update], operator.add]
    gaps: Annotated[list[Update], operator.add]
    analysis: Update
    evidence: list[Update]
    analyzed: int  # how much of the evidence existed before the model started
    history: list[Update]
    calls: list[Update]
    draft: Update | None
    turns: int
    rejections: int
    fallback_reason: str
    abstain_reason: str
    answered_by: Literal["statistics", "model"]
    suspects: list[Update]
    symptoms: list[str]
    summary: str
    actions: list[Update]


class Recorder(Protocol):
    """Makes the progress visible while the investigation runs."""

    async def started(self, step: str) -> uuid.UUID: ...

    async def finished(self, execution: uuid.UUID, error: str | None = None) -> None: ...

    async def tool_called(
        self, execution: uuid.UUID, tool: str, arguments: str, evidence: str | None
    ) -> None: ...


class NoRecorder:
    async def started(self, step: str) -> uuid.UUID:
        return uuid.uuid4()

    async def finished(self, execution: uuid.UUID, error: str | None = None) -> None: ...

    async def tool_called(
        self, execution: uuid.UUID, tool: str, arguments: str, evidence: str | None
    ) -> None: ...


@dataclass(frozen=True)
class Context:
    case: Case
    variant: Variant
    model: ModelClient | None  # None when no key is configured
    ledger: Ledger
    recorder: Recorder
    library: Library | None = None  # needed by the variants with retrieval

    @property
    def history(self) -> History:
        if self.library is None:
            raise HistoryUnavailableError("no past incidents are available")
        return History(self.library, self.model, self.ledger)


Work = Callable[[State, Context, uuid.UUID], Awaitable[Update]]


def _step(
    name: str,
    work: Work,
    tolerated: type[Exception] | tuple[type[Exception], ...] = (),
    otherwise: Callable[[str], Update] = lambda _: {},
) -> Any:
    """Record the step. A tolerated error leads to the update that `otherwise` gives."""

    async def node(state: State, runtime: Runtime[Context]) -> Update:
        recorder = runtime.context.recorder
        execution = await recorder.started(name)
        try:
            update = await work(state, runtime.context, execution)
        except Exception as error:
            code = str(getattr(error, "code", None) or type(error).__name__)
            await recorder.finished(execution, code)
            if not isinstance(error, tolerated):
                raise
            log.warning("step_failed", step=name, code=code, exc_info=error)
            return otherwise(code)
        await recorder.finished(execution)
        return update

    return node


def _evidence(state: State) -> list[Evidence]:
    return [Evidence.model_validate(item) for item in state.get("evidence", [])]


def _anomalies(state: State) -> list[Anomaly]:
    return [Anomaly(**item) for item in state.get("analysis", {}).get("anomalies", [])]


# --- Analyzers. They do not need each other's results, so they run at the same time ---


async def _analyze_metrics(_: State, context: Context, __: uuid.UUID) -> Update:
    async with asyncio.timeout(ANALYZER_TIMEOUT_S):
        analysis = await asyncio.to_thread(analyze, context.case.frame)
    found: list[Evidence] = []
    if analysis.onset is not None:
        frame, start = context.case.frame, int(context.case.frame.index[0])
        strongest = analysis.anomalies[:MAX_ANOMALIES]
        found = [describe_onset(frame, analysis.onset)]
        found += [describe_anomaly(anomaly, start) for anomaly in strongest]
    return {
        "analysis": {
            "onset": analysis.onset,
            "abstain_reason": analysis.abstain_reason,
            "scores": {str(name): float(score) for name, score in analysis.services.items()},
            "anomalies": [asdict(anomaly) for anomaly in analysis.anomalies],
        },
        "findings": [item.model_dump() for item in found],
    }


async def _analyze_dependencies(_: State, context: Context, __: uuid.UUID) -> Update:
    """Repeats the cheap analysis (0.04 s) instead of waiting for the other analyzer."""
    async with asyncio.timeout(ANALYZER_TIMEOUT_S):
        analysis = await asyncio.to_thread(analyze, context.case.frame)
    found = describe_shared_dependencies(context.case.calls, analysis.anomalies)
    return {"findings": [item.model_dump() for item in found]}


async def _collect(state: State, _: Context, __: uuid.UUID) -> Update:
    """Number the evidence. Only now, because parallel steps cannot agree on numbers."""
    found = [Evidence.model_validate(item) for item in state.get("findings", [])]
    found.sort(key=lambda item: item.kind != "metric")
    evidence = [item.model_dump() for item in number(found)]
    update: Update = {"evidence": evidence, "analyzed": len(evidence)}
    analysis = state.get("analysis")
    if analysis is None:
        update["abstain_reason"] = "analysis_failed"
    elif analysis["abstain_reason"]:
        update["abstain_reason"] = analysis["abstain_reason"]
    return update


async def _search_history(state: State, context: Context, _: uuid.UUID) -> Update:
    """After the analyzers, because the question is built from what they found."""
    symptoms = describe_symptoms(_anomalies(state))
    evidence = _evidence(state)
    evidence += number(
        await context.history.similar(symptoms, context.variant), start=len(evidence) + 1
    )
    return {"evidence": [item.model_dump() for item in evidence], "analyzed": len(evidence)}


# --- The model's part ---


def _toolbox(state: State, context: Context) -> Toolbox:
    return Toolbox(context.case, state["analysis"]["onset"])


def _may_search(context: Context) -> bool:
    return context.variant == "llm_agentic_rag"


async def _reason(state: State, context: Context, _: uuid.UUID) -> Update:
    """One turn: the model answers or asks for tools."""
    if context.model is None:
        raise ModelNotConfiguredError("OPENAI_API_KEY is not set")
    turns = state.get("turns", 0) + 1
    history = state.get("history", [])
    request = prompts.root_cause_request(
        context.case,
        _evidence(state)[: state["analyzed"]],
        (*_toolbox(state, context).tools, *([SEARCH] if _may_search(context) else [])),
        history,
        must_answer=turns >= MAX_TURNS,
        variant=context.variant,
    )
    turn = await context.model.take_turn(request, context.ledger)
    return {
        "turns": turns,
        "history": [*history, *turn.items],
        "calls": [asdict(call) for call in turn.calls],
        "draft": turn.answer.model_dump() if turn.answer else None,
    }


async def _use_tools(state: State, context: Context, execution: uuid.UUID) -> Update:
    """Errors go back to the model, which can correct its request."""
    toolbox = _toolbox(state, context)
    evidence = _evidence(state)
    by_source = {item.source: item for item in evidence}
    outputs = []
    for position, call in enumerate(state["calls"]):
        output: Update
        extra: Update = {}
        found: list[Evidence] = []
        try:
            if position >= MAX_CALLS_PER_TURN:
                raise ToolError(f"only {MAX_CALLS_PER_TURN} calls are allowed at once")
            async with asyncio.timeout(ANALYZER_TIMEOUT_S):
                if _may_search(context) and call["name"] == SEARCH.name:
                    new = await context.history.look_up(call["arguments"])
                else:
                    one, extra = await asyncio.to_thread(
                        toolbox.run, call["name"], call["arguments"]
                    )
                    new = [one]
            for item in new:
                if item.source not in by_source:
                    evidence += number([item], start=len(evidence) + 1)
                    by_source[item.source] = evidence[-1]
                found.append(by_source[item.source])
            shown = [
                item.model_dump(include={"id", "service", "summary", "values"}) for item in found
            ]
            output = shown[0] | extra if call["name"] != SEARCH.name else {"incidents": shown}
        except (ToolError, TimeoutError) as error:
            output = {"error": str(error) or "the tool took too long"}
        except (ModelError, HistoryUnavailableError) as error:
            output = {"error": "past incidents cannot be searched now; continue without them"}
            log.warning("history_search_failed", code=error.code)
        refs = ", ".join(item.id for item in found)
        await context.recorder.tool_called(execution, call["name"], call["arguments"], refs or None)
        outputs.append(
            {
                "type": "function_call_output",
                "call_id": call["call_id"],
                "output": json.dumps(output, ensure_ascii=False),
            }
        )
    return {
        "evidence": [item.model_dump() for item in evidence],
        "history": [*state["history"], *outputs],
    }


async def _verify(state: State, context: Context, _: uuid.UUID) -> Update:
    """Accept the answer, or say once what is wrong with it."""
    answer = RootCauseAnswer.model_validate(state["draft"])
    problems = check_answer(answer, _evidence(state), context.case.services)
    if problems:
        rejections = state.get("rejections", 0) + 1
        log.warning("answer_rejected", rejections=rejections, problems=len(problems))
        if rejections > 1:
            return {"rejections": rejections, "fallback_reason": "answer_rejected"}
        feedback = "Your answer was rejected. Correct these problems:\n- " + "\n- ".join(problems)
        return {
            "rejections": rejections,
            "history": [*state["history"], {"role": "user", "content": feedback}],
        }
    scores = state["analysis"]["scores"]
    update: Update = {
        "answered_by": "model",
        "suspects": [
            Suspect(
                **hypothesis.model_dump(), score=scores.get(hypothesis.service, 0.0)
            ).model_dump()
            for hypothesis in answer.hypotheses
        ],
        "symptoms": answer.symptoms,
    }
    if answer.abstained:
        update["abstain_reason"] = answer.abstain_reason
    return update


async def _advise_by_model(state: State, context: Context, _: uuid.UUID) -> Update:
    if context.model is None:  # the root cause came from this model, so it exists
        raise ModelNotConfiguredError("OPENAI_API_KEY is not set")
    suspects = [Suspect.model_validate(item) for item in state["suspects"]]
    evidence = _evidence(state)
    approved = approved_actions()
    request = prompts.advice_request(
        context.case.title, suspects, state["symptoms"], evidence, list(approved.values())
    )
    advice = await context.model.respond(request, context.ledger)
    if check_advice(advice, evidence, [s.service for s in suspects], approved):
        raise ModelOutputError("the advice breaks the rules")
    return {
        "summary": advice.summary,
        "actions": [choice.model_dump() for choice in advice.actions],
    }


# --- Without the model, or when it did not help ---


async def _rank_by_statistics(state: State, _: Context, __: uuid.UUID) -> Update:
    scores = state["analysis"]["scores"]
    names = [name for name, score in scores.items() if score >= NOTABLE_SCORE][:MAX_SUSPECTS]
    evidence = _evidence(state)
    suspects = []
    for name in names:
        own = [item for item in evidence if item.service == name and item.kind == "metric"]
        strongest = own[0].summary if own else f"{name} changed less than other services"
        suspects.append(
            Suspect(
                service=name,
                score=scores[name],
                reasoning=f"{strongest}.",
                supporting=[item.id for item in own],
            ).model_dump()
        )
    return {"answered_by": "statistics", "suspects": suspects, "symptoms": []}


async def _advise_by_rule(state: State, _: Context, __: uuid.UUID) -> Update:
    chosen = choose_actions(state["suspects"][0]["service"], _anomalies(state))
    return {"actions": [choice.model_dump() for choice in chosen]}


# --- The order of the steps ---


def _after_collect(state: State, runtime: Runtime[Context]) -> str:
    if state.get("abstain_reason"):
        return END
    match runtime.context.variant:
        case "statistical":
            return "statistics"
        case "llm_vector_rag" | "llm_hybrid_rag":
            return "history"
        case _:
            return "root_cause"


def _after_root_cause(state: State) -> str:
    if state.get("fallback_reason"):
        return "statistics"
    return "tools" if state.get("calls") else "verify"


def _after_verify(state: State) -> str:
    if state.get("fallback_reason"):
        return "statistics"
    if state.get("abstain_reason"):
        return END
    return "advice" if state.get("answered_by") else "root_cause"


def _after_advice(state: State) -> str:
    return END if "actions" in state else "standard_advice"


Workflow = CompiledStateGraph[State, Context, State, State]


def build_workflow(checkpointer: BaseCheckpointSaver[Any] | None = None) -> Workflow:
    def gap(step: str) -> Callable[[str], Update]:
        return lambda code: {"gaps": [Gap(step=step, code=code).model_dump()]}

    def fall_back(code: str) -> Update:
        return {"fallback_reason": code}

    graph = StateGraph(State, context_schema=Context)
    for name, node in {
        "metrics": _step("metrics", _analyze_metrics, Exception, gap("metrics")),
        "dependencies": _step(
            "dependencies", _analyze_dependencies, Exception, gap("dependencies")
        ),
        "collect": _step("collect", _collect),
        "history": _step(
            "history", _search_history, (ModelError, HistoryUnavailableError), gap("history")
        ),
        "root_cause": _step("root_cause", _reason, ModelError, fall_back),
        "tools": _step("tools", _use_tools),
        "verify": _step("verify", _verify),
        "statistics": _step("statistics", _rank_by_statistics),
        "advice": _step("advice", _advise_by_model, ModelError, gap("advice")),
        "standard_advice": _step("standard_advice", _advise_by_rule),
    }.items():
        graph.add_node(name, node)
    graph.add_edge(START, "metrics")
    graph.add_edge(START, "dependencies")
    graph.add_edge(["metrics", "dependencies"], "collect")
    graph.add_conditional_edges(
        "collect", _after_collect, ["history", "root_cause", "statistics", END]
    )
    graph.add_edge("history", "root_cause")
    graph.add_conditional_edges("root_cause", _after_root_cause, ["tools", "verify", "statistics"])
    graph.add_edge("tools", "root_cause")
    graph.add_conditional_edges(
        "verify", _after_verify, ["root_cause", "statistics", "advice", END]
    )
    # A model that did not deliver a root cause is not asked for advice.
    graph.add_edge("statistics", "standard_advice")
    graph.add_conditional_edges("advice", _after_advice, ["standard_advice", END])
    graph.add_edge("standard_advice", END)
    return graph.compile(checkpointer=checkpointer)


async def run_workflow(workflow: Workflow, context: Context, thread: str = "") -> Result:
    """Start, or continue where an earlier worker stopped."""
    config: RunnableConfig = {"configurable": {"thread_id": thread}, "recursion_limit": 50}
    begun = workflow.checkpointer and (await workflow.aget_state(config)).values
    # LangGraph would report every step to LangSmith if its variables are set on this machine,
    # perhaps for another project. Incident data must not leave that way.
    with tracing_context(enabled=False):
        state = await workflow.ainvoke(
            None if begun else State(findings=[], gaps=[]),
            config,
            context=context,
            # Save each step before the next one starts. Losing one would cost money again.
            durability="sync" if workflow.checkpointer else None,
        )
    return _result(cast(State, state))


def _result(state: State) -> Result:
    abstain_reason = state.get("abstain_reason")
    return Result(
        onset=state.get("analysis", {}).get("onset"),
        abstained=abstain_reason is not None,
        abstain_reason=abstain_reason,
        answered_by=state.get("answered_by", "statistics"),
        fallback_reason=state.get("fallback_reason"),
        summary=state.get("summary"),
        suspects=[Suspect.model_validate(item) for item in state.get("suspects", [])],
        symptoms=state.get("symptoms", []),
        actions=[ActionChoice.model_validate(item) for item in state.get("actions", [])],
        evidence=_evidence(state),
        anomalies=_anomalies(state),
        gaps=[Gap.model_validate(item) for item in state.get("gaps", [])],
    )
