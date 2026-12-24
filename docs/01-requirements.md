# Requirements and scope

## 1. Problem statement

When a microservice system fails, the first visible symptom is rarely where the fault is. A slow `currencyservice` shows up as a slow `frontend`. The on-call engineer has to collect logs, metrics and traces from several tools, line them up in time, and work backwards from symptom to origin.

Most of that time goes into three activities:

1. **Collection:** finding which of hundreds of series and thousands of log lines changed.
2. **Correlation:** ordering those changes in time and along the call graph.
3. **Explanation:** writing down why one service is the origin and the others are victims.

RootCause AI automates the first two with deterministic statistics, and uses a language model for the third. Its output is a ranked list of suspected root-cause services, each linked to evidence an engineer can check.

**Core hypothesis, to be tested and not assumed:** given the same preprocessed telemetry, an LLM that reasons over evidence ranks root causes better than a purely statistical ranking, or ranks them equally well while adding useful, verifiable explanations.

If the hypothesis turns out false, the project reports that. The statistical ranking is a complete product path of its own, so the platform still works.

**What we cannot claim.** The dataset has no human resolution times, so this project cannot measure a reduction in MTTR. It can measure investigation latency, ranking accuracy and cost.

### Users

| Role | Needs | Permissions |
|---|---|---|
| Viewer | Read incidents and reports | Read only |
| Engineer | Start investigations, ask questions, give feedback | Viewer, plus investigate and feedback |
| Admin | Import datasets, run evaluations, manage users | Everything |

## 2. Functional requirements

Priority: **M** = MVP, **S** = after the MVP, **O** = optional.

| ID | Requirement | Priority |
|---|---|---|
| FR-01 | Download RCAEval archives and refuse any file whose MD5 does not match the published value | M |
| FR-02 | Convert raw cases to one canonical schema, stored as Parquet, under opaque case IDs | M |
| FR-03 | Keep labels in a separate store that the inference process cannot read | M |
| FR-04 | Replay a case as an incident, showing only data up to a simulated "now" | M |
| FR-05 | Detect anomalies with at least four statistical methods and rank the services | M |
| FR-06 | Run a stateful investigation that survives a process restart | M |
| FR-07 | Produce ranked root causes where each claim cites stored evidence IDs | M |
| FR-08 | Abstain when evidence is insufficient or contradictory | M |
| FR-09 | Retrieve similar permitted historical incidents (vector, keyword and hybrid) | M |
| FR-10 | Recommend remediation with risk, verification and rollback; never execute it | M |
| FR-11 | Generate a structured incident report, exportable as JSON | M |
| FR-12 | Stream investigation progress to the browser | M |
| FR-13 | Record human feedback on predictions | M |
| FR-14 | Evaluate predictions against labels, reproducibly, across several system variants | M |
| FR-15 | Track tokens and cost per call, and stop an investigation at its cost limit | M |
| FR-16 | Analyze logs and distributed traces (needs RE2 or RE3) | S |
| FR-17 | Answer free-form questions about an incident with cited evidence | S |
| FR-18 | Export reports as PDF | S |
| FR-19 | Send notifications (webhook) when an investigation finishes | S |
| FR-20 | Ingest telemetry in real time through Kafka | O |
| FR-21 | Run the data pipeline on Spark or Databricks | O |

## 3. Non-functional requirements

Targets are design goals. None has been measured yet.

| Area | Requirement |
|---|---|
| Latency | Statistical ranking under 5 s per RE1 case; full investigation p95 under 90 s |
| Cost | Default limit of USD 0.05 per investigation, configurable, enforced before every model call |
| Reliability | A failed analyzer degrades the result and is reported; it does not fail the investigation |
| Reproducibility | Every evaluation run stores the code commit, data manifest hash, prompt version, model ID and seed |
| Security | No secrets in code or logs; telemetry is treated as untrusted text; the inference database role cannot read labels |
| Safety | No component holds credentials that can change a production system |
| Portability | The MVP runs on a Windows laptop with 8 GB RAM |
| Testability | Core analysis code runs without network, database or model access |
| Maintainability | Module boundaries checked in CI, so that extracting a service later stays possible |

## 4. Minimum viable product

One sentence: *replay an RE1-OB incident, investigate it, show ranked root causes with evidence, and score the whole system honestly against a statistical baseline.*

**In:**

- RE1-OB metrics, with RE1-SS reserved as an external test set
- Statistical detectors and service ranking
- LangGraph workflow: metrics analysis, history retrieval, root cause analysis, verification, remediation, report
- Hybrid retrieval over a small knowledge base built only from development cases
- FastAPI, PostgreSQL with pgvector, Redis, and one background worker
- Three pages: incident list, investigation view, evaluation results
- An evaluation harness comparing five variants

**Out of the MVP:** logs and traces, chat assistant, Kafka, Spark, Airflow, Databricks, AWS, PDF export.

The MVP is metrics-only because RE1 contains only metrics. The log and trace nodes exist in the graph from the start and return "not available", so adding RE3 data later does not change the workflow.

## 5. Advanced scope

In the order I recommend adding it:

1. **Logs and traces** with RE3-OB (191 MB zipped), then RE2-OB. This adds the most product value.
2. **Assistant page**, reusing the same tools and evidence rules.
3. **Observability:** OpenTelemetry, Prometheus, Grafana, Langfuse.
4. **Cloud deployment** on AWS with Terraform.
5. **Data platform:** the medallion pipeline in local PySpark and Delta, then optionally Databricks.
6. **Streaming ingestion** with Kafka. Airflow comes last, because one scheduled job does not justify it.

Items 5 and 6 are larger than this dataset requires. They are worth building to show the skill, and the documentation should say so openly.
