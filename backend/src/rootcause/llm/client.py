"""Ask a model a question and get back a validated object.

There is one retry loop, here. The SDK's own retries are off: they would be invisible to
the ledger, and two nested loops multiply the number of calls.
"""

import asyncio
import hashlib
import json
import random
import time
from collections.abc import Awaitable, Callable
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


@dataclass(frozen=True)
class ModelRequest[T: BaseModel]:
    step: str  # what the call is for, as shown in the cost records
    instructions: str  # ours
    data: str  # untrusted: telemetry, logs, retrieved documents
    answer: type[T]
    max_output_tokens: int  # includes reasoning

    @property
    def schema(self) -> dict[str, Any]:
        schema = pydantic_function_tool(self.answer)["function"]["parameters"]
        return dict(schema)

    @property
    def prompt_version(self) -> str:
        """Changes whenever the prompt or the answer format does, so nobody can forget it."""
        text = json.dumps([self.instructions, self.schema], sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:12]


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
        return _read_answer(response, request.answer)

    def _payload(self, request: ModelRequest[Any]) -> dict[str, Any]:
        return {
            "model": self._model,
            "instructions": request.instructions,
            "input": request.data,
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


def _read_answer[T: BaseModel](response: Response, answer: type[T]) -> T:
    if response.status != "completed":
        reason = response.incomplete_details.reason if response.incomplete_details else None
        raise ModelOutputError(f"the answer is {response.status}: {reason}")
    for item in response.output:
        if item.type == "message" and any(part.type == "refusal" for part in item.content):
            raise ModelRefusedError("the model declined to answer")
    try:
        return answer.model_validate_json(response.output_text)
    except ValidationError as error:
        fields = sorted({".".join(map(str, e["loc"])) or "whole answer" for e in error.errors()})
        raise ModelOutputError(f"the answer does not match its schema: {fields}") from None


def create_model_client(settings: Settings) -> ModelClient:
    key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else ""
    if not key:
        raise ModelNotConfiguredError("OPENAI_API_KEY is not set")
    return ModelClient(AsyncOpenAI(api_key=key), settings.openai_model, settings.openai_effort)
