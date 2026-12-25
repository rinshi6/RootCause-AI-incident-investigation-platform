# Phase 6: calling OpenAI within a budget

## What was built

A client that asks a model a question, returns a validated object, and cannot spend more than it may. Investigations do not use it yet. Phase 7 connects the two.

| File (under `backend/src/rootcause/`) | Purpose |
|---|---|
| `llm/client.py` | `ModelRequest`, and `ModelClient` with retries and a circuit breaker |
| `llm/pricing.py` | Prices, the real cost of a call, and the most it can cost |
| `llm/ledger.py` | The reserve, settle and release rules, and an in-memory version |
| `llm/errors.py` | Why there is no usable answer |
| `llm/__main__.py` | One small call to check your key |
| `investigation/ledger.py` | The same rules in PostgreSQL, for one investigation |
| `backend/migrations/versions/0003_api_usage.py` | Table `api_usage`, one row per attempt |
| `backend/tests/fake_openai.py` | A simulated OpenAI server |

```mermaid
stateDiagram-v2
  [*] --> reserved: before the attempt, highest possible cost
  reserved --> completed: answer received, real cost
  reserved --> rejected: 4xx, 429 or 503, no cost
  reserved --> reserved: timeout, 500 or crash, cost stays
```

## Ideas to understand

**Reserve, then settle.** A hotel blocks an amount on your card at check-in and charges the real bill at check-out. We do the same before every attempt. If you only add up costs afterwards, you notice the overrun when the money is gone.

**Unknown outcomes.** After a timeout, nobody knows whether OpenAI did the work and charged for it. We count the full reservation. It may be too much, but it is never too little.

**Bytes as an upper bound.** Every token stands for at least one byte. So a request of 3,000 bytes has at most 3,000 tokens, plus a small allowance for the markers around messages. No tokenizer is needed. The price is a bound about four times too high.

**Structured Outputs.** The model is forced to follow a JSON schema built from a Pydantic class. That guarantees the *shape* of a complete answer. It does not guarantee that the content is true, and an answer can still be refused or cut off. We validate again on our side.

**Not every 429 is the same.** "Too many requests" goes away after a pause. "Your balance is empty" does not. Both arrive as 429, and only the code tells them apart.

**Backoff with jitter.** The pauses grow: about 1, 2, then 4 seconds. The random part keeps a hundred clients from coming back at the same moment. If the server names a pause, we follow it.

**Circuit breaker.** After three failed calls in a row, the client stops asking for a minute and fails at once. That gives us a quick fallback, and gives the provider room to recover.

**Reasoning tokens.** The model thinks before it answers. You do not see these tokens, but you pay for them as output, and `max_output_tokens` includes them. A limit that is too small can cost money and return nothing.

## Run and verify

New tables, once, with the containers running:

```powershell
uv run python -m rootcause.manage migrate
```

Tests, without a key and without cost:

```powershell
uv run pytest backend/tests/unit/test_llm.py
uv run pytest -m integration backend/tests/integration/test_ledger.py
```

Your first real call:

1. Create a key on the [OpenAI platform](https://platform.openai.com/api-keys), and set a small monthly limit for the project there.
2. Write it into `.env` as `OPENAI_API_KEY=...`. Never put it into code, a chat or a commit.
3. Run `uv run python -m rootcause.llm`. Expected: the highest possible cost, about $0.0022, and "Nothing was sent".
4. Run `uv run python -m rootcause.llm --pay`. Expected: a suspect with a reason, then the real cost, which should be clearly lower.

## Common errors

| Message | Cause and fix |
|---|---|
| `OPENAI_API_KEY is not set` | Add it to `.env` |
| `OpenAI answered 401 invalid_api_key` | The key is wrong or was deleted |
| `OpenAI answered 429 credit_balance_exhausted` | Add credit. A ChatGPT subscription does not include API credit |
| `no price is known for ...` | `OPENAI_MODEL` is not in `llm/pricing.py`. Add its price from the official page |
| `the answer is incomplete: max_output_tokens` | Reasoning used up the output limit. Raise `max_output_tokens` or lower `OPENAI_EFFORT` |
| `budget_exceeded` | The next call *might* have passed the limit. Raise `max_cost_usd`, or send less data |

## Interview discussion

**"How do you control LLM cost?"** Every attempt reserves its highest possible cost in the database before it is sent. The row is locked, so parallel steps cannot both spend the last cent. After the answer, the real cost replaces the reservation. If the outcome is unknown, the reservation stays.

**"Why not use the SDK's retries?"** They work, but they are invisible. If a call times out twice and succeeds the third time, I may have paid three times and recorded one. My loop records each attempt.

**"How do you test this without paying?"** I replace the HTTP transport under the real SDK. So the tests cover the SDK's parsing and errors as well as my code. The test setup also overwrites the API key.

**"What does Structured Outputs not solve?"** Truth. The model can return perfectly valid JSON that blames the wrong service or cites evidence that does not exist. That needs the verifier in Phase 7.

**"What is the weak point of your limit?"** The price table is maintained by hand. If OpenAI raises prices, my numbers are too low until I update them. That is why there is also a limit in OpenAI's dashboard.

## Planned for later

The specification lists more OpenAI features. They arrive with the feature that needs them:

| Feature | Phase |
|---|---|
| Function calling and tools | 7 |
| Embeddings | 8 |
| Response caching | 10, where the same evaluation runs again and again |
| Streaming | With the chat assistant. An investigation shows progress per step, and half a JSON object is of no use to a reader |

## Assignments

1. **Break the reservation.** In `investigation/ledger.py`, remove `.with_for_update()` and run `test_ledger.py` several times. Explain what two parallel transactions see.
2. **Measure the bound.** After a real call, compare the reported input tokens with the bytes sent. How far above the truth is the bound? What would you gain from the token counting endpoint, and what would you lose?
3. **Add a jitter test.** Show with 1,000 simulated clients how many come back in the same 100 ms, with and without the random part.
