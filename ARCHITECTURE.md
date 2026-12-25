# Architecture

Status: design, partly built. The RE1-OB data pipeline, the database, the API for incidents, the worker, the statistical analysis the investigation workflow with its model step, the search for past incidents and the dashboard exist so far. The analysis of logs and traces does not. The model has only been tried on a few development and validation cases so far. The reasons behind the main choices are in [docs/decisions.md](docs/decisions.md).

## 1. Principles

1. **Statistics find, the model explains.** Python computes every number. The model only interprets numbers it is given.
2. **No claim without evidence.** Every conclusion cites evidence IDs, and code checks that they exist.
3. **Labels are unreachable at inference time.** This is enforced by database permissions, not by convention.
4. **Every step can fail without losing the investigation.**
5. **One deployable until there is a reason for more.**

## 2. High-level design

### Component diagram

```mermaid
flowchart TB
  UI["Next.js dashboard"]
  subgraph APP["Modular monolith (Python)"]
    API["API layer: auth, validation, SSE"]
    ING["ingestion"]
    PROC["processing"]
    ANOM["anomaly"]
    INC["incidents"]
    INV["investigation: LangGraph"]
    RET["retrieval"]
    NOT["notification"]
    OBS["observability"]
  end
  EVAL["evaluation: separate process and DB role"]
  PG[("PostgreSQL + pgvector")]
  RD[("Redis")]
  FS[("Parquet telemetry")]
  LAB[("eval schema: labels")]
  OAI["OpenAI API"]
  UI --> API
  API --> INC
  API --> INV
  ING --> PROC
  PROC --> FS
  ING --> LAB
  INV --> ANOM
  INV --> RET
  INV --> NOT
  ANOM --> FS
  INC --> PG
  INV --> PG
  RET --> PG
  API --> RD
  INV --> OAI
  RET --> OAI
  EVAL --> INV
  EVAL --> LAB
```

The API and the worker run the same codebase as two processes. The evaluation runner is a third process with its own database role.

### The 13 requested services

| Service | Module | Extract into a service when |
|---|---|---|
| Data ingestion | `ingestion` | Real-time ingestion needs independent scaling (first candidate) |
| Data processing | `processing` | It moves to Spark |
| Anomaly detection | `anomaly` | CPU load starts slowing investigations |
| Incident management | `incidents` | Probably never; it is the core |
| Agent orchestration and root cause analysis | `investigation` | Workers need separate scaling (second candidate) |
| Historical retrieval | `retrieval` | Other products need it |
| Recommendation | `investigation` (approved actions) | Not expected |
| Human review | `investigation` (decisions and feedback) | Not expected |
| Evaluation | `evaluation` | Already isolated |
| Notification | `notification` | Many channels exist |
| Observability | `observability` | It is a library, not a service |
| Dashboard | `frontend/` | Already separate |

**How extraction stays possible.** A module exposes one `service.py` interface and owns its tables. Other modules call that interface and never query its tables. An import-linter rule checks this in CI. To extract a module, replace its interface with an HTTP or queue client and move its tables.

### Data flow

```mermaid
flowchart LR
  Z["Zenodo zip"] -->|"MD5 check"| R["Raw archive, read-only"]
  R --> C["Canonicalize: names, units, gaps"]
  C --> W["Cut 480 s window, shift time, opaque ID"]
  W --> P[("Parquet: telemetry")]
  R --> L["Label extractor"]
  L --> E[("eval schema")]
  P --> RP["Replay clock"]
  RP --> A["Anomaly detection"]
  A --> EV["Evidence ledger"]
  EV --> M["LLM reasoning"]
  M --> V["Verifier"]
  V --> O["Report"]
  O --> S["Scorer"]
  E --> S
```

Telemetry and labels part ways at the first step and meet again only in the scorer.

### Investigation sequence

```mermaid
sequenceDiagram
  actor U as Engineer
  participant API
  participant DB as PostgreSQL
  participant W as Worker
  participant LLM as OpenAI
  U->>API: POST /incidents/{id}/investigate
  API->>DB: insert investigation (queued)
  API-->>U: 202 with investigation_id
  U->>API: GET /investigations/{id}/events (SSE)
  W->>DB: claim job (SKIP LOCKED)
  W->>W: detect anomalies, build evidence
  W->>DB: save evidence and checkpoint
  loop until answered, max 6 turns, within budget
    W->>LLM: evidence and tool definitions
    LLM-->>W: tool call or structured answer
    W->>DB: save tool call, tokens, cost
  end
  W->>W: verify citations and numbers
  W->>DB: save predictions and report
  API-->>U: SSE completed
  U->>API: POST /incidents/{id}/feedback
```

