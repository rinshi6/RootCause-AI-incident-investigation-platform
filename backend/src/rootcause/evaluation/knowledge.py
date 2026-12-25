"""Turn labelled development cases into past incidents.

This is the only bridge from the labels to the investigation. It runs as an admin command,
with the evaluation role, and accepts development cases only.

The descriptions are generated from measurements and the label. Nobody wrote them after a
real incident, and they do not say how the problem was repaired, because the dataset does
not know.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Connection, delete, select, update
from sqlalchemy.dialects.postgresql import insert

from rootcause.anomaly.analysis import Anomaly, analyze
from rootcause.core.errors import NotFoundError
from rootcause.evaluation.statistics import Case
from rootcause.incidents.models import Project
from rootcause.incidents.topology import known_calls
from rootcause.llm.client import EMBEDDING_MODEL
from rootcause.retrieval.models import DocumentChunk, HistoricalIncident
from rootcause.retrieval.search import PastIncident
from rootcause.retrieval.symptoms import describe_symptoms

# The names used in answers, and what each of them did to the service.
FAULTS = {
    "cpu": ("cpu", "It ran short of CPU"),
    "mem": ("memory", "It ran short of memory"),
    "disk": ("disk", "Its disk was overloaded"),
    "delay": ("network_delay", "The network to and from it became slow"),
    "loss": ("packet_loss", "The network to and from it lost packets"),
}


@dataclass(frozen=True)
class Entry:
    case_id: str
    incident: PastIncident


def _describe_resolution(case: Case, anomalies: Sequence[Anomaly]) -> str:
    """The cause, and how it relates to what was visible. That relation is the lesson."""
    lines = [f"Root cause: {case.service}. {FAULTS[case.fault][1]}."]
    first = max(anomalies, key=lambda anomaly: anomaly.score).service
    calls = known_calls({str(column).partition("_")[0] for column in case.frame.columns})
    if first == case.service:
        lines.append("The most affected service was the root cause.")
    elif (first, case.service) in calls:
        lines.append(f"The most affected service, {first}, only suffered: it calls {case.service}.")
    elif (case.service, first) in calls:
        lines.append(f"The most affected service, {first}, was not the cause: it is called by it.")
    else:
        lines.append(f"The most affected service, {first}, was not the cause.")
    if case.service not in {anomaly.service for anomaly in anomalies}:
        lines.append("The metrics of the root cause itself looked normal.")
    return "\n".join(lines)


def past_incidents(cases: Sequence[Case]) -> list[Entry]:
    """Cases without visible symptoms are left out, because nothing could ever match them."""
    entries = []
    for case in cases:
        if case.split != "development":
            raise ValueError(f"case {case.case_id} is not a development case")
        analysis = analyze(case.frame)
        if analysis.onset is None:
            continue
        symptoms = describe_symptoms(analysis.anomalies)
        incident = PastIncident(
            id=uuid.uuid5(uuid.NAMESPACE_OID, case.case_id),
            root_cause_service=case.service,
            fault_type=FAULTS[case.fault][0],
            pattern=symptoms.pattern,
            symptoms=symptoms.text,
            resolution=_describe_resolution(case, analysis.anomalies),
        )
        entries.append(Entry(case.case_id, incident))
    return entries


def store(connection: Connection, project: str, entries: Sequence[Entry]) -> None:
    """Replace the knowledge base of a project. Embeddings of unchanged texts are kept."""
    project_id = connection.scalar(select(Project.id).where(Project.name == project))
    if project_id is None:
        raise NotFoundError(f"import the dataset {project} first")
    connection.execute(
        delete(HistoricalIncident).where(
            HistoricalIncident.project_id == project_id,
            HistoricalIncident.opaque_case_id.not_in([entry.case_id for entry in entries]),
        )
    )
    for entry in entries:
        values = {
            "project_id": project_id,
            "split": "development",
            "root_cause_service": entry.incident.root_cause_service,
            "fault_type": entry.incident.fault_type,
            "pattern": dict(entry.incident.pattern),
            "origin": "derived",
        }
        incident_id = connection.scalar(
            insert(HistoricalIncident)
            .values(id=entry.incident.id, opaque_case_id=entry.case_id, **values)
            .on_conflict_do_update(index_elements=["opaque_case_id"], set_=values)
            .returning(HistoricalIncident.id)
        )
        for section, content in entry.incident.sections.items():
            statement = insert(DocumentChunk).values(
                historical_incident_id=incident_id, section=section, content=content
            )
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=["historical_incident_id", "section"],
                    set_={"content": content, "embedding": None, "embedding_model": None},
                    where=DocumentChunk.content != statement.excluded.content,
                )
            )


def without_embedding(connection: Connection) -> dict[uuid.UUID, str]:
    rows = connection.execute(
        select(DocumentChunk.id, DocumentChunk.content)
        .where(DocumentChunk.embedding.is_(None))
        .order_by(DocumentChunk.id)
    )
    return {chunk_id: content for chunk_id, content in rows}


def add_embeddings(connection: Connection, vectors: dict[uuid.UUID, list[float]]) -> None:
    for chunk_id, vector in vectors.items():
        connection.execute(
            update(DocumentChunk)
            .where(DocumentChunk.id == chunk_id)
            .values(embedding=vector, embedding_model=EMBEDDING_MODEL)
        )
