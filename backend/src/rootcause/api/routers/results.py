"""What an investigation found, and what people say and decide about it."""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from rootcause.api.deps import Database, Engineer, Viewer
from rootcause.identity.service import record_audit
from rootcause.investigation import reports
from rootcause.investigation.reports import Progress, Verdict

router = APIRouter(tags=["results"])

PROGRESS_POLL_S = 0.5
PROGRESS_LIMIT_S = 600.0  # then the client connects again
REVIEW: dict[str, Literal["confirmed", "corrected", "rejected"]] = {
    "correct": "confirmed",
    "partly_correct": "corrected",
    "incorrect": "rejected",
}

Comment = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AnomalyOut(Out):
    metric: str
    score: float = Field(description="Typical distance from the baseline, in usual spreads")
    baseline: float
    observed: float
    first_seen_at: datetime | None


class RootCauseOut(Out):
    rank: int
    service: str
    score: float = Field(description="From the statistics, also when a model chose the rank")
    fault_type: str | None
    support: str | None = Field(description="The model's own judgement; not a probability")
    reasoning: str | None
    supporting_evidence: list[str]
    contradicting_evidence: list[str]
    anomalies: list[AnomalyOut]


class RootCausesOut(BaseModel):
    investigation_id: uuid.UUID
    method: str
    answered_by: Literal["statistics", "model"]
    fallback_reason: str | None
    abstained: bool
    abstain_reason: str | None
    onset_at: datetime | None
    root_causes: list[RootCauseOut]


class EvidenceOut(Out):
    id: str
    kind: str
    service: str | None
    observed_at: datetime | None
    summary: str
    values: dict[str, float]
    source: str


class RecommendationOut(Out):
    id: uuid.UUID
    service: str
    title: str
    reason: str
    action: str
    risk: str
    verification: str
    rollback: str
    prevention: str
    status: Literal["pending", "approved", "rejected"]
    decided_at: datetime | None


class TimelineEntry(BaseModel):
    at: datetime
    event: str
    evidence: str | None


class GapOut(BaseModel):
    step: str
    code: str


class ReportOut(BaseModel):
    incident_id: uuid.UUID
    title: str
    severity: str | None
    summary: str
    timeline: list[TimelineEntry]
    affected_services: list[str]
    symptoms: list[str] = Field(description="Services that only suffer from the root cause")
    result: RootCausesOut
    evidence: list[EvidenceOut]
    recommendations: list[RecommendationOut]
    gaps: list[GapOut] = Field(description="Steps that failed; their findings are missing")
    review_status: Literal["pending", "confirmed", "corrected", "rejected"]
    corrected_service: str | None
    reviewer_comment: str | None
    cost_usd: Decimal


class SimilarIncidentOut(Out):
    id: uuid.UUID
    root_cause_service: str
    fault_type: str
    symptoms: str
    resolution: str
    origin: Literal["derived"] = Field(
        default="derived", description="Generated from measurements, not written by a person"
    )


class FeedbackIn(BaseModel):
    verdict: Verdict
    corrected_service: str | None = None
    comment: Comment | None = None


class FeedbackOut(Out):
    id: uuid.UUID
    investigation_id: uuid.UUID
    verdict: Verdict
    created_at: datetime


class Decision(BaseModel):
    approved: bool


class StepOut(BaseModel):
    step: str
    attempt: int
    status: Literal["running", "completed", "failed", "interrupted"]
    started_at: datetime
    finished_at: datetime | None
    error_code: str | None
    tool_calls: int


class ProgressOut(BaseModel):
    investigation_id: uuid.UUID
    status: Literal["queued", "running", "completed", "failed"]
    cost_usd: Decimal
    error_code: str | None
    steps: list[StepOut]


def _root_causes(report: reports.Report) -> RootCausesOut:
    investigation = report.investigation
    summary: dict[str, Any] = investigation.summary or {}
    return RootCausesOut(
        investigation_id=investigation.id,
        method=investigation.variant,
        # Results from before the workflow existed do not have these two.
        answered_by=summary.get("answered_by", "statistics"),
        fallback_reason=summary.get("fallback_reason"),
        abstained=summary["abstained"],
        abstain_reason=summary["abstain_reason"],
        onset_at=summary["onset_at"],
        root_causes=[RootCauseOut.model_validate(cause) for cause in report.root_causes],
    )


def _summary(report: reports.Report, result: RootCausesOut, written: str | None) -> str:
    if written:
        return written
    if result.abstained:
        return f"No root cause was named: {result.abstain_reason}."
    first = report.root_causes[0]
    return (
        f"{first.service} is the most likely origin of this incident, according to the "
        f"statistics. {first.reasoning or ''}"
    ).strip()


def _timeline(report: reports.Report, onset_at: datetime | None) -> list[TimelineEntry]:
    entries = [
        TimelineEntry(at=item.observed_at, event=item.summary, evidence=item.id)
        for item in report.evidence
        if item.observed_at
    ]
    if not entries and onset_at:
        entries = [TimelineEntry(at=onset_at, event="The incident started", evidence=None)]
    return sorted(entries, key=lambda entry: entry.at)


@router.get("/incidents/{incident_id}/root-causes")
async def get_root_causes(incident_id: uuid.UUID, _: Viewer, database: Database) -> RootCausesOut:
    """Suspected services, strongest first, from the newest completed investigation."""
    async with database() as session:
        report = await reports.get_report(session, incident_id)
    return _root_causes(report)