## 3. Agent workflow

In the model variants, two steps call a model: root cause and advice. The others are ordinary Python, because a z-score needs no language model.

**The graph** (step names as in the code):

```mermaid
flowchart TD
  S([Start]) --> M["metrics"]
  S --> D["dependencies"]
  M --> C["collect: number the evidence"]
  D --> C
  C -->|"nothing unusual"| E([End: abstain])
  C -->|"statistical variant"| ST["statistics"]
  C -->|"no RAG, or agentic"| R["root_cause: one model turn"]
  C -->|"vector or hybrid RAG"| H["history: search past incidents"]
  H --> R
  R -->|"asks for tools"| T["tools"]
  T --> R
  R -->|answers| V{"verify"}
  V -->|"rejected, first time"| R
  V -->|"rejected, second time"| ST
  R -->|"model fails or budget is used up"| ST
  V -->|"model abstains"| E
  V -->|accepted| A["advice (model)"]
  A -->|"model fails"| SA["standard_advice (rules)"]
  ST --> SA
  A --> E2([End])
  SA --> E2
```

**Added later:** log and trace analyzers run next to the first two when such telemetry exists.

The graph ends with recommendations in the state `pending`. A person decides through the API, and the graph does not wait for that, because no step follows the decision. The report is put together from the database when somebody asks for it.

| Requested agent | Implementation | Model call |
|---|---|---|
| A. Orchestrator | The order of the steps in the graph; LangGraph handles parallelism | No |
| B. Logs | Template mining, frequency change, first error, stack traces | Optional: name an unusual error group |
| C. Metrics | Detectors, scoring, first-anomaly time | No |
| D. Traces | Static call graph and shared dependencies now; span statistics when traces exist | No |
| E. History | Hybrid search | Embedding only |
| F. Root cause | Tool-using reasoning loop | **Yes** |
| G. Remediation | Chooses approved actions by ID and gives a reason; cannot change their text | **Yes**, in the same call as the summary |
| H. Report | Built from the database on request; the model writes the summary | **Yes**, see above |
| I. Evaluation | Deterministic scorers, run offline outside this graph; a person judges a sample of the explanations | No |

History retrieval runs *after* the analyzers because its query is built from what they find.

**In interviews, call this a workflow with one agentic step.** That is accurate, and explaining why it is not nine chatting agents is a stronger answer than claiming that it is.

### Variants compared in the evaluation

All variants receive the same incidents and the same statistical evidence, so a difference comes from the variant itself.

| Variant | Model | History retrieval |
|---|---|---|
| `statistical` | None | None |
| `llm_no_rag` | Yes | None; the search tool is removed |
| `llm_vector_rag` | Yes | Vector search, once, before reasoning |
| `llm_hybrid_rag` | Yes | Vector and BM25 with rank fusion and reranking, once, before reasoning |
| `llm_agentic_rag` | Yes | The model decides when to search, and with which query |

`search_similar_incidents` is therefore offered to the model only in `llm_agentic_rag`. The API uses `statistical` unless a request names another variant. It becomes the default only if it is significantly better on both test sets ([evaluation plan](docs/06-evaluation.md)).

## 4. Low-level design

### State and evidence

```python
class Evidence(BaseModel):
    id: str  # "E-07", assigned by code, never by the model
    kind: Literal["metric", "topology", "history"]  # logs and traces follow with their data
    service: str | None
    observed_at: int | None
    summary: str  # generated by a template
    values: dict[str, float]  # the only numbers that an explanation may contain
    source: str  # tool name and arguments, so it can be recomputed


class Hypothesis(BaseModel):
    service: str
    fault_type: FaultType | None  # None when the evidence does not show it
    support: Literal["strong", "moderate", "weak"]
    reasoning: str
    supporting: list[str]  # evidence IDs, at least one
    contradicting: list[str]


class RootCauseAnswer(BaseModel):
    abstained: bool
    abstain_reason: str | None
    hypotheses: list[Hypothesis]  # ranked, at most 5
    symptoms: list[str]  # services judged to be victims
```

