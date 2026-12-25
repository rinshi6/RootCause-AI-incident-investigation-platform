import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from email.utils import format_datetime

import httpx2
import pytest
from pydantic import BaseModel, Field, SecretStr

from rootcause.core.config import Settings
from rootcause.llm.client import (
    MAX_ATTEMPTS,
    OPEN_S,
    ModelClient,
    ModelRequest,
    create_model_client,
)
from rootcause.llm.errors import (
    BudgetExceededError,
    ModelNotConfiguredError,
    ModelOutputError,
    ModelRefusedError,
    ModelRejectedError,
    ModelUnavailableError,
)
from rootcause.llm.ledger import MemoryLedger
from rootcause.llm.pricing import MAX_INPUT_TOKENS, PRICES, Usage, cost, highest_cost

from ..fake_openai import FakeOpenAI, Reply, completed, failure, message

LUNA = PRICES["gpt-6-luna"]
REAL_COST = Decimal("0.000290")  # of `completed()`, calculated in the first test


class Answer(BaseModel):
    service: str = Field(min_length=1)
    reason: str


REQUEST = ModelRequest("test", "Find the cause.", "cart: café 9", Answer, 2_000)


class Time:
    """A clock that only moves when somebody sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make(*replies: Reply) -> tuple[ModelClient, FakeOpenAI, MemoryLedger, Time]:
    server, clock = FakeOpenAI(*replies), Time()
    client = ModelClient(server.api, "gpt-6-luna", sleep=clock.sleep, clock=lambda: clock.now)
    return client, server, MemoryLedger(Decimal("0.05")), clock


def test_cost_matches_hand_calculation() -> None:
    usage = Usage(1000, 200, 300, 400, 100)
    # 500 plain, 200 cached, 300 written, 400 out:
    # 500 * 0.10 + 200 * 0.01 + 300 * 0.125 + 400 * 0.50 = 289.5, per million, rounded up
    assert cost(LUNA, usage) == REAL_COST


def test_highest_cost_covers_every_kind_of_usage() -> None:
    most = highest_cost(LUNA, 1000, 400)
    for cached, written in [(0, 0), (1000, 0), (0, 1000), (200, 300)]:
        assert cost(LUNA, Usage(1000, cached, written, 400, 400)) < most
    with pytest.raises(ValueError, match="too large"):
        highest_cost(LUNA, MAX_INPUT_TOKENS, 1)


async def test_null_characters_are_removed() -> None:
    client, _, ledger, _ = make(completed('{"service": "ca\\u0000rt", "reason": "cpu"}'))
    assert (await client.respond(REQUEST, ledger)).service == "cart"


async def test_answer_is_validated_and_paid() -> None:
    client, server, ledger, _ = make(completed())
    answer = await client.respond(REQUEST, ledger)
    assert answer == Answer(service="cart", reason="cpu")
    assert ledger.total_usd == REAL_COST

    (sent,) = server.requests
    assert (sent["store"], sent["service_tier"]) == (False, "default")
    assert sent["instructions"] == "Find the cause."
    assert sent["input"] == [{"role": "user", "content": "cart: café 9"}]
    assert "tools" not in sent
    schema = sent["text"]["format"]
    assert schema["strict"] is True
    assert schema["schema"]["additionalProperties"] is False
    assert schema["schema"]["required"] == ["service", "reason"]


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (completed("not json"), ModelOutputError),
        (completed('{"service": "", "reason": "x"}'), ModelOutputError),
        (completed('{"service": "cart"}'), ModelOutputError),
        (
            completed(
                '{"service": "ca',
                status="incomplete",
                incomplete_details={"reason": "max_output_tokens"},
            ),
            ModelOutputError,
        ),
        (
            completed(output=[message({"type": "refusal", "refusal": "no"})]),
            ModelRefusedError,
        ),
    ],
    ids=["no-json", "rule-broken", "field-missing", "cut-off", "refusal"],
)
async def test_unusable_answers_are_errors_but_still_paid(
    reply: httpx2.Response, error: type[Exception]
) -> None:
    client, server, ledger, _ = make(reply)
    with pytest.raises(error):
        await client.respond(REQUEST, ledger)
    assert len(server.requests) == 1
    assert ledger.total_usd == REAL_COST


async def test_rate_limits_and_overload_are_retried_with_growing_pauses() -> None:
    client, server, ledger, clock = make(
        failure(429, "rate_limit_exceeded"), failure(503), failure(503), completed()
    )
    await client.respond(REQUEST, ledger)
    assert len(server.requests) == 4
    for slept, longest in zip(clock.slept, (1, 2, 4), strict=True):
        assert longest / 2 <= slept <= longest
    assert ledger.total_usd == REAL_COST  # the rejected attempts were free


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"retry_after": "7"}, 7),
        ({"retry_after_ms": "2500", "retry_after": "9"}, 2.5),
    ],
    ids=["seconds", "milliseconds"],
)
async def test_server_decides_the_pause(headers: dict[str, str], expected: float) -> None:
    client, _, ledger, clock = make(failure(429, **headers), completed())
    await client.respond(REQUEST, ledger)
    assert clock.slept == [expected]


async def test_server_may_name_a_date() -> None:
    date = datetime.now(UTC) + timedelta(seconds=60)
    client, _, ledger, clock = make(failure(429, retry_after=format_datetime(date)), completed())
    await client.respond(REQUEST, ledger)
    assert 30 < clock.slept[0] <= 60


async def test_no_waiting_beyond_the_deadline() -> None:
    client, server, ledger, clock = make(failure(429, retry_after="3600"))
    with pytest.raises(ModelUnavailableError):
        await client.respond(REQUEST, ledger)
    assert (len(server.requests), clock.slept) == (1, [])


@pytest.mark.parametrize(
    "reply",
    [
        failure(429, "credit_balance_exhausted"),
        failure(429, "project_spend_limit_exceeded"),
        failure(401, "invalid_api_key"),
        failure(400),
        failure(503, x_should_retry="false"),
    ],
    ids=["no-credit", "spend-limit", "wrong-key", "bad-request", "server-says-stop"],
)
async def test_hopeless_errors_are_not_retried(reply: httpx2.Response) -> None:
    client, server, ledger, _ = make(reply)
    with pytest.raises(ModelRejectedError) as caught:
        await client.respond(REQUEST, ledger)
    assert len(server.requests) == 1
    assert ledger.total_usd == 0
    assert "secret detail" not in str(caught.value)


@pytest.mark.parametrize(
    "reply", [httpx2.ReadTimeout("slow"), failure(500)], ids=["timeout", "500"]
)
async def test_unknown_outcomes_keep_their_reservation(reply: Reply) -> None:
    client, _, ledger, _ = make(reply, completed())
    await client.respond(REQUEST, ledger)
    assert ledger.total_usd == client.max_cost(REQUEST).max_cost_usd + REAL_COST


async def test_retries_stop_at_the_budget() -> None:
    client, server, _, _ = make(*[httpx2.ReadTimeout("slow")] * MAX_ATTEMPTS)
    most = client.max_cost(REQUEST).max_cost_usd
    ledger = MemoryLedger(most * 2)
    with pytest.raises(BudgetExceededError):
        await client.respond(REQUEST, ledger)
    assert len(server.requests) == 2
    assert ledger.total_usd <= ledger.limit_usd


async def test_circuit_opens_after_repeated_failures_and_closes_again() -> None:
    client, server, ledger, clock = make(*[failure(503)] * 3 * MAX_ATTEMPTS, completed())
    for _ in range(3):
        with pytest.raises(ModelUnavailableError):
            await client.respond(REQUEST, ledger)
    sent = len(server.requests)
    with pytest.raises(ModelUnavailableError, match="waiting"):
        await client.respond(REQUEST, ledger)
    assert len(server.requests) == sent == 3 * MAX_ATTEMPTS

    clock.now += OPEN_S
    assert (await client.respond(REQUEST, ledger)).service == "cart"


def test_prompt_version_follows_prompt_and_schema() -> None:
    class Other(BaseModel):
        service: str

    versions = {
        REQUEST.prompt_version,
        ModelRequest("test", "Find a cause.", "", Answer, 1).prompt_version,
        ModelRequest("test", "Find the cause.", "", Other, 1).prompt_version,
    }
    assert len(versions) == 3
    same = ModelRequest("other step", "Find the cause.", "other data", Answer, 1)
    assert same.prompt_version == REQUEST.prompt_version


def test_missing_key_and_unknown_model_are_refused() -> None:
    settings = Settings.model_construct(openai_api_key=SecretStr(""))  # as in .env.example
    with pytest.raises(ModelNotConfiguredError, match="OPENAI_API_KEY"):
        create_model_client(settings)
    with pytest.raises(ModelNotConfiguredError, match="no price"):
        ModelClient(FakeOpenAI().api, "gpt-unknown")


async def test_highest_cost_uses_the_size_that_is_sent() -> None:
    client, server, ledger, _ = make(completed())
    await client.respond(REQUEST, ledger)
    size = len(json.dumps(server.requests[0], ensure_ascii=False).encode())
    assert client.max_cost(REQUEST).max_cost_usd == highest_cost(LUNA, size, 2_000)
