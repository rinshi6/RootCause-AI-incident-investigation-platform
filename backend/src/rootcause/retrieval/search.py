"""Find past incidents that resemble a description."""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from rootcause.core.errors import DomainError
from rootcause.retrieval.ranking import bm25, fuse, ranked, similarity

Method = Literal["keyword", "vector", "hybrid"]
Embed = Callable[[str], Awaitable[list[float]]]

# How many the first, rough search passes on. Chosen on development cases.
CANDIDATES = 20


@dataclass(frozen=True)
class PastIncident:
    id: uuid.UUID
    root_cause_service: str
    fault_type: str
    pattern: Mapping[str, float]  # see `rootcause.retrieval.symptoms`
    symptoms: str
    resolution: str

    @property
    def sections(self) -> dict[str, str]:
        """Each section is searched on its own: they answer different questions."""
        return {"symptoms": self.symptoms, "resolution": self.resolution}


class Library(Protocol):
    """The past incidents that this investigation may see. Never contains its own incident."""

    async def incidents(self) -> list[PastIncident]: ...

    async def nearest(self, vector: Sequence[float], limit: int) -> list[uuid.UUID]:
        """By the most similar section."""


class HistoryUnavailableError(DomainError):
    """No search is possible. The investigation goes on without it."""

    status = 503
    code = "history_unavailable"


@dataclass(frozen=True)
class Question:
    text: str
    pattern: Mapping[str, float] | None = None  # with it, the best matches are reranked


async def search(
    library: Library, question: Question, method: Method, embed: Embed | None = None
) -> list[PastIncident]:
    """Best match first. `keyword` needs no embedding and costs nothing."""
    incidents = {incident.id: incident for incident in await library.incidents()}
    if not incidents:
        return []
    rankings = []
    if method != "vector":
        rankings.append(_by_keywords(question.text, incidents))
    if method != "keyword":
        if embed is None:
            raise HistoryUnavailableError("a vector search needs an embedding model")
        nearest = await library.nearest(await embed(question.text), CANDIDATES)
        if not nearest:
            raise HistoryUnavailableError("the past incidents have no embeddings yet")
        rankings.append(nearest)
    best = fuse(*rankings)[:CANDIDATES]
    if (pattern := question.pattern) is not None:
        best.sort(key=lambda key: -similarity(pattern, incidents[key].pattern))
    return [incidents[key] for key in best]


def _by_keywords(text: str, incidents: Mapping[uuid.UUID, PastIncident]) -> list[uuid.UUID]:
    scores = bm25(
        text,
        {
            (key, section): content
            for key, incident in incidents.items()
            for section, content in incident.sections.items()
        },
    )
    # The first appearance is the best section.
    return list(dict.fromkeys(key for key, _ in ranked(scores)))[:CANDIDATES]


def distinct(incidents: Sequence[PastIncident], count: int) -> list[PastIncident]:
    """Leave out repetitions of the same problem, which would crowd out everything else."""
    found: dict[tuple[str, str], PastIncident] = {}
    for incident in incidents:
        found.setdefault((incident.root_cause_service, incident.fault_type), incident)
    return list(found.values())[:count]
