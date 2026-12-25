"""Ask a model a question and get back a validated object, or the tools it wants to use.

There is one retry loop, here. The SDK's own retries are off: they would be invisible to
the ledger, and two nested loops multiply the number of calls.
"""

import asyncio
import hashlib
import json
import random
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Literal

import structlog
from openai import APIConnectionError, APIStatusError, AsyncOpenAI, pydantic_function_tool
from openai.types.responses import Response
from pydantic import BaseModel, ValidationError

from rootcause.core.config import Settings
from rootcause.llm.errors import (
    ModelNotConfiguredError,
    ModelOutputError,
    ModelRefusedError,
    ModelRejectedError,
    ModelUnavailableError,
)
from rootcause.llm.ledger import Ledger, PlannedCall, Receipt
from rootcause.llm.pricing import PRICES, Usage, cost, highest_cost

log = structlog.get_logger()
Effort = Literal["none", "low", "medium", "high"]

MAX_ATTEMPTS = 4
DEADLINE_S = 180.0  # for all attempts of one call together
FAILURES_TO_OPEN = 3
OPEN_S = 60.0

# These arrive as 429, like a rate limit, but waiting does not fix them.
_BILLING_CODES = {
    "insufficient_quota",
    "credit_balance_exhausted",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
}


def _strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    return dict(pydantic_function_tool(model)["function"]["parameters"])


@dataclass(frozen=True)
class Tool:
    """Something the model may ask for. The caller decides what happens then."""

    name: str
    description: str
    arguments: type[BaseModel]

    @property
    def definition(self) -> dict[str, Any]:
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": _strict_schema(self.arguments),
            "strict": True,
        }


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: str  # JSON written by the model, not validated yet


@dataclass(frozen=True)
class Turn[T: BaseModel]:
    """Either an answer or tool calls."""

    answer: T | None
    calls: tuple[ToolCall, ...]
    items: list[dict[str, Any]]  # to be sent back in the `history` of the next request


@dataclass(frozen=True)
class ModelRequest[T: BaseModel]:
    step: str  # what the call is for, as shown in the cost records
    instructions: str  # ours
    data: str  # untrusted: telemetry, logs, retrieved documents
    answer: type[T]
    max_output_tokens: int  # includes reasoning
    tools: Sequence[Tool] = ()
    history: Sequence[dict[str, Any]] = ()  # earlier turns: the provider stores nothing
    must_answer: bool = False  # tools stay in the prompt but cannot be called

    @property
    def schema(self) -> dict[str, Any]:
        return _strict_schema(self.answer)

    @property
    def prompt_version(self) -> str:
        """Changes whenever the prompt or a format does, so nobody can forget it."""
        parts = [self.instructions, self.schema, *(tool.definition for tool in self.tools)]
        return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:12]


