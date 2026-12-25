"""Book the highest possible cost before a call, and the real cost after it.

If the outcome stays unknown, because of a timeout or a crash, the booking stays too.
The provider may have charged for the call, so counting it is the safe choice.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from rootcause.llm.errors import BudgetExceededError
from rootcause.llm.pricing import Usage


@dataclass(frozen=True)
class PlannedCall:
    step: str
    model: str
    prompt_version: str
    max_cost_usd: Decimal


@dataclass(frozen=True)
class Receipt:
    response_id: str | None
    usage: Usage
    cost_usd: Decimal
    duration_ms: int


class Ledger(Protocol):
    async def reserve(self, call: PlannedCall) -> uuid.UUID:
        """Raise `BudgetExceededError` if the call might exceed the limit."""

    async def settle(self, call_id: uuid.UUID, receipt: Receipt) -> None:
        """Replace the reservation with the real cost."""

    async def release(self, call_id: uuid.UUID) -> None:
        """The provider turned the call away, so it cost nothing."""


class MemoryLedger:
    """For tests and for calls outside an investigation."""

    def __init__(self, limit_usd: Decimal) -> None:
        self.limit_usd = limit_usd
        self.booked: dict[uuid.UUID, Decimal] = {}
        self.receipts: list[Receipt] = []

    @property
    def total_usd(self) -> Decimal:
        return sum(self.booked.values(), Decimal(0))

    async def reserve(self, call: PlannedCall) -> uuid.UUID:
        if self.total_usd + call.max_cost_usd > self.limit_usd:
            raise BudgetExceededError(f"{call.step} may cost up to ${call.max_cost_usd}")
        call_id = uuid.uuid4()
        self.booked[call_id] = call.max_cost_usd
        return call_id

    async def settle(self, call_id: uuid.UUID, receipt: Receipt) -> None:
        self.booked[call_id] = receipt.cost_usd
        self.receipts.append(receipt)

    async def release(self, call_id: uuid.UUID) -> None:
        self.booked[call_id] = Decimal(0)