@router.get("/incidents/{incident_id}/recommendations")
async def get_recommendations(
    incident_id: uuid.UUID, _: Viewer, database: Database
) -> list[RecommendationOut]:
    async with database() as session:
        report = await reports.get_report(session, incident_id)
    return [RecommendationOut.model_validate(item) for item in report.recommendations]


@router.post("/incidents/{incident_id}/recommendations/{recommendation_id}/decision")
async def decide(
    incident_id: uuid.UUID,
    recommendation_id: uuid.UUID,
    body: Decision,
    user: Engineer,
    database: Database,
) -> RecommendationOut:
    """Approve or reject, once. The platform records this and never acts on it."""
    async with database.begin() as session:
        proposal = await reports.decide(
            session, incident_id, recommendation_id, user.id, body.approved
        )
        action = f"recommendation.{proposal.status}"
        record_audit(session, user, action, "recommendation", proposal.id)
    return RecommendationOut.model_validate(proposal)


@router.get("/incidents/{incident_id}/report")
async def get_report(incident_id: uuid.UUID, _: Viewer, database: Database) -> ReportOut:
    async with database() as session:
        report = await reports.get_report(session, incident_id)
    result = _root_causes(report)
    summary: dict[str, Any] = report.investigation.summary or {}
    symptoms = summary.get("symptoms", [])
    feedback = report.feedback
    return ReportOut(
        incident_id=report.incident.id,
        title=report.incident.title,
        severity=report.incident.severity,
        summary=_summary(report, result, summary.get("text")),
        timeline=_timeline(report, result.onset_at),
        affected_services=list(
            dict.fromkeys([*(cause.service for cause in report.root_causes), *symptoms])
        ),
        symptoms=symptoms,
        result=result,
        evidence=[EvidenceOut.model_validate(item) for item in report.evidence],
        recommendations=[RecommendationOut.model_validate(r) for r in report.recommendations],
        gaps=[GapOut(**gap) for gap in summary.get("gaps", [])],
        review_status=REVIEW[feedback.verdict] if feedback else "pending",
        corrected_service=report.corrected_service,
        reviewer_comment=feedback.comment if feedback else None,
        cost_usd=report.investigation.cost_usd,
    )


@router.get("/incidents/{incident_id}/similar")
async def get_similar(
    incident_id: uuid.UUID, _: Viewer, database: Database
) -> list[SimilarIncidentOut]:
    """At most three past incidents with different causes, best match first."""
    found = await reports.similar_incidents(database, incident_id)
    return [SimilarIncidentOut.model_validate(incident) for incident in found]


@router.post("/incidents/{incident_id}/feedback", status_code=status.HTTP_201_CREATED)
async def give_feedback(
    incident_id: uuid.UUID, body: FeedbackIn, user: Engineer, database: Database
) -> FeedbackOut:
    """Judge the newest result. A later judgement replaces an earlier one in the report."""
    async with database.begin() as session:
        feedback = await reports.give_feedback(
            session, incident_id, user.id, body.verdict, body.corrected_service, body.comment
        )
        record_audit(session, user, "feedback.give", "investigation", feedback.investigation_id)
        return FeedbackOut.model_validate(feedback)


def _progress(found: Progress) -> ProgressOut:
    investigation = found.investigation
    steps = []
    for execution, calls in found.steps:
        # A crashed worker cannot say that it stopped. A newer attempt or the end does.
        over = execution.attempt < investigation.attempts or investigation.status != "running"
        interrupted = execution.status == "running" and over
        steps.append(
            StepOut.model_validate(
                {
                    "step": execution.step,
                    "attempt": execution.attempt,
                    "status": "interrupted" if interrupted else execution.status,
                    "started_at": execution.created_at,
                    "finished_at": execution.finished_at,
                    "error_code": execution.error_code,
                    "tool_calls": calls,
                }
            )
        )
    return ProgressOut.model_validate(
        {
            "investigation_id": investigation.id,
            "status": investigation.status,
            "cost_usd": investigation.cost_usd,
            "error_code": investigation.error_code,
            "steps": steps,
        }
    )


async def _read_progress(investigation_id: uuid.UUID, _: Viewer, database: Database) -> ProgressOut:
    async with database() as session:
        return _progress(await reports.get_progress(session, investigation_id))


CurrentProgress = Annotated[ProgressOut, Depends(_read_progress)]


@router.get("/investigations/{investigation_id}/events", response_class=EventSourceResponse)
async def watch(
    investigation_id: uuid.UUID, current: CurrentProgress, viewer: Viewer, database: Database
) -> AsyncIterator[ServerSentEvent]:
    """The complete progress, again after every change, until the investigation ends.

    Each event replaces the one before. So a client that reconnects has missed nothing.
    """
    deadline = time.monotonic() + PROGRESS_LIMIT_S
    yield ServerSentEvent(event="progress", data=current)
    while current.status in ("queued", "running") and time.monotonic() < deadline:
        await asyncio.sleep(PROGRESS_POLL_S)
        latest = await _read_progress(investigation_id, viewer, database)
        if latest != current:
            current = latest
            yield ServerSentEvent(event="progress", data=current)
