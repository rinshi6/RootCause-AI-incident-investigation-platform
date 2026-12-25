"""Read results, and record what people decide about them.

Reports are put together when someone asks for one. Nothing is stored twice, and a later
approval or correction is always included.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rootcause.anomaly.analysis import Anomaly
from rootcause.core.database import Sessions
from rootcause.core.errors import ConflictError, NotFoundError
from rootcause.incidents import service as incidents
from rootcause.incidents.models import Incident, Service
from rootcause.investigation.history import MAX_INCIDENTS
from rootcause.investigation.models import (
    AgentExecution,
    AgentToolCall,
    AnomalyRecord,
    EvidenceRecord,
    HumanFeedback,
    Investigation,
    PredictionEvidence,
    Recommendation,
    RootCausePrediction,
)
from rootcause.retrieval.library import DatabaseLibrary
from rootcause.retrieval.search import PastIncident, Question, distinct, search
from rootcause.retrieval.symptoms import describe_symptoms

Verdict = Literal["correct", "partly_correct", "incorrect"]


@dataclass(frozen=True)
class RootCause:
    rank: int
    service: str
    score: float
    fault_type: str | None
    support: str | None
    reasoning: str | None
    supporting_evidence: list[str]
    contradicting_evidence: list[str]
    anomalies: list[AnomalyRecord]


@dataclass(frozen=True)
class EvidenceItem:
    id: str
    kind: str
    service: str | None
    observed_at: datetime | None
    summary: str
    values: dict[str, float]
    source: str


@dataclass(frozen=True)
class Proposal:
    id: uuid.UUID
    service: str
    title: str
    reason: str
    action: str
    risk: str
    verification: str
    rollback: str
    prevention: str
    status: str
    decided_at: datetime | None


@dataclass(frozen=True)
class Report:
    incident: Incident
    investigation: Investigation
    root_causes: list[RootCause]
    evidence: list[EvidenceItem]
    recommendations: list[Proposal]
    feedback: HumanFeedback | None
    corrected_service: str | None


@dataclass(frozen=True)
class Progress:
    investigation: Investigation
    steps: list[tuple[AgentExecution, int]]  # with the number of tool calls


async def _latest_result(session: AsyncSession, incident_id: uuid.UUID) -> Investigation:
    investigation = await session.scalar(
        select(Investigation)
        .where(
            Investigation.incident_id == incident_id,
            Investigation.status == "completed",
            # Investigations from before the analysis existed only checked the telemetry.
            Investigation.summary.has_key("abstained"),
        )
        .order_by(Investigation.created_at.desc(), Investigation.id.desc())
        .limit(1)
    )
    if investigation is None:
        raise NotFoundError("this incident has no completed investigation")
    return investigation


async def get_report(session: AsyncSession, incident_id: uuid.UUID) -> Report:
    """The newest completed investigation with everything that belongs to it."""
    incident = await incidents.get_incident(session, incident_id)
    investigation = await _latest_result(session, incident_id)
    services = await incidents.service_ids(session, incident.project_id)
    names = {service_id: name for name, service_id in services.items()}

    evidence = list(
        await session.scalars(
            select(EvidenceRecord)
            .where(EvidenceRecord.investigation_id == investigation.id)
            .order_by(EvidenceRecord.ref)
        )
    )
    links = await session.execute(
        select(PredictionEvidence.prediction_id, PredictionEvidence.role, EvidenceRecord.ref)
        .join(EvidenceRecord, PredictionEvidence.evidence_id == EvidenceRecord.id)
        .where(EvidenceRecord.investigation_id == investigation.id)
        .order_by(EvidenceRecord.ref)
    )
    cited: dict[tuple[uuid.UUID, str], list[str]] = {}
    for prediction_id, role, ref in links:
        cited.setdefault((prediction_id, role), []).append(ref)
    anomalies: dict[uuid.UUID, list[AnomalyRecord]] = {}
    for anomaly in await session.scalars(
        select(AnomalyRecord)
        .where(AnomalyRecord.investigation_id == investigation.id)
        .order_by(AnomalyRecord.score.desc())
    ):
        anomalies.setdefault(anomaly.service_id, []).append(anomaly)
    predictions = await session.scalars(
        select(RootCausePrediction)
        .where(RootCausePrediction.investigation_id == investigation.id)
        .order_by(RootCausePrediction.rank)
    )
    recommendations = await session.scalars(
        select(Recommendation)
        .where(Recommendation.investigation_id == investigation.id)
        .order_by(Recommendation.rank)
    )
    feedback = await session.scalar(
        select(HumanFeedback)
        .where(HumanFeedback.investigation_id == investigation.id)
        .order_by(HumanFeedback.created_at.desc(), HumanFeedback.id.desc())
        .limit(1)
    )
    return Report(
        incident=incident,
        investigation=investigation,
        root_causes=[
            RootCause(
                rank=p.rank,
                service=names[p.service_id],
                score=p.score,
                fault_type=p.fault_type,
                support=p.support,
                reasoning=p.reasoning,
                supporting_evidence=cited.get((p.id, "supporting"), []),
                contradicting_evidence=cited.get((p.id, "contradicting"), []),
                anomalies=anomalies.get(p.service_id, []),
            )
            for p in predictions
        ],
        evidence=[
            EvidenceItem(
                id=item.ref,
                kind=item.kind,
                service=names[item.service_id] if item.service_id else None,
                observed_at=item.observed_at,
                summary=item.summary,
                values=item.values,
                source=item.source,
            )
            for item in evidence
        ],
        recommendations=[_proposal(item, names) for item in recommendations],
        feedback=feedback,
        corrected_service=names[feedback.corrected_service_id]
        if feedback and feedback.corrected_service_id
        else None,
    )


def _proposal(item: Recommendation, names: dict[uuid.UUID, str]) -> Proposal:
    return Proposal(
        id=item.id,
        service=names[item.service_id],
        title=item.title,
        reason=item.reason,
        action=item.action,
        risk=item.risk,
        verification=item.verification,
        rollback=item.rollback,
        prevention=item.prevention,
        status=item.status,
        decided_at=item.decided_at,
    )


async def decide(
    session: AsyncSession,
    incident_id: uuid.UUID,
    recommendation_id: uuid.UUID,
    user_id: uuid.UUID,
    approved: bool,
) -> Proposal:
    """Record a person's decision, once. Nothing is carried out."""
    incident = await incidents.get_incident(session, incident_id)
    item = await session.scalar(
        select(Recommendation)
        .join(Investigation)
        .where(Recommendation.id == recommendation_id, Investigation.incident_id == incident_id)
        .with_for_update(of=Recommendation)
    )
    if item is None:
        raise NotFoundError("recommendation not found")
    if item.status != "pending":
        raise ConflictError(f"this recommendation was already {item.status}")
    item.status = "approved" if approved else "rejected"
    item.decided_by = user_id
    item.decided_at = func.now()
    await session.flush()
    await session.refresh(item)
    services = await incidents.service_ids(session, incident.project_id)
    return _proposal(item, {service_id: name for name, service_id in services.items()})