The state of the graph is a `TypedDict` of plain data: findings, numbered evidence, the conversation with the model, counters and the result. Telemetry, the model client and the ledger are in a separate `Context`, which each worker creates anew. Parallel steps only append to `findings` and `gaps`; numbers are given afterwards in one place.

`support` is a word and not a percentage. Model-reported percentages are uncalibrated, and we should not display a number we cannot defend.

### Verifier

Plain Python that rejects an answer when:

- a cited evidence ID does not exist in this investigation, or is both supporting and contradicting;
- the reasoning mentions evidence that the hypothesis does not cite;
- a named service is not in the incident's service list;
- a hypothesis has no supporting evidence about the service it names (a past incident never counts, because its evidence names no service);
- a number in the reasoning does not match a value in the cited evidence, within rounding.

The first failure is returned to the model as feedback. The second triggers the statistical fallback, marked as such in the report. This catches invented references and numbers. It does **not** prove that the reasoning is sound; the evaluation measures that. Numbers written as words are not checked.

### Main interfaces

```python
class Detector(Protocol):
    name: str

    def score(self, window: MetricWindow) -> list[AnomalyScore]: ...


class TelemetryStore(Protocol):
    def metrics(self, case_id: str, services: list[str], start: int, end: int) -> pd.DataFrame: ...


class ModelClient:
    async def respond[T: BaseModel](self, request: ModelRequest[T], ledger: Ledger) -> T: ...
    async def take_turn[T: BaseModel](
        self, request: ModelRequest[T], ledger: Ledger
    ) -> Turn[T]: ...


class Ledger(Protocol):  # one implementation per investigation, one in memory
    async def reserve(self, call: PlannedCall) -> uuid.UUID: ...
    async def settle(self, call_id: uuid.UUID, receipt: Receipt) -> None: ...
    async def release(self, call_id: uuid.UUID) -> None: ...


class Library(Protocol):  # one implementation in PostgreSQL, one in memory for evaluation
    async def incidents(self) -> list[PastIncident]: ...
    async def nearest(self, vector: Sequence[float], limit: int) -> list[uuid.UUID]: ...


async def search(
    library: Library, question: Question, method: Method, embed: Embed | None = None
) -> list[PastIncident]: ...
```

There is one model client. Tests replace the network below the OpenAI SDK instead of the client, so they cost nothing and still cover retries and response parsing.

### Tools offered to the model

| Tool | Returns |
|---|---|
| `get_service_metrics` | Summary and at most 30 downsampled points |
| `compare_time_windows` | Before and after statistics |
| `detect_anomalies` | Ranked anomalies for given services |
| `calculate_correlations` | Lagged correlation between two series |
| `get_service_dependencies` | Callers and callees |
| `get_service_logs` (when logs exist) | Log templates with counts and up to 5 samples |
| `get_distributed_traces` (when traces exist) | Span statistics and up to 3 example traces |
| `search_similar_incidents` | Permitted historical incidents (`llm_agentic_rag` only) |

Two requested tools are not tools here. `generate_incident_report` always happens, so the model need not ask for it. The approved actions are few enough to be part of the advice prompt, which replaces `retrieve_runbooks`.

**Tool rules.** The server adds the incident ID, so the model can never select another incident. Arguments are validated with Pydantic and an allowlist of services. Output size is capped, and at most 8 calls per turn and 6 turns are allowed. Each new result becomes an evidence item; asking the same question again returns the same item. Values are relative to the incident's own baseline.

### Failure handling

| Failure | Response |
|---|---|
| Analyzer times out (20 s) | Record the error, continue, list the gap in the report |
| Past incidents cannot be searched | Record the gap, continue without them |
| Model rate limit or 5xx | Up to 3 retries with exponential backoff and jitter |
| Repeated model failure | Circuit breaker opens; statistical fallback |
| Budget would be exceeded | The highest possible cost is reserved **before** each attempt; finish with fallback |
| Call times out | Its reservation stays, because the provider may have charged for it |
| Billing or key problem | Not retried; statistical fallback |
| Worker crash | Lease expires; another worker resumes from the LangGraph checkpoint, so finished model calls are not paid again |
| The model breaks the rules twice, or refuses | Statistical fallback, with the reason in the result |
| Duplicate request | `Idempotency-Key` returns the existing investigation |

### Prompt injection

Logs and retrieved documents may contain hostile text. Delimiters help but are not a security boundary. The real protection is that the model has only read-only tools limited to one incident, its output must match a schema, and nothing it writes is executed.

## 5. Database design

