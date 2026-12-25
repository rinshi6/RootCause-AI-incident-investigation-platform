import asyncio
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal

import httpx2
import pytest
from pydantic import BaseModel
from sqlalchemy import func, select

from rootcause.core.database import Sessions
from rootcause.core.errors import ConflictError
from rootcause.investigation import service
from rootcause.investigation.ledger import InvestigationLedger
from rootcause.investigation.models import ApiCall, Investigation
from rootcause.llm.client import ModelClient, ModelRequest
from rootcause.llm.errors import BudgetExceededError
from rootcause.llm.ledger import PlannedCall

from ..fake_openai import FakeOpenAI, completed

pytestmark = pytest.mark.integration
Queue = Callable[[], tuple[str, str]]
LIMIT = Decimal("0.05")  # the default of the API


class Answer(BaseModel):
    service: str
    reason: str


async def claim(sessions: Sessions, lease: timedelta = timedelta(minutes=1)) -> Investigation:
    async with sessions.begin() as session:
        claimed = await service.claim_next(session, lease)
    assert claimed is not None
    return claimed


async def spent(sessions: Sessions, claimed: Investigation) -> Decimal:
    """The total, after checking that it equals the sum of the calls."""
    async with sessions() as session:
        total = await session.scalar(
            select(Investigation.cost_usd).where(Investigation.id == claimed.id)
        )
        calls = await session.scalar(
            select(func.coalesce(func.sum(ApiCall.cost_usd), 0)).where(
                ApiCall.investigation_id == claimed.id
            )
        )
    assert total is not None and total == calls
    return total


async def test_tokens_and_cost_of_a_call_are_stored(investigate: Queue, sessions: Sessions) -> None:
    investigate()
    claimed = await claim(sessions)
    client = ModelClient(FakeOpenAI(completed()).api, "gpt-6-luna")
    request = ModelRequest("root_cause", "Find the cause.", "data", Answer, 1_000)
    await client.respond(request, InvestigationLedger(sessions, claimed))
    assert await spent(sessions, claimed) == Decimal("0.000290")
    async with sessions() as session:
        call = (await session.scalars(select(ApiCall))).one()
    assert (call.status, call.step, call.model) == ("completed", "root_cause", "gpt-6-luna")
    assert call.prompt_version == request.prompt_version
    assert (call.input_tokens, call.cached_tokens, call.cache_write_tokens) == (1000, 200, 300)
    assert (call.output_tokens, call.reasoning_tokens) == (400, 100)
    assert call.finished_at is not None and call.duration_ms is not None


async def test_parallel_calls_cannot_exceed_the_limit(
    investigate: Queue, sessions: Sessions
) -> None:
    investigate()
    claimed = await claim(sessions)
    ledger = InvestigationLedger(sessions, claimed)
    call = PlannedCall("step", "gpt-6-luna", "v", LIMIT / 4)
    results = await asyncio.gather(
        *[ledger.reserve(call) for _ in range(8)], return_exceptions=True
    )
    refused = [result for result in results if isinstance(result, BudgetExceededError)]
    assert len(refused) == 4
    assert await spent(sessions, claimed) == LIMIT


async def test_unknown_outcomes_count_even_for_the_next_worker(
    investigate: Queue, sessions: Sessions
) -> None:
    investigate()
    first = await claim(sessions, timedelta(seconds=-1))
    old = InvestigationLedger(sessions, first)
    running = await old.reserve(PlannedCall("step", "gpt-6-luna", "v", Decimal("0.03")))

    # The first worker freezes during its call. The second one starts over.
    second = await claim(sessions)
    assert second.id == first.id
    ledger = InvestigationLedger(sessions, second)
    with pytest.raises(BudgetExceededError):
        await ledger.reserve(PlannedCall("step", "gpt-6-luna", "v", Decimal("0.03")))
    with pytest.raises(ConflictError):
        await old.reserve(PlannedCall("step", "gpt-6-luna", "v", Decimal("0.001")))

    # When its call was turned away after all, the money is available again, once.
    await old.release(running)
    await old.release(running)
    assert await spent(sessions, second) == 0
    await ledger.reserve(PlannedCall("step", "gpt-6-luna", "v", Decimal("0.03")))


async def test_a_model_that_never_answers_stays_within_the_limit(
    investigate: Queue, sessions: Sessions
) -> None:
    investigate()
    claimed = await claim(sessions)
    server = FakeOpenAI(*[httpx2.ReadTimeout("slow")] * 10)

    async def no_pause(_: float) -> None: ...

    client = ModelClient(server.api, "gpt-6-luna", sleep=no_pause)
    request = ModelRequest("root_cause", "Find the cause.", "data", Answer, 30_000)
    with pytest.raises(BudgetExceededError):
        await client.respond(request, InvestigationLedger(sessions, claimed))
    assert 0 < len(server.requests) < 4
    assert 0 < await spent(sessions, claimed) <= LIMIT
