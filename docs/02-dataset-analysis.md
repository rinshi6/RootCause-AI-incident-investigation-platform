# RCAEval dataset analysis

**How this was verified.** Dataset metadata comes from the [Zenodo record](https://zenodo.org/records/14590730), read through its API on 2026-12-24. RE1-OB and RE3-OB were downloaded, their MD5 checksums matched, and their contents were inspected. RE1-SS, RE1-TT and every RE2 archive were **not** inspected; statements about them come from the authors' documentation. Collection methods come from the [paper](https://arxiv.org/abs/2412.17015).

## 1. What it contains

RCAEval has 735 failure cases, created by injecting faults into three demo microservice systems running on Kubernetes: Online Boutique (OB), Sock Shop (SS) and Train Ticket (TT).

| Archive | Size (MB) | MD5 | Cases | Data |
|---|---:|---|---:|---|
| RE1-OB.zip | 31.0 | `47cce26ed24140e8974e68f9db2a5e9c` | 125 | Metrics |
| RE1-SS.zip | 79.1 | `d2b15cbd3bb3cf6ec5f3cc65f7fac225` | 125 | Metrics |
| RE1-TT.zip | 279.7 | `48a26925ce47fd4bcfbedbae4f31475b` | 125 | Metrics |
| RE2-OB.zip | 1191.0 | `b9e23f8842c404b396ffd2becff15de4` | 90 | Metrics, logs, traces |
| RE2-SS.zip | 245.6 | `bd747a8fc7c5be00c613e13fbf9dd74b` | 90 | Metrics, logs |
| RE2-TT.zip | 2801.3 | `a7fbcd1ada406067dcc50771ae398408` | 90 | Metrics, logs, traces |
| RE3-OB.zip | 190.8 | `96947589084348f9d12cba370313458e` | 30 | Metrics, logs, traces |
| RE3-SS.zip | 101.5 | `467964eddb2a4fef4d6486c4679e749b` | 30 | Metrics, logs |
| RE3-TT.zip | 241.7 | `ae1eb5906fb4d13a16a6a5e58faaf30b` | 30 | Metrics, logs, traces |

The archives total 5.2 GB and expand to roughly 38 GB, according to the authors. Read cases straight from the zip and write Parquet; do not extract everything.

**Licence.** Zenodo states CC BY 4.0 and the GitHub repository states MIT. We follow the stricter one: attribute the authors, and do not commit the data.

**Where the sources disagree.** Zenodo describes logs and traces for all of RE2 and RE3, and faults F1 to F5 for all of RE3. The GitHub README says the Sock Shop archives have no traces, and that RE3-SS and RE3-TT cover only F1 to F4. The table follows the README; confirm it when those archives are first used.

## 2. RE1-OB: files and columns

```text
RE1-OB/{service}_{fault}/{repetition}/data.csv
RE1-OB/{service}_{fault}/{repetition}/inject_time.txt
```

There are 125 cases: 5 services × 5 faults × 5 repetitions.

- **Services:** adservice, cartservice, checkoutservice, currencyservice, productcatalogservice
- **Faults:** cpu, mem, disk, delay, loss

`inject_time.txt` holds one Unix timestamp in seconds. `data.csv` has one row per second and 51 to 60 columns:

| Column pattern | Meaning | Notes |
|---|---|---|
| `time` | Unix time, seconds | Present in every case |
| `time.1` | Duplicate time column | Only in cpu and mem cases; drop |
| `{service}_cpu` | Container CPU usage | Unit not documented in the archive |
| `{service}_mem` | Container memory | Magnitudes are consistent with bytes |
| `{service}_load` | Request load | cpu and mem cases only |
| `{service}_workload` | Request load | delay, disk and loss cases only |
| `{service}_latency` | Latency | cpu and mem cases only; the percentile is not stated |
| `{service}_latency-50`, `_latency-90` | Latency percentiles | delay, disk and loss cases only |
| `{service}_error` | Errors | Present only for some services in some cases |

Names that are not application services also appear: `main`, `redis`, `frontend-external`, `PassthroughCluster`. `main` is probably the load generator's container, but the archive does not say so.

**RE1 has no disk metric.** A disk fault is visible only through its side effects. The system can be judged on naming the *service* in RE1, but should abstain from naming "disk" as the fault type unless the evidence supports it.

## 3. RE3-OB: files and columns

There are 30 cases, all with 720 s before and 720 s after injection.

| File | Content |
|---|---|
| `metrics.csv` | Raw metrics, one row per second (394 columns in the cases opened) |
| `simple_metrics.csv` | Reduced metrics in the RE1 style (70 columns in the cases opened), including `_diskio` |
| `logs.csv` | `time`, `timestamp`, `container_name`, `message`, `pod_name`, `node_name` |
| `traces.csv` | `time`, `traceID`, `spanID`, `serviceName`, `methodName`, `operationName`, `startTimeMillis`, `startTime`, `duration`, `statusCode`, `parentSpanID` |
| `inject_time.txt` | Unix seconds. **Label: never expose** |
| `metrics.png`, `metrics_postprocess.log` | Authors' artifacts. **Do not import** |

Two cases were opened in detail. Each had 65,000 to 71,000 log lines and 149,000 to 165,000 spans.

**Three time units.** Metrics use seconds, logs use nanoseconds, spans use microseconds (`startTime`) and milliseconds (`startTimeMillis`). The `time` column in logs and traces is only `HH:MM`, so ignore it. In the case where alignment was checked, all sources covered the same ±720 s window.

**Status codes are mixed.** `statusCode` contains gRPC codes (0, 4, 9, 12, 13, 14) and also HTTP-like values (400). It is empty on root spans.

**Traces have blind spots.** `adservice`, `cartservice`, `shippingservice` and `redis` never appear as `serviceName` in the cases opened. They are visible only as the *callee* in the caller's `operationName`, for example `hipstershop.AdService/GetAds`. A dependency graph built only from parent and child spans would omit them, including two services that are root causes in RE3-OB.

Edges found when both methods are combined (one case):

```mermaid
flowchart LR
  frontend --> adservice
  frontend --> cartservice
  frontend --> checkoutservice
  frontend --> currencyservice
  frontend --> productcatalogservice
  frontend --> recommendationservice
  frontend --> shippingservice
  checkoutservice --> cartservice
  checkoutservice --> currencyservice
  checkoutservice --> emailservice
  checkoutservice --> paymentservice
  checkoutservice --> productcatalogservice
  checkoutservice --> shippingservice
  recommendationservice --> productcatalogservice
```

RE1 has no traces, so it uses this graph as static configuration.

**Labels are unbalanced.** The root cause is emailservice in 15 of 30 cases, adservice in 9, cartservice in 3 and currencyservice in 3. Always answering "emailservice" scores 50%.

## 4. Available labels

| Label | Available? | Source |
|---|---|---|
| Root-cause service | Yes | Directory name |
| Fault type | Yes | Directory name |
| Injection time | Yes | `inject_time.txt` |
| Root-cause indicator | Described in the paper as a rule per fault type | Not a file in the archives inspected |
| Per-second anomaly labels | No; can be *derived* from injection time | Every second after injection counts as faulty |
| Severity, title, summary | **No** | We derive severity by rule and mark it as derived |
| Remediation, runbooks, postmortems | **No** | We write runbooks; quality needs human review |
| Relevant historical incidents | **No** | We define a proxy (section 7) |
| Resolution time | **No** | MTTR cannot be measured |

## 5. Data quality problems found in RE1-OB

| Problem | Extent | Handling |
|---|---|---|
| Missing values | 11 of 125 cases | Forward-fill short gaps, keep a missingness flag, never fill from the future |
| Duplicate timestamps | 3 cases (7, 13 and 261 rows) | Keep the last row per second |
| Window cut short | 3 cases; one has 464 s after injection, not 2,100 s | Covered by canonical windows |
| Sock Shop columns in an OB case | `productcatalogservice_cpu/3` (`carts`, `catalogue`, `orders`, `front-end`) | Service allowlist |
| Stray `frontend-check_mem` | `cartservice_disk/3` | Service allowlist |
| Two naming schemes | All cases | Canonical metric names |
| Constant columns | Median of 3 per case | Skip in scoring; guard against division by zero |

## 6. Ground-truth leakage

This is the largest risk to the project's credibility. Renaming the directories is not enough.

### 6.1 RE1-OB leaks labels through its shape

A decision tree was given **only metadata**, with no metric values (5-fold cross-validation, averaged over 5 seeds). Chance is 0.20.

| Input | Fault accuracy | Service accuracy |
|---|---:|---:|
| Row count | 0.40 | 0.11 |
| Column names | 0.66 | 0.19 |
| Start timestamp | **0.90** | **0.79** |

- Files with 721 rows are always delay, disk or loss. The longer files are always cpu or mem.
- `_load` appears only in cpu and mem cases, and `_workload` only in the others.
- Experiments ran in batches. All 25 disk cases were recorded on 2023-12-12.
- Injection falls at the exact midpoint in 122 of 125 cases, so "guess the middle" is a perfect-looking onset detector.

### 6.2 RE3-OB leaks through pod names

In **30 of 30** cases, the root-cause service is the only one whose logs show a new pod after injection. That fits how code-level faults are created, by deploying modified code. "Blame the pod that changed" would score 100%.

In real operations a recent deployment is excellent evidence, so the signal is legitimate. In this benchmark it is an artifact. Therefore RE3 results are always reported twice: with pod identity masked (the headline result) and with it visible.

### 6.3 Controls

| Leak | Control |
|---|---|
| Directory and file names | Opaque IDs: HMAC of the path with a secret salt |
| Labels in the database | Separate `eval` schema; the inference role has no access to it |
| Start time | Shift every case to a synthetic start date |
| Row count, midpoint injection | Cut one canonical window: 480 s long, with onset at a seeded random point 180 to 300 s in |
| Column names | One fixed schema for all cases; import statistics are not shown to the model |
| Pod and node names | Mask by default |
| Retrieved incidents | Knowledge base holds development cases only, enforced by a database constraint and a test |
| Model may have seen RCAEval in training | Never mention the dataset name in prompts; state the risk in results |

**Regression test:** rerun the metadata classifier on the processed data in CI. Its accuracy must be consistent with chance.

**Cost of the window:** cutting cpu and mem cases from 4,201 s to 480 s hides slow memory growth. An ablation with full windows will measure how much that matters.

## 7. Splits

Random splits would put repetitions of the same experiment in both development and test. We split by **(service, fault) pair** using a Latin square. With both lists in alphabetical order, compute `d = (service_index + fault_index) mod 5`:

| Split | d | Pairs | Cases | Use |
|---|---|---:|---:|---|
| Development | 0, 1 | 10 | 50 | Knowledge base, prompt writing, threshold tuning |
| Validation | 2 | 5 | 25 | Choosing between variants |
| Test | 3, 4 | 10 | 50 | Reported once per release |

Every service and every fault appears equally often in each split, so class frequency reveals nothing. No test pair ever appears in the knowledge base.

**RE1-SS is the external test set.** Its 125 cases stay unopened until Phase 10. This matters because the exploration in this document already used all of RE1-OB, so RE1-OB test is no longer perfectly clean. RE1-SS is.

**Retrieval relevance (proxy).** Grade 2 for the same fault type and grade 1 for the same service with a different fault. This is our definition, not a dataset label, and must be described that way.

## 8. First reference score

An exploratory check to learn how hard the task is. For each metric, take the largest deviation after injection, scaled by its spread before injection. Then rank services by their highest-scoring metric.

All 125 RE1-OB cases, raw windows, **true injection time given**:

| Method | AC@1 | AC@3 | AC@5 | MRR |
|---|---:|---:|---:|---:|
| Z-score | 0.744 | 0.904 | 0.976 | 0.836 |
| Median and IQR | 0.728 | 0.888 | 0.944 | 0.823 |

By fault, z-score AC@1 is 1.00 for delay, 0.96 for mem, 0.72 for cpu, 0.68 for disk and **0.36 for loss**.

What this means for the design:

1. **The bar is high.** A few lines of statistics are right about three times in four. The LLM must justify its cost against that.
2. **Packet loss is where there is room to improve,** followed by disk and cpu.
3. **These numbers are optimistic.** They use the true injection time, which a real system lacks. Phase 5 reports "onset given" and "onset detected" separately.
4. **50 test cases give wide intervals.** At 0.744, the 95% interval is about 0.61 to 0.84, and with 125 cases about 0.66 to 0.81. Variants must be compared case by case (paired bootstrap or McNemar's test), and a gap of a few points is not a finding.

The paper reports results only for Train Ticket in RE2, where its best method (Multi-source BARO) averages AC@1 of 0.69. That is a different system and dataset, so it is not comparable with the table above.