Raw telemetry stays in Parquet. PostgreSQL holds metadata, state and results.

### Investigation core

```mermaid
erDiagram
  PROJECTS ||--o{ SERVICES : has
  PROJECTS ||--o{ INCIDENTS : has
  SERVICES ||--o{ SERVICE_DEPENDENCIES : calls
  INCIDENTS ||--o{ INCIDENT_EVENTS : has
  INCIDENTS ||--o{ TELEMETRY_FILES : described_by
  INCIDENTS ||--o{ INVESTIGATIONS : has
  INVESTIGATIONS ||--o{ ANOMALIES : finds
  INVESTIGATIONS ||--o{ AGENT_EXECUTIONS : runs
  AGENT_EXECUTIONS ||--o{ AGENT_TOOL_CALLS : makes
  INVESTIGATIONS ||--o{ API_USAGE : pays
  INVESTIGATIONS ||--o{ EVIDENCE : collects
  INVESTIGATIONS ||--o{ ROOT_CAUSE_PREDICTIONS : produces
  ROOT_CAUSE_PREDICTIONS ||--o{ PREDICTION_EVIDENCE : cites
  EVIDENCE ||--o{ PREDICTION_EVIDENCE : supports
  INVESTIGATIONS ||--o{ RECOMMENDATIONS : proposes
  INVESTIGATIONS ||--o{ HUMAN_FEEDBACK : receives
  INCIDENTS {
    uuid id PK
    uuid project_id FK
    text opaque_case_id UK
    text title
    text severity
    text severity_source
    text status
    timestamptz started_at
  }
  INVESTIGATIONS {
    uuid id PK
    uuid incident_id FK
    text variant
    text status
    text model
    text prompt_version
    numeric cost_limit_usd
    numeric cost_usd
    text idempotency_key UK
    timestamptz lease_until
  }
  EVIDENCE {
    uuid id PK
    uuid investigation_id FK
    text ref
    text kind
    uuid service_id FK
    timestamptz observed_at
    jsonb values
  }
  ROOT_CAUSE_PREDICTIONS {
    uuid id PK
    uuid investigation_id FK
    int rank
    uuid service_id FK
    float score
    text fault_type
    text support
    text reasoning
  }
  TELEMETRY_FILES {
    uuid id PK
    uuid incident_id FK
    text kind
    text path
    text sha256
    int row_count
  }
```

### Knowledge, access and evaluation

```mermaid
erDiagram
  USERS ||--o{ HUMAN_FEEDBACK : gives
  USERS ||--o{ AUDIT_LOGS : causes
  HISTORICAL_INCIDENTS ||--o{ DOCUMENT_CHUNKS : split_into
  EVAL_LABELS ||--o| HISTORICAL_INCIDENTS : permits
  EVAL_LABELS ||--o{ EVAL_RESULTS : scored_against
  EVAL_RUNS ||--o{ EVAL_RESULTS : contains
  USERS {
    uuid id PK
    text email UK
    text password_hash
    text role
  }
  HISTORICAL_INCIDENTS {
    uuid id PK
    text opaque_case_id UK
    uuid project_id FK
    text split "CHECK split = development"
    text root_cause_service
    text fault_type
    jsonb pattern
    text origin
  }
  DOCUMENT_CHUNKS {
    uuid id PK
    uuid historical_incident_id FK
    text section
    text content
    vector embedding
    text embedding_model
  }
  EVAL_LABELS {
    text opaque_case_id PK
    text split
    text root_cause_service
    text fault_type
    int onset_offset_s
  }
  EVAL_RUNS {
    uuid id PK
    text variant
    text git_commit
    text manifest_sha256
    jsonb config
  }
  EVAL_RESULTS {
    uuid id PK
    uuid run_id FK
    text opaque_case_id FK
    int true_service_rank
    numeric cost_usd
    int latency_ms
  }
```

The three metadata tables requested for logs, metrics and traces are combined in `telemetry_files`, separated by `kind`, because their columns are the same. `investigations.cost_usd` is the total of `api_usage` and changes in the same transactions, so it cannot drift from the calls.

**Main columns of the remaining tables.** Every table also has `id` and `created_at`. Exact types are fixed by the Phase 4 migrations.

