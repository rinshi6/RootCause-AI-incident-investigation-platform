# Phase 7: the investigation workflow

## What was built

A workflow in which the model investigates with tools, and code decides whether its answer is acceptable. If the model fails in any way, the statistics answer instead.

| File (under `backend/src/rootcause/`) | Purpose |
|---|---|
| `investigation/workflow.py` | The LangGraph graph: steps, order, fallbacks, resume |
| `investigation/findings.py` | Evidence, the answer format, and the checks an answer must pass |
| `investigation/tools.py` | Five tools, bound to one incident |
| `investigation/prompts.py` | The two prompts |
| `investigation/runbooks.toml` | The approved corrective actions |
| `investigation/recorder.py` | Progress in the database, and the checkpoint store |
| `investigation/reports.py` | Reports, approvals, feedback, progress |
| `incidents/topology.py` | Who calls whom in Online Boutique |
| `api/routers/results.py` | The new endpoints |
| `evaluation/model.py` | Compares the model with the statistics |

```mermaid
flowchart LR
  S([Start]) --> M[metrics]
  S --> D[dependencies]
  M --> C[collect]
  D --> C
  C -->|nothing unusual| E([End])
  C -->|statistical variant| ST[statistics]
  C -->|model variant| R[root_cause]
  R -->|asks for tools| T[tools]
  T --> R
  R -->|answers| V[verify]
  V -->|rejected once| R
  V -->|rejected twice| ST
  R -->|model fails| ST
  V -->|accepted| A[advice]
  A -->|model fails| SA[standard_advice]
  A --> E
  ST --> SA
  SA --> E
```

## Ideas to understand

**A graph instead of one long function.** Each box is a small step that takes the state and returns changes to it. LangGraph runs the steps, runs independent ones at the same time, and saves the state after each one.

**Checkpoints.** The state is saved in PostgreSQL before the next step starts. If a worker dies after three paid model calls, the next worker starts with the fourth. Without checkpoints, it would pay for the first three again. The one call that was in progress can still be lost, and its reservation stays.

**State and context.** The state is plain data, because it must survive a crash. The telemetry, the database connection and the model client are the *context*: each worker creates them anew.

**The tool loop.** The model cannot run anything. It writes "I would like `detect_anomalies` for `redis`", our code decides whether to do that, and the result goes into the next request. Since OpenAI stores nothing for us (`store=False`), every request repeats the whole conversation, including the model's encrypted thoughts.

**Evidence IDs.** Code gives every observation a number, such as E-07. The model can only point to numbers it received. This turns "is this explanation made up?" into a question that a program can partly answer.

**What the verifier checks.** That each cited ID exists, each service exists, each hypothesis has evidence about its own service, and each number in the text is a value of the evidence it cites. It does **not** check whether the reasoning is right, and it does not read numbers written as words.

**Approved actions.** The model picks actions from a reviewed list by ID. The text about risk and rollback comes from the list, not from the model. Nothing is ever executed: a person approves or rejects, and the platform records it.

**Prompt injection.** Assume that a hostile text fools the model completely. What can it then do? Ask for tools that do not exist, name services that do not exist, cite evidence that does not exist. Each of these is refused in code. What remains is a wrong but well-formed answer, like any other mistake of the model.

**Progress as snapshots.** `GET /investigations/{id}/events` sends the complete progress after every change. A browser that reloads gets the current picture at once, so there is no history to replay.

## Run and verify

The database needs new tables, and the import adds the call graph to services you already have:

```powershell
uv run python -m rootcause.manage migrate
uv run python -m rootcause            # terminal 1
uv run python -m rootcause.worker     # terminal 2
```

Then, on http://127.0.0.1:8000/docs:

1. `POST /datasets/import` with `{"dataset": "re1-ob"}`. Repeating it is safe.
2. `POST /incidents/{id}/investigate` with `{}` for the free statistical variant.
3. `GET /incidents/{id}/report`. Expected: a summary, a timeline, suspects with evidence IDs, and recommendations with status `pending`.
4. `POST /incidents/{id}/recommendations/{recommendation_id}/decision` with `{"approved": true}`. A second decision gives 409.

`{"variant": "llm_no_rag"}` uses the model and **costs money**, at most `max_cost_usd` (default $0.05). Without a key it falls back to the statistics and says so in `fallback_reason`.

Tests, without cost:

```powershell
uv run pytest backend/tests/unit/test_findings.py backend/tests/unit/test_workflow.py
uv run pytest -m integration backend/tests/integration/test_workflow.py
```

The integration tests create the database `rootcause_test` on the server that `.env` points to, and delete it first if it exists.

Compare the model with the statistics:

```powershell
uv run python -m rootcause.evaluation.model --cases 5          # shows the highest cost, sends nothing
uv run python -m rootcause.evaluation.model --cases 5 --pay    # costs at most $0.25
```

Change prompts only while looking at `development` cases. Use `--split validation` to choose between finished versions.

## Common errors

| Message | Cause and fix |
|---|---|
| `relation "checkpoints" does not exist` | Run `rootcause.manage migrate` |
| `fallback_reason: model_not_configured` | The worker found no `OPENAI_API_KEY`. Add it and restart the worker |
| `fallback_reason: answer_rejected` | The model broke the rules twice. The worker log shows how many problems there were |
| `fallback_reason: budget_exceeded` | The next turn might have passed the limit. Raise `max_cost_usd` |
| No recommendations | No approved action fits, for example when only the request load changed |
| No shared-dependency evidence | The incident was imported before Phase 7. Import the dataset again |

## Interview discussion

**"Is this a multi-agent system?"** It is a workflow with one agentic step. The model decides freely which questions to ask. Code decides everything else. I could call every step an agent, but a z-score does not need one.

**"How do you prevent hallucinations?"** I cannot prevent them, so I limit what gets through. The model cites evidence by ID, and a program checks IDs, services and numbers. It gets one chance to correct itself. After that, the statistics answer. I can still get a wrong conclusion from true facts, and that is what the evaluation measures.

**"What happens if a worker crashes in the middle?"** Its lease runs out, another worker claims the job, and LangGraph continues after the last finished step. A test breaks the workflow after two paid calls and shows that the second attempt pays only for the missing one.

**"How do you handle prompt injection?"** Not with a clever prompt. The tools are read-only and bound to one incident, the answer has to pass the checks, and nothing the model writes is executed. My test assumes the attack worked and shows that the result is the same as without the model.

**"What did LangGraph cost you?"** 27 more packages, and two defaults I had to change. It reports every step to an outside service, LangSmith, when a certain environment variable is set, so I switch that off in code. And when it loads a checkpoint, it can import and run any Python function named in it. Whoever can write to that table could run code in the worker, so I allow only plain data.

**"What would you do differently at scale?"** Each investigation writes a checkpoint and two progress updates per step, which took the statistical variant from 0.04 to 0.42 seconds on my laptop. Next to a model call of several seconds that does not matter. For thousands of statistical runs I would skip the checkpoints.

## Assignments

1. **Read a rejection.** In `test_workflow.py`, plant an answer with a wrong number and print `server.requests[1]["input"][-1]`. Would you understand from this text what to fix? Improve the wording in `check_answer`.
2. **Close a gap.** The verifier does not read numbers written as words ("ninety times"). Write a failing test, then extend `wrong_numbers`. Decide which words must stay allowed, and why.
3. **Add a tool.** Write `get_first_anomaly`, which returns the service whose metrics became unusual first. Add tests for good and bad arguments. Then argue whether the model needs it, given the evidence it already has.
