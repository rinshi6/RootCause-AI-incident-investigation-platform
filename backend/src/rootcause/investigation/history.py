"""Past incidents as evidence for the current one.

They are hints. `check_answer` demands measurements for every hypothesis, and a past
incident never counts as one, because its evidence names no service of this incident.
"""

from pydantic import BaseModel, Field, ValidationError

from rootcause.investigation.findings import Evidence, Variant
from rootcause.investigation.tools import ToolError
from rootcause.llm.client import ModelClient, Tool
from rootcause.llm.errors import ModelNotConfiguredError
from rootcause.llm.ledger import Ledger
from rootcause.retrieval.search import Library, PastIncident, Question, distinct, search
from rootcause.retrieval.symptoms import Symptoms

MAX_INCIDENTS = 3
MAX_DESCRIPTION = 500


class SearchArguments(BaseModel):
    description: str = Field(description="the symptoms to look for, in one or two sentences")


SEARCH = Tool(
    "search_similar_incidents",
    f"At most {MAX_INCIDENTS} past incidents of this system that fit a description, "
    "with their root causes.",
    SearchArguments,
)


def describe_past(incident: PastIncident) -> Evidence:
    """Only what helps: the pattern and the outcome, without the list of metrics."""
    pattern = [line for line in incident.symptoms.splitlines() if not line.startswith("Unusual ")]
    return Evidence(
        kind="history",
        service=None,
        summary=" ".join(["Past incident.", *pattern, *incident.resolution.splitlines()]),
        values={},
        source=f"historical_incident:{incident.id}",
    )


class History:
    """Every search is paid from the budget of the investigation."""

    def __init__(self, library: Library, model: ModelClient | None, ledger: Ledger) -> None:
        self._library = library
        self._model = model
        self._ledger = ledger

    async def _embed(self, text: str) -> list[float]:
        if self._model is None:
            raise ModelNotConfiguredError("OPENAI_API_KEY is not set")
        (vector,) = await self._model.embed([text], "history", self._ledger)
        return vector

    async def similar(self, symptoms: Symptoms, variant: Variant) -> list[Evidence]:
        """The search that code carries out before the model starts to reason."""
        if variant == "llm_vector_rag":
            question = Question(symptoms.text)
            found = await search(self._library, question, "vector", self._embed)
        else:
            question = Question(symptoms.text, symptoms.pattern)
            found = await search(self._library, question, "hybrid", self._embed)
        return [describe_past(incident) for incident in distinct(found, MAX_INCIDENTS)]

    async def look_up(self, arguments: str) -> list[Evidence]:
        """The search that the model asks for, in its own words."""
        try:
            wanted = SearchArguments.model_validate_json(arguments)
        except ValidationError:
            raise ToolError("invalid arguments: description") from None
        text = wanted.description.strip()
        if not 1 <= len(text) <= MAX_DESCRIPTION:
            raise ToolError(f"the description needs between 1 and {MAX_DESCRIPTION} characters")
        found = await search(self._library, Question(text), "hybrid", self._embed)
        return [describe_past(incident) for incident in distinct(found, MAX_INCIDENTS)]