| Table | Main columns |
|---|---|
| `projects` | `name` (unique) |
| `services` | `project_id`, `name`; unique together |
| `service_dependencies` | `caller_id`, `callee_id`, `origin` (static or traces); unique pair |
| `incident_events` | `incident_id`, `occurred_at`, `kind`, `details` |
| `anomalies` | `investigation_id`, `service_id`, `metric`, `detector`, `score`, `baseline`, `observed`, `first_seen_at` |
| `agent_executions` | `investigation_id`, `step`, `status`, `attempt`, `finished_at`, `error_code`; `created_at` is the start |
| `agent_tool_calls` | `agent_execution_id`, `tool`, `arguments`, `evidence_ref` (empty when refused) |
| `api_usage` | `investigation_id`, `step`, `model`, `prompt_version`, `status` (reserved, completed or rejected), input, cached, cache-write, output and reasoning tokens, `cost_usd`, `duration_ms`, `response_id` |
| `prediction_evidence` | `prediction_id`, `evidence_id`, `role` (supporting or contradicting) |
| `recommendations` | `investigation_id`, `rank`, `service_id`, `action_id`, a copy of the approved text (`title`, `action`, `risk`, `verification`, `rollback`, `prevention`), `reason`, `status`, `decided_by`, `decided_at` |
| `human_feedback` | `investigation_id`, `user_id`, `verdict`, `corrected_service_id`, `comment` |
| `audit_logs` | `user_id`, `action`, `target_type`, `target_id`, `request_id` |

The approved actions are a file in the repository, `investigation/runbooks.toml`. Approval means a reviewed change of that file. LangGraph keeps its tables in the schema `checkpoints`, and the checkpoints of an investigation are deleted when its result is saved.

**Isolation.** `EVAL_*` tables live in the `eval` schema, without the prefix (`eval.labels`). The API and the worker log in as `app_inference`, which has no privileges there and cannot change users or existing audit entries. Label import and scoring log in as `app_evaluation`. Only the admin commands use the owner. `app_evaluation` also writes the past incidents, which `app_inference` can only read. A foreign key on case and split to `eval.labels` guarantees that they are development cases. An integration test connects as that role and expects "permission denied".

**Indexes for known queries**

| Query | Index |
|---|---|
| Incident list, newest first, filtered | `(started_at, id)` and `(status, started_at, id)`, keyset pagination |
| Claim the next job | Partial index on `created_at` where `status` is `queued` or `running` |
| Evidence for an investigation | Unique `(investigation_id, ref)` |
| Predictions in order | Unique `(investigation_id, rank)` |
| Vector search | None at first: an exact scan over a few hundred rows is fast and has perfect recall. Add HNSW when measurements call for it |

**Transactions.** No transaction stays open during a model call. Each step writes its results and commits.

## 6. API contracts

All paths start with `/api/v1`. Errors use RFC 9457 problem details with a `request_id`.

| Method and path | Role | Phase | Result |
|---|---|---|---|
| GET `/health` | Public | 2 | Dependency state |
| POST `/auth/token` | Public | 4 | Access token (added to the requested list) |
| GET `/auth/me` | Viewer | 9 | Email and role (added to the requested list) |
| POST `/datasets/import` | Admin | 4 | 200 with counts; takes well under a second, so it needs no job |
| GET `/datasets` | Viewer | 4 | List |
| POST, GET `/incidents` | Engineer, Viewer | 4 | 201, or a page with `next_cursor`; filters for title, severity, status, dates, investigation and main suspect |
| GET `/incidents/{id}` | Viewer | 4 | Detail |
| POST `/incidents/{id}/investigate` | Engineer | 4 | 202, investigation ID |
| GET `/incidents/{id}/status` | Viewer | 4 | Latest investigation state |
| GET `/investigations/{id}/events` | Viewer | 7 | SSE stream of the progress (added to the requested list) |
| GET `/incidents/{id}/metrics` | Viewer | 4 | Downsampled series |
| GET `/incidents/{id}/logs`, `/traces` | Viewer | After MVP | 200, or 404 `telemetry_not_available` |
| GET `/incidents/{id}/root-causes` | Viewer | 5 | Ranked predictions with evidence |
| GET `/incidents/{id}/recommendations` | Viewer | 7 | Recommendations |
| GET `/incidents/{id}/similar` | Viewer | 8 | Historical incidents |
| POST `/incidents/{id}/recommendations/{id}/decision` | Engineer | 7 | Approve or reject, once (added to the requested list) |
| GET `/incidents/{id}/report` | Viewer | 7 | Report JSON |
| POST `/incidents/{id}/feedback` | Engineer | 7 | 201 |
| ~~POST `/evaluations/run`~~ | | | Not built: evaluations need labels and money, so they are commands ([decision 56](docs/decisions.md)) |
| GET `/evaluations/results` | Viewer | 9 | Stored results with intervals |
| GET `/analytics` | Viewer | 9 | Dashboard totals |

