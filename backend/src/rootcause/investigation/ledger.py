"""The spending record of one investigation, in the database."""

import uuid
from decimal import Decimal

from sqlalchemy import func, select, update

from rootcause.core.database import Sessions
from rootcause.core.errors import ConflictError
from rootcause.investigation.models import ApiCall, Investigation
from rootcause.llm.errors import BudgetExceededError
from rootcause.llm.ledger import PlannedCall, Receipt


class InvestigationLedger:
    """Every method is its own short transaction. None is open during a model call."""

    def __init__(self, sessions: Sessions, claim: Investigation) -> None:
        self._sessions = sessions
        self._claim = claim

    async def reserve(self, call: PlannedCall) -> uuid.UUID:
        async with self._sessions.begin() as session:
            # The lock makes parallel steps take turns, so they cannot both spend the rest.
            current = await session.scalar(
                select(Investigation)
                .where(
                    Investigation.id == self._claim.id,
                    Investigation.status == "running",
                    Investigation.attempts == self._claim.attempts,
                )
                .with_for_update()
            )
            if current is None:
                raise ConflictError("another worker has taken over this investigation")
            left = current.cost_limit_usd - current.cost_usd
            if call.max_cost_usd > left:
                raise BudgetExceededError(
                    f"{call.step} may cost up to ${call.max_cost_usd}, and ${left} is left"
                )
            current.cost_usd += call.max_cost_usd
            record = ApiCall(
                id=uuid.uuid4(),
                investigation_id=current.id,
                step=call.step,
                model=call.model,
                prompt_version=call.prompt_version,
                status="reserved",
                cost_usd=call.max_cost_usd,
            )
            session.add(record)
            return record.id

    async def settle(self, call_id: uuid.UUID, receipt: Receipt) -> None:
        await self._finish(
            call_id,
            receipt.cost_usd,
            status="completed",
            response_id=receipt.response_id,
            duration_ms=receipt.duration_ms,
            input_tokens=receipt.usage.input_tokens,
            cached_tokens=receipt.usage.cached_tokens,
            cache_write_tokens=receipt.usage.cache_write_tokens,
            output_tokens=receipt.usage.output_tokens,
            reasoning_tokens=receipt.usage.reasoning_tokens,
        )

    async def release(self, call_id: uuid.UUID) -> None:
        await self._finish(call_id, Decimal(0), status="rejected")

    async def _finish(self, call_id: uuid.UUID, cost: Decimal, **values: str | int | None) -> None:
        """Works without a valid claim: the money is spent, whoever owns the work now."""
        async with self._sessions.begin() as session:
            record = await session.scalar(
                select(ApiCall)
                .where(ApiCall.id == call_id, ApiCall.status == "reserved")
                .with_for_update()
            )
            if record is None:
                return
            await session.execute(
                update(Investigation)
                .where(Investigation.id == record.investigation_id)
                .values(cost_usd=Investigation.cost_usd + (cost - record.cost_usd))
            )
            record.cost_usd = cost
            record.finished_at = func.now()
            for name, value in values.items():
                setattr(record, name, value)
