"""The past incidents in PostgreSQL."""

import uuid
from collections.abc import Sequence

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import aliased

from rootcause.core.database import Sessions
from rootcause.llm.client import EMBEDDING_MODEL
from rootcause.retrieval.models import DocumentChunk, HistoricalIncident
from rootcause.retrieval.search import PastIncident


class DatabaseLibrary:
    """Bound to one incident: other systems and the incident itself are out of reach."""

    def __init__(self, sessions: Sessions, project_id: uuid.UUID, own_case: str | None) -> None:
        self._sessions = sessions
        # PostgreSQL treats a comparison with NULL as "unknown", which would hide every row.
        self._allowed: list[ColumnElement[bool]] = [HistoricalIncident.project_id == project_id]
        if own_case is not None:
            self._allowed.append(HistoricalIncident.opaque_case_id != own_case)

    async def incidents(self) -> list[PastIncident]:
        symptoms, resolution = aliased(DocumentChunk), aliased(DocumentChunk)
        query = (
            select(HistoricalIncident, symptoms.content, resolution.content)
            .join(symptoms, symptoms.historical_incident_id == HistoricalIncident.id)
            .join(resolution, resolution.historical_incident_id == HistoricalIncident.id)
            .where(symptoms.section == "symptoms", resolution.section == "resolution")
            .where(*self._allowed)
            .order_by(HistoricalIncident.opaque_case_id)
        )
        async with self._sessions() as session:
            rows = await session.execute(query)
            return [
                PastIncident(
                    id=incident.id,
                    root_cause_service=incident.root_cause_service,
                    fault_type=incident.fault_type,
                    pattern=incident.pattern,
                    symptoms=first,
                    resolution=second,
                )
                for incident, first, second in rows
            ]

    async def nearest(self, vector: Sequence[float], limit: int) -> list[uuid.UUID]:
        """An exact scan. An index would trade accuracy for speed that we do not need yet."""
        distance = func.min(DocumentChunk.embedding.cosine_distance(vector))
        query = (
            select(HistoricalIncident.id)
            .join(DocumentChunk)
            .where(*self._allowed, DocumentChunk.embedding_model == EMBEDDING_MODEL)
            .group_by(HistoricalIncident.id)
            .order_by(distance, HistoricalIncident.id)
            .limit(limit)
        )
        async with self._sessions() as session:
            return list(await session.scalars(query))