Example with invented values, showing only the format:

```http
POST /api/v1/incidents/7b0c.../investigate
Idempotency-Key: 4f7a...

{"variant": "llm_hybrid_rag", "max_cost_usd": 0.05}
```

```json
{
  "abstained": false,
  "method": "llm_hybrid_rag",
  "answered_by": "model",
  "fallback_reason": null,
  "root_causes": [
    {
      "rank": 1,
      "service": "currencyservice",
      "fault_type": null,
      "support": "moderate",
      "reasoning": "Latency rose here first, before its callers.",
      "supporting_evidence": ["E-003", "E-007"],
      "contradicting_evidence": ["E-011"]
    }
  ]
}
```

The SSE stream sends one kind of event, `progress`: the status, the cost and all steps so far, again after every change. The stream ends when the investigation does. Because each event is complete, a browser that reconnects needs no `Last-Event-ID`.

### Dashboard

The browser never calls the API directly. The dashboard's own server signs in, keeps the access token in a cookie that scripts cannot read, and forwards `/api/v1/*` with an `Authorization` header. It refuses writes from other origins, paths that would leave `/api/v1`, and `/auth/token`. The progress stream passes through unbuffered. Buttons are hidden by role only for convenience; the API enforces the roles.

## 7. Deployment

**Local.** Docker Engine inside WSL runs PostgreSQL and Redis only (Docker Desktop also works). The API, worker and frontend run directly on Windows, which keeps memory use low on an 8 GB machine.

**Cloud (Phase 13, optional).**

```mermaid
flowchart TB
  U["Browser"] --> CF["CloudFront"]
  CF --> ALB["Application Load Balancer"]
  subgraph VPC
    ALB --> WEB["ECS Fargate: web"]
    WEB --> API["ECS Fargate: api"]
    WK["ECS Fargate: worker"]
    API --> RDS[("RDS PostgreSQL + pgvector")]
    WK --> RDS
    API --> EC[("ElastiCache")]
    WK --> EC
  end
  API --> S3[("S3: Parquet")]
  WK --> S3
  WK --> OAI["OpenAI API"]
  SM["Secrets Manager"] --> API
  SM --> WK
  GH["GitHub Actions (OIDC)"] --> ECR["ECR"]
  ECR --> API
  ECR --> WK
```

RDS, ElastiCache and the load balancer are billed even when idle. Create the stack for a demo, then run `terraform destroy`.

## 8. Repository structure

```text
rootcause-ai/
├── README.md
├── ARCHITECTURE.md
├── PROJECT_PROGRESS.md
├── pyproject.toml, uv.lock, .python-version
├── .env.example, .gitignore, docker-compose.yml
├── backend/
│   ├── src/rootcause/
│   │   ├── api/              routers, auth, errors, SSE
│   │   ├── core/             config, database, logging, IDs
│   │   ├── ingestion/        download, checksum, label split
│   │   ├── processing/       canonical schema, windows, quality checks
│   │   ├── anomaly/          detectors, service ranking
│   │   ├── identity/         users, tokens, audit log
│   │   ├── incidents/        incidents, telemetry reader, replay clock
│   │   ├── investigation/    graph, tools, verifier, prompts, approved actions, reports
│   │   ├── llm/              OpenAI client, prices, spending ledger
│   │   ├── retrieval/        chunking, embeddings, BM25, fusion
│   │   ├── notification/     webhook
│   │   ├── evaluation/       scorers, runner (own DB role)
│   │   ├── manage.py         admin commands: migrate, create-user, import-labels
│   │   └── worker.py
│   ├── migrations/
│   └── tests/                unit/, integration/, dataset/, e2e/
├── frontend/                 Next.js app; e2e/ has the browser tests
├── data/                     git-ignored: raw/, processed/, eval/ (labels)
├── experiments/              evaluation configs and result summaries
├── pipelines/                Phase 11: PySpark, Databricks
├── infra/                    Phases 12 and 13: Terraform, Grafana, Prometheus
├── docs/
└── .github/workflows/
```

Folders are created when a phase needs them, not in advance.