async def give_feedback(
    session: AsyncSession,
    incident_id: uuid.UUID,
    user_id: uuid.UUID,
    verdict: Verdict,
    corrected_service: str | None,
    comment: str | None,
) -> HumanFeedback:
    incident = await incidents.get_incident(session, incident_id)
    investigation = await _latest_result(session, incident_id)
    services = await incidents.service_ids(session, incident.project_id)
    if corrected_service is not None and corrected_service not in services:
        raise NotFoundError(f"unknown service: {corrected_service}")
    feedback = HumanFeedback(
        investigation_id=investigation.id,
        user_id=user_id,
        verdict=verdict,
        corrected_service_id=services[corrected_service] if corrected_service else None,
        comment=comment,
    )
    session.add(feedback)
    await session.flush()
    await session.refresh(feedback)
    return feedback


async def similar_incidents(sessions: Sessions, incident_id: uuid.UUID) -> list[PastIncident]:
    """Past incidents that look like the newest result. Uses no model, so it is free."""
    async with sessions() as session:
        incident = await incidents.get_incident(session, incident_id)
        investigation = await _latest_result(session, incident_id)
        rows = await session.execute(
            select(AnomalyRecord, Service.name)
            .join(Service, AnomalyRecord.service_id == Service.id)
            .where(AnomalyRecord.investigation_id == investigation.id)
            .order_by(AnomalyRecord.score.desc(), AnomalyRecord.id)
        )
        anomalies = [
            Anomaly(
                service=service,
                metric=record.metric,
                score=record.score,
                baseline=record.baseline,
                observed=record.observed,
                first_seen=None,
            )
            for record, service in rows
        ]
    if not anomalies:
        return []
    symptoms = describe_symptoms(anomalies)
    library = DatabaseLibrary(sessions, incident.project_id, incident.opaque_case_id)
    found = await search(library, Question(symptoms.text, symptoms.pattern), "keyword")
    return distinct(found, MAX_INCIDENTS)


async def get_progress(session: AsyncSession, investigation_id: uuid.UUID) -> Progress:
    investigation = await session.get(Investigation, investigation_id)
    if investigation is None:
        raise NotFoundError("investigation not found")
    rows: Any = await session.execute(
        select(AgentExecution, func.count(AgentToolCall.id))
        .outerjoin(AgentToolCall)
        .where(AgentExecution.investigation_id == investigation_id)
        .group_by(AgentExecution.id)
        .order_by(AgentExecution.created_at, AgentExecution.id)
    )
    return Progress(investigation, [(execution, calls) for execution, calls in rows])
