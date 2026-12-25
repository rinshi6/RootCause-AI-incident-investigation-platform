# Architecture decisions

Each entry records the choice, the reason, and what would change it. Entries 1 to 15 were **accepted** on 2026-12-24, and entries 16 to 18 on 2026-12-25 after the dataset was re-checked. Entries 19 to 22 were made while building Phase 4, entries 23 to 26 while building Phase 5, entries 27 to 31 while building Phase 6, entries 32 to 38 while building Phase 7, entries 39 to 44 while building Phase 8, and entries 45 to 51 while building Phase 9. These six groups are open for review.

| # | Decision | Alternatives | Why | Reconsider when |
|---|---|---|---|---|
| 1 | Modular monolith | Microservices | One developer and no scaling need; boundaries are enforced by import rules | A module needs separate scaling or ownership |
| 2 | Deterministic analysis, with an LLM only for reasoning, remediation and summary | An LLM agent per task | Statistics are cheaper, repeatable and testable, and already reach AC@1 of about 0.7 in the first check | Ablations show that another LLM step improves ranking |
| 3 | Split by (service, fault) pair, with RE1-SS as external test | Random split | Random splits place repetitions of one experiment on both sides | More independent data is available |
| 4 | Labels in a separate schema with separate credentials | Naming conventions | A permission error is stronger than a promise | Never |
| 5 | Canonical 480 s windows with random onset | Raw windows | Raw length and midpoint reveal the fault family and the onset | The ablation shows a major loss on memory faults |
| 6 | PostgreSQL + pgvector | Pinecone, Qdrant, Weaviate | One database, transactions and joins; the knowledge base has hundreds of rows | Millions of vectors, or strict latency targets |
| 7 | Job queue in PostgreSQL (`SKIP LOCKED`) | Celery, arq, Kafka | The job and its state commit in one transaction; no extra broker | Throughput exceeds a few hundred jobs per second |
| 8 | Redis for cache, rate limits and live events only | Redis as a queue | Losing Redis must not lose work | Not expected |
| 9 | LangGraph with a PostgreSQL checkpointer | Plain asyncio, Temporal | Parallel branches, resume and human pause are built in | The graph stays linear, in which case plain Python is simpler |
| 10 | Official OpenAI SDK inside the nodes | LangChain model wrappers | Direct access to Responses features, usage data and errors | A second provider is needed |
| 11 | Server-sent events | WebSockets | Updates flow one way, and the browser reconnects by itself | The client must stream data to the server |
| 12 | In-process BM25 | Elasticsearch, PostgreSQL full-text search | A small corpus; PostgreSQL's built-in ranking is not BM25 | More than about 10,000 documents |
| 13 | Python 3.12 | 3.13, 3.14 | Requested, and allowed by every planned package | A required package drops it |
| 14 | Pandas and Parquet first, Spark in Phase 11 | Spark from the start | RE1-OB is 31 MB; Spark would add startup time and memory use for no gain | Processing exceeds one machine's memory |
| 15 | Docker Engine inside WSL for local development | Docker Desktop | Lower memory use and no Windows administrator prompt; the Compose file is the same | The computer gets more RAM, or a graphical tool is wanted |
| 16 | Judge RE1 on the root-cause service only; show fault type with a warning | Report both as headline results | The recording period reveals the fault type even before the fault starts (dataset analysis, 6.3) | Fault types are tested on data recorded in one period |
| 17 | No `_error` columns in the RE1 schema, and evidence expressed relative to each incident's own baseline | Keep all columns and absolute values | Both reveal the recording period; removing `_error` did not change the first scores | RE2 and RE3 use their own schema, checked in the same way |
| 18 | Use BARO as the external baseline and the RCAEval scorer as a cross-check | Only our own statistics | A published method and an independent scorer make our results easier to trust | Not expected |
| 19 | The investigation row is also its queue entry; claims are numbered | A separate jobs table | Status and result cannot disagree, and a worker that lost its lease cannot overwrite the result of the next one | A second kind of background job appears |
| 20 | Workers have no shutdown procedure | Handling stop signals | Crash recovery must work anyway, so it is the only path and is tested by killing a process | Repeating work becomes expensive (model calls); the checkpoints of Phase 7 address that |
| 21 | Rate limits are skipped while Redis is down | Refuse all requests | Losing the cache must not stop the product; every skipped check is logged | The API is reachable from the internet |
| 22 | Tables are created by the phase that first uses them | All tables at once | An unused table is a guess that later needs a migration anyway | Not expected |
| 23 | Rank with `SustainedShift` (median distance, spread of at least 10% of the usual level) | IQR, BARO, a combination of methods | Clearly best on development, not worse on validation, and explained in one sentence | Phase 10 shows another method ahead on the test cases |
| 24 | Find the onset from the most unusual metric at each second | The average of all metrics; the ruptures package | An average hides a fault in a single metric; one best step needs ten lines and no dependency | An incident has several separate onsets |
| 25 | Confidence intervals draw whole experiments, not cases | Wilson interval, plain bootstrap | Five repetitions of one experiment succeed or fail together | Cases are truly independent |
| 26 | Abstain below a score of 12 | Always name a suspect | Some service is always the most unusual, even on a normal day | Data from a second system shows a different normal level |
| 27 | Reserve the highest possible cost before every attempt, in the database, and settle afterwards | Add up costs after each call | Checking afterwards is too late; reservations also hold for parallel steps, timeouts and crashes | Reservations block useful calls too often |
| 28 | Bound the input by its size in bytes | A tokenizer; OpenAI's token counting endpoint | Always on the safe side, instant, and right for every model; about four times too high for English | Same as 27; the counting endpoint is then the next step |
| 29 | One retry loop of our own, with the SDK's retries off | SDK retries | Each attempt may cost money, so the ledger must see each one | The SDK offers a hook for every attempt |
| 30 | Tests replace the network, not the model client | A fake client class | Retries, headers and response parsing are where mistakes happen, and a fake class would skip them | Not expected |
| 31 | The prompt version is a hash of the instructions and the answer schema | Version numbers kept by hand | Nobody can forget to raise it | Not expected |
| 32 | A LangGraph graph with one model turn per step, checkpointed in PostgreSQL before the next step | A loop inside one function; our own checkpoint table | A crash loses at most the call in progress; parallel steps and resuming are solved and tested by others | The checkpoints cost more time than they save |
| 33 | Checkpoints may contain plain data only | LangGraph's default | The default imports and runs any function that a checkpoint names, so write access to one table would mean control of the worker | Never |
| 34 | The model chooses approved actions by ID | The model writes or adapts the action | Risk, verification and rollback stay as reviewed; an invented action is impossible | Engineers miss actions that fit the situation |
| 35 | Approved actions are a file, approved by code review | A table with an approval process | History, review and rollback come with Git | People without repository access need to edit them |
| 36 | The graph ends before the human decision | Pausing the graph with an interrupt | Nothing runs after a decision, so a paused graph would only be another state to manage | A step follows an approval |
| 37 | Progress is sent as complete snapshots | One event per change with replay | A reload or lost connection needs no special case | Progress grows beyond a few kilobytes |
| 38 | The call graph of Online Boutique is written into the code, from its Kubernetes manifests | Learning it from traces | RE1 has no traces, and the manifests name every address | A dataset with traces is used |
| 39 | Past incidents are generated from development cases and marked as derived, without a repair | Inventing realistic reports; leaving retrieval out | The dataset has no reports, and invented ones would be fabricated data | Real reports are available |
| 40 | The database itself refuses validation and test cases as past incidents, with a check and a foreign key to the labels | Filtering in code | One forgotten filter would make every later result worthless, and nobody would notice | Never |
| 41 | A past incident is evidence without a service, so it cannot support a hypothesis alone | Counting it like a measurement | "It was this service last time" must not be enough to blame it again | Never |
| 42 | Our own BM25 in about 25 lines | `rank-bm25`, `bm25s` | The first has had no release for years, the second is made for large collections; ours is tested against a calculation by hand | The collection outgrows memory (see 12) |
| 43 | Reranking by a pattern of symptoms without service names | A cross-encoder; asking a model to rerank | Free and repeatable; on development cases it raised NDCG@5 from 0.46 to 0.75 | Real reports have no such pattern |
| 44 | The embedding model is a constant and not a setting | An environment variable | Vectors of different models cannot be compared, and the column has a fixed size | A second model is needed; then both must be stored |
| 45 | The dashboard's server keeps the access token in an httpOnly cookie and forwards requests to the API | Token in `localStorage`; the browser calls the API directly with CORS | Scripts in the page cannot steal the token, and the API needs no change; writes need our own `Origin` | Other clients need browser access to the API |
| 46 | Pages load their data in the browser (TanStack Query); the server only checks that a session exists | Server components that fetch data | The pages follow running work; one way to load data is easier to understand than two | Pages become public, or the first load is too slow |
| 47 | TypeScript types are generated from the API, and CI checks that they are current | Types written by hand; a shared schema package | A renamed field breaks the build instead of the page | Not expected |
| 48 | Filters are kept in the address; pages continue with a cursor ("Show more") | Component state; page numbers | Links and reloads keep the view; a cursor stays correct while incidents are added | Users need to jump to a certain page |
| 49 | The overview shows people's verdicts, not accuracy | Compare predictions with the labels in the API | The API must not be able to read labels (decision 4); stored evaluation results have their own page | Never |
| 50 | Few browser tests against the real API, worker and database, with an accessibility check on every page | Many component tests with imitated answers | They cover the cookie, the forwarding, the stream and the permissions together, in about a minute | The run takes more than a few minutes |
| 51 | Copied shadcn/ui components, native selects and date fields, system fonts | A component library; font downloads | Few dependencies, usable with keyboard and phone from the start, nothing loaded from other servers | The design needs controls that browsers do not have |
| 52 | The evaluation plan is written and committed before the test cases are scored, and code enforces it | Trusting ourselves to follow it | With 9 methods, 5 variants and 2 data sets, something always looks good afterwards | Never |
| 53 | Compare methods with an exact permutation test over whole experiments | McNemar's test on single cases; a bootstrap of the difference | Repetitions fail together, so counting them one by one makes chance look like proof | Cases are truly independent |
| 54 | Choose one model variant on validation, and run only that one on the test cases | All four variants on the test cases | A quarter of the cost, and only one comparison per question | A larger budget and more experiments |
| 55 | Keep every finished investigation on disk, keyed by code, prompt, model and limit | Cache replies per request; start again after a failure | An interruption repeats no paid work, and changed code can never use old answers | Not expected |
| 56 | Evaluations are started by command only; no `POST /evaluations/run` | An endpoint for admins, as first planned | The API must not read labels (decision 4), and one click could spend the money of a whole run | Evaluations run regularly, in a separate service with its own access |
| 57 | On another application, leave out the static threshold and the symptom correlation | Tune them on Sock Shop | They need limits or a frontend name from Online Boutique; tuning would use test data | Development cases of that application exist |
| 58 | A person judges a sample of the explanations | A second model as the judge | Without human judgements nobody knows how often the judge is wrong | A judge has been compared with human judgements |
| 59 | `statistical` stays the default; the model is a choice per request | The model as default, as hoped at the start | On 175 test cases the model was not better (0.90 against 0.92 and 0.94), costs money and takes 6 seconds | A new version is significantly better on new test cases |

## Technology introduced later, and the trigger

| Technology | Trigger |
|---|---|
| OpenTelemetry, Prometheus, Grafana, Langfuse, MLflow | Phase 12 (MLflow may start in Phase 10 if result files become hard to compare) |
| PySpark, Delta Lake | Phase 11, using RE2, where data volume begins to matter |
| Databricks | Optional version of the same Spark jobs |
| Airflow | Several dependent scheduled jobs exist |
| Kafka | Live ingestion replaces replay |
| Terraform, AWS | Phase 13 |

## Version check

On 2026-12-24 the package indexes were read for the main dependencies. The latest releases of openai (3.76.1), langgraph (1.3.6), fastapi (0.168.4), pydantic (2.14.4), SQLAlchemy (2.1.10), alembic (1.20.1), pgvector (0.5.1), pandas (3.1.2), numpy (2.5.5), scikit-learn (1.10.0), ruptures (1.1.10) and pyspark (4.3.0) all declare support for Python 3.12. This checks declared metadata only. Phase 2 resolves them together and locks the result in `uv.lock`.