class ModelClient:
    """Keep one per process, because it remembers whether the provider is failing."""

    def __init__(
        self,
        api: AsyncOpenAI,
        model: str,
        effort: Effort = "low",
        timeout_s: float = 90.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if model not in PRICES:
            raise ModelNotConfiguredError(f"no price is known for {model}, so no limit can hold")
        self._api = api.with_options(max_retries=0, timeout=timeout_s)
        self._model = model
        self._price = PRICES[model]
        self._effort = effort
        self._sleep = sleep
        self._clock = clock
        self._failures = 0
        self._open_until = float("-inf")

    async def respond[T: BaseModel](self, request: ModelRequest[T], ledger: Ledger) -> T:
        """For requests without tools."""
        turn = await self.take_turn(request, ledger)
        if turn.answer is None:
            raise ModelOutputError("the model called a tool instead of answering")
        return turn.answer

    async def take_turn[T: BaseModel](self, request: ModelRequest[T], ledger: Ledger) -> Turn[T]:
        if self._clock() < self._open_until:
            raise ModelUnavailableError("the model failed repeatedly; waiting before a new try")
        try:
            response = await self._call(request, ledger)
        except ModelUnavailableError:
            self._failures += 1
            if self._failures >= FAILURES_TO_OPEN:
                # One more failure after the pause closes the door again at once.
                self._open_until = self._clock() + OPEN_S
                log.error("model_circuit_opened", seconds=OPEN_S)
            raise
        self._failures = 0
        return _read_turn(response, request)

    def _payload(self, request: ModelRequest[Any]) -> dict[str, Any]:
        payload = {
            "model": self._model,
            "instructions": request.instructions,
            "input": [{"role": "user", "content": request.data}, *request.history],
            "max_output_tokens": request.max_output_tokens,
            "reasoning": {"effort": self._effort},
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": request.answer.__name__,
                    "strict": True,
                    "schema": request.schema,
                }
            },
            "service_tier": "default",  # the tier that our prices are for
            "store": False,
        }
        if request.tools:
            payload["tools"] = [tool.definition for tool in request.tools]
            payload["tool_choice"] = "none" if request.must_answer else "auto"
        return payload

    def max_cost(self, request: ModelRequest[Any]) -> PlannedCall:
        payload = self._payload(request)
        size = len(json.dumps(payload, ensure_ascii=False).encode())
        most = highest_cost(self._price, size, request.max_output_tokens)
        return PlannedCall(request.step, self._model, request.prompt_version, most)

    async def _call(self, request: ModelRequest[Any], ledger: Ledger) -> Response:
        payload, planned = self._payload(request), self.max_cost(request)
        deadline = self._clock() + DEADLINE_S
        problem = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            call_id = await ledger.reserve(planned)
            started = self._clock()
            hint = None
            try:
                response: Response = await self._api.responses.create(**payload)
            except APIStatusError as error:
                problem = f"{error.status_code} {error.code} (request {error.request_id})"
                # Turned away before any work. After other server errors we cannot know.
                if error.status_code < 500 or error.status_code == 503:
                    await ledger.release(call_id)
                if not _worth_retrying(error):
                    raise ModelRejectedError(f"OpenAI answered {problem}") from None
                hint = _server_delay(error)
            except APIConnectionError as error:  # includes timeouts
                problem = type(error).__name__
            else:
                await self._settle(ledger, call_id, response, started)
                return response

            # Between half and all of 1, 2, 4 seconds, so that clients spread out.
            delay = hint if hint is not None else 2 ** (attempt - 1) * random.uniform(0.5, 1)  # noqa: S311
            log.warning("model_attempt_failed", step=request.step, attempt=attempt, problem=problem)
            if attempt == MAX_ATTEMPTS or self._clock() + delay >= deadline:
                break
            await self._sleep(delay)
        raise ModelUnavailableError(f"OpenAI did not answer, last problem: {problem}")

    async def _settle(
        self, ledger: Ledger, call_id: Any, response: Response, started: float
    ) -> None:
        if response.usage is None:
            log.warning("model_usage_missing", response_id=response.id)
            return  # the reservation stays
        usage = Usage(
            input_tokens=response.usage.input_tokens,
            cached_tokens=response.usage.input_tokens_details.cached_tokens,
            cache_write_tokens=response.usage.input_tokens_details.cache_write_tokens,
            output_tokens=response.usage.output_tokens,
            reasoning_tokens=response.usage.output_tokens_details.reasoning_tokens,
        )
        duration_ms = round((self._clock() - started) * 1000)
        receipt = Receipt(response.id, usage, cost(self._price, usage), duration_ms)
        await ledger.settle(call_id, receipt)


def _worth_retrying(error: APIStatusError) -> bool:
    if error.response.headers.get("x-should-retry") == "false":
        return False
    if {error.code, error.type} & _BILLING_CODES:
        return False
    return error.status_code in (408, 409, 429) or error.status_code >= 500


def _server_delay(error: APIStatusError) -> float | None:
    """How long the server asks us to wait. A date is allowed as well as a number."""
    headers = error.response.headers
    delay = None
    try:
        if "retry-after-ms" in headers:
            delay = float(headers["retry-after-ms"]) / 1000
        elif "retry-after" in headers:
            value = headers["retry-after"]
            try:
                delay = float(value)
            except ValueError:
                delay = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
    except (ValueError, TypeError):
        return None
    return delay if delay is not None and delay > 0 else None


def _read_turn[T: BaseModel](response: Response, request: ModelRequest[T]) -> Turn[T]:
    if response.status != "completed":
        reason = response.incomplete_details.reason if response.incomplete_details else None
        raise ModelOutputError(f"the answer is {response.status}: {reason}")
    items = [item.to_dict() for item in response.output]
    calls = tuple(
        ToolCall(item.call_id, item.name, item.arguments)
        for item in response.output
        if item.type == "function_call"
    )
    if calls:
        if request.must_answer:
            raise ModelOutputError("the model called a tool instead of answering")
        return Turn(None, calls, items)
    for item in response.output:
        if item.type == "message" and any(part.type == "refusal" for part in item.content):
            raise ModelRefusedError("the model declined to answer")
    # PostgreSQL cannot store this character, and no answer needs it.
    text = response.output_text.replace("\\u0000", "")
    try:
        return Turn(request.answer.model_validate_json(text), (), items)
    except ValidationError as error:
        fields = sorted({".".join(map(str, e["loc"])) or "whole answer" for e in error.errors()})
        raise ModelOutputError(f"the answer does not match its schema: {fields}") from None


def create_model_client(settings: Settings) -> ModelClient:
    key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else ""
    if not key:
        raise ModelNotConfiguredError("OPENAI_API_KEY is not set")
    return ModelClient(AsyncOpenAI(api_key=key), settings.openai_model, settings.openai_effort)
