# RCAEval dataset analysis

**How this was verified.** Dataset metadata comes from the [Zenodo record](https://zenodo.org/records/14590730), read through its API on 2026-12-24. RE1-OB and RE3-OB were downloaded, their MD5 checksums matched, and their contents were inspected. RE1-SS was inspected on 2026-12-25, for section 10. RE1-TT and every RE2 archive were **not** inspected; statements about them come from the authors' documentation. Collection methods come from the [paper](https://arxiv.org/abs/2412.17015). On the same day the main figures for the two inspected archives were recomputed with new scripts. The reference score in section 8 changed, section 3 now covers all 30 cases, and section 6.3 is new. Sections 2, 5 and 6 can be checked against `uv run python -m rootcause.processing profile`.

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

**Where the sources disagree.** Zenodo describes logs and traces for all of RE2 and RE3, and faults F1 to F5 for all of RE3. The GitHub README says the Sock Shop archives have no traces, and that RE3-SS and RE3-TT cover only F1 to F4. The table follows the README, and the authors' [Hugging Face card](https://huggingface.co/datasets/phamquiluan/RCAEval) agrees that Sock Shop has no traces and that F5 appears only in RE3-OB. The card also says that one RE2-TT case has no logs.

**A smaller copy exists.** The Hugging Face copy holds the same cases as Parquet (3.4 GB) and can be fetched one case at a time. We keep Zenodo for RE1 and RE3-OB because it publishes checksums, and should consider Hugging Face for RE2. Its folder names and its `cases.parquet` index contain the labels, so the same controls apply.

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
| `metrics.csv` | Raw metrics, one row per second (389 to 522 columns) |
| `simple_metrics.csv` | Reduced metrics in the RE1 style (69 to 102 columns), including `_diskio` |
| `logs.csv` | `time`, `timestamp`, `container_name`, `message`, `pod_name`, `node_name` |
| `traces.csv` | `time`, `traceID`, `spanID`, `serviceName`, `methodName`, `operationName`, `startTimeMillis`, `startTime`, `duration`, `statusCode`, `parentSpanID` |
| `inject_time.txt` | Unix seconds. **Label: never expose** |
| `metrics.png`, `metrics_postprocess.log` | Authors' artifacts. **Do not import** |

Each case has 62,000 to 78,000 log lines and 117,000 to 168,000 spans.

**Three time units.** Metrics use seconds, logs use nanoseconds, spans use microseconds (`startTime`) and milliseconds (`startTimeMillis`). The `time` column in logs and traces is only `HH:MM`, so ignore it. In all 30 cases the sources cover the same ±720 s window.

**Status codes are mixed.** `statusCode` contains gRPC codes (0, 2, 4, 9, 12, 13, 14) and also HTTP-like values (400). It is empty on root spans.

**Traces have blind spots.** `adservice`, `cartservice`, `shippingservice` and `redis` never appear as `serviceName` in any of the 30 cases. They are visible only as the *callee* in the caller's `operationName`, for example `hipstershop.AdService/GetAds`. A dependency graph built only from parent and child spans would omit them, including two services that are root causes in RE3-OB.

Edges found when both methods are combined (identical in all 30 cases):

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
| Missing values | 11 of 125 cases | Forward-fill gaps up to 15 s, never from the future; longer gaps stay empty. Counts go to the quality report |
| Request load missing after 63 s | `productcatalogservice_cpu/3` | Left empty in the window; never invented |
| Duplicate timestamps | 3 cases (7, 13 and 261 rows) | Keep the last row per second |
| Window cut short | 3 cases; one has 464 s after injection, not 2,100 s | Covered by canonical windows |
| Sock Shop columns in an OB case | `productcatalogservice_cpu/3` (`carts`, `catalogue`, `orders`, `front-end`) | Service allowlist |
| Stray `frontend-check_mem` | `cartservice_disk/3` | Service allowlist |
| Two naming schemes | All cases | Canonical metric names |
| Constant columns | Median of 2 per raw case | Skip in scoring; guard against division by zero |
| `_error` columns come and go with the fault type | Never present for adservice in cpu and mem cases, but in 92% of disk cases | Drop from the RE1 schema (section 6.3). The scores in section 8 were identical without them |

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

### 6.3 A fixed schema is not enough for RE1-OB

The first design assumed that shared column names, a short window and shifted dates would be enough. A random forest was tested on cases already converted to shared names. It saw only which columns exist, or values from 300 to 60 s **before** injection, when no fault is active. Folds were either random, or grouped so that a (service, fault) pair is never on both sides, as in our split. Chance is 0.20.

| Input | Fault, random | Fault, grouped | Service, random | Service, grouped |
|---|---:|---:|---:|---:|
| Which columns exist | 0.57 | 0.55 | 0.20 | 0.04 |
| Pre-fault metric levels, no `_error` columns | 0.86 | 0.70 | 0.58 | 0.18 |
| Pre-fault metrics, standardized per case | 0.68 | 0.61 | 0.33 | 0.22 |

- **The service label is safe, but only because we split by pair.** With a random split, pre-fault levels predict the service far above chance.
- **The fault type cannot be fully protected.** The cpu and mem cases were recorded in May 2023 and the others from August to December, on a system that behaved differently. Median pre-fault latency differs between the two groups by a factor of roughly 15 to 40.

So RE1 results are judged on the **service**. Fault-type accuracy may be shown only with this warning.

### 6.4 Controls

| Leak | Control |
|---|---|
| Directory and file names | Opaque IDs: HMAC of the path with a secret salt |
| Labels in the database | Separate `eval` schema; the inference role has no access to it (built and tested in Phase 4) |
| Start time | Shift every case to a synthetic start date |
| Row count, midpoint injection | Cut one canonical window: 480 s long, with onset at a seeded random point 180 to 300 s in |
| Column names | One fixed schema for all cases, without `_error` columns in RE1; import statistics are not shown to the model |
| Metric levels that identify the recording period | Evidence gives changes relative to the same incident's baseline, not absolute levels; fault type is not a headline result in RE1 |
| `root_cause.txt`, which the authors say is in 8 RE3-SS cases | Import only an allowlist of file names |
| Pod and node names | Mask by default |
| Retrieved incidents | Knowledge base holds development cases only, enforced by a database constraint and a test |
| Model may have seen RCAEval in training | Never mention the dataset name in prompts; state the risk in results |

**Regression test:** in CI, try to predict the **service** from metadata and from pre-fault values of the processed data, with folds grouped by pair. Accuracy must be consistent with chance. Report the same test for fault type without requiring it to pass, because section 6.3 shows that it cannot.

**Cost of the window:** cutting cpu and mem cases from 4,201 s to 480 s hides slow memory growth. A first check (section 8) suggests that the cost is small with a robust method. Phase 5 repeats it as a proper ablation.

## 7. Splits

Random splits would put repetitions of the same experiment in both development and test. We split by **(service, fault) pair** using a Latin square. With both lists in alphabetical order, compute `d = (service_index + fault_index) mod 5`:

| Split | d | Pairs | Cases | Use |
|---|---|---:|---:|---|
| Development | 0, 1 | 10 | 50 | Knowledge base, prompt writing, threshold tuning |
| Validation | 2 | 5 | 25 | Choosing between variants |
| Test | 3, 4 | 10 | 50 | Reported once per release |

Every service and every fault appears equally often in each split, so class frequency reveals nothing. No test pair ever appears in the knowledge base.

**RE1-SS is the external test set.** Its 125 cases stayed unopened until Phase 10 (section 10). This matters because the exploration in this document already used all of RE1-OB, so RE1-OB test is no longer perfectly clean. RE1-SS is.

**Retrieval relevance (proxy).** Grade 2 for the same fault type and grade 1 for the same service with a different fault. This is our definition, not a dataset label, and must be described that way.

## 8. First reference score

*Update, 2026-12-25:* Phase 5 replaced this check with repository code, stored results and an outside baseline. See [Statistical anomaly detection](04-anomaly-detection.md) for the current numbers. The table below is kept because it explains early design choices.

An exploratory check to learn how hard the task is. **Method, in full:** keep the 11 application services; forward-fill gaps; for each metric, subtract the pre-injection center from every post-injection value, take the largest absolute result and divide it by the pre-injection spread; skip metrics whose spread is zero; score each service by its highest metric. The z-score uses mean and standard deviation, the other method median and interquartile range (IQR). The **true injection time is given**.

| Data | Method | AC@1 | AC@3 | AC@5 | MRR |
|---|---|---:|---:|---:|---:|
| Raw windows, all columns, 125 cases | Z-score | 0.680 | 0.912 | 0.984 | 0.804 |
| | Median and IQR | 0.720 | 0.888 | 0.960 | 0.818 |
| Raw windows, one latency column, 125 cases | Z-score | 0.528 | 0.840 | 0.976 | 0.700 |
| | Median and IQR | 0.672 | 0.880 | 0.952 | 0.790 |
| Canonical 480 s windows, one latency column, 75 development and validation cases | Z-score | 0.573 | 0.880 | 0.987 | 0.739 |
| | Median and IQR | 0.653 | 0.867 | 0.920 | 0.774 |

*Correction, 2026-12-24:* an earlier version of this table gave z-score AC@1 as 0.744. Its script was not kept and the figure could not be reproduced, so it has been replaced.

**Outside reference:** the RCAEval authors [report](https://github.com/phamquiluan/RCAEval/blob/main/docs/AGENTS.md) AC@1 0.74, AC@3 0.93 and AC@5 0.98 for their BARO method on RE1-OB, also with the injection time given.

What this means for the design:

1. **The bar is high.** Simple statistics are right about two times in three on the data our system will see. The LLM must justify its cost against that.
2. **Prefer median and IQR.** Merging to one latency column cuts the z-score on delay faults from 1.00 to 0.36, and IQR only from 0.88 to 0.64. On the 50 development cases, using `latency-90` scored 35 correct, `latency-50` 32, and their mean 36. One case is not a real difference, so we keep `latency-90`.
3. **The short window costs little with IQR.** On the same 75 cases, AC@1 is 0.693 with raw windows and 0.653 with canonical ones, a difference of three cases. The z-score on memory faults drops much more, from 0.80 to 0.47.
4. **Packet loss is where there is most room to improve.** AC@1 is 0.36 to 0.44 on raw data.
5. **These numbers are optimistic.** They use the true injection time, which a real system lacks. Phase 5 reports "onset given" and "onset detected" separately.
6. **50 test cases give wide intervals.** At 0.72, the 95% interval is about 0.58 to 0.83, and with 125 cases about 0.64 to 0.79. Variants must be compared case by case (Phase 10 uses a permutation test over experiments), and a gap of a few points is not a finding.

The paper reports results only for Train Ticket in RE2, where its best method (Multi-source BARO) averages AC@1 of 0.69. That is a different system and dataset, so it is not comparable with the table above.

## 9. Related tools from the RCAEval authors

In October 2026 RCAEval added tooling that overlaps with this project: a blind export of the cases, a scorer, and a reference LLM agent. We should say so openly, and use it:

- **BARO is our external baseline,** and the RCAEval scorer is a cross-check on our own AC@k code.
- **The blind export does not replace our controls.** It hides case names, but it keeps the original timestamps and gives the agent the injection time. In RE1-OB the start time alone predicts the service (section 6.1).
- **An LLM can beat the statistics where they are weak.** On 10 RE2-OB cases the authors report AC@1 of 1.00 for their agent and 0.00 for BARO. Ten cases is a very small sample.

What this project adds is the product around the ranking: checked citations, abstention, history retrieval, human review, cost limits, and stricter leakage controls.

## 10. RE1-SS: the external test set

Opened on 2026-12-25, after the [evaluation plan](06-evaluation.md) was written. Only the structure was looked at. No method was scored while the reader was written.

| | RE1-OB | RE1-SS |
|---|---|---|
| Application | Online Boutique | Sock Shop |
| File per case | `data.csv` | `simple_data.csv` |
| Services with a fault | 5 | 5: `carts`, `catalogue`, `orders`, `payment`, `user` |
| Faults | CPU, memory, disk, delay, packet loss | The same |
| Cases | 25 experiments, 5 times each | The same |
| Rows | 721 for delay, disk and packet loss; more for CPU and memory | Always 721, with the fault at 360 s |

- **Same metric names** as RE1-OB: `{service}_{metric}`. So the detectors need no change.
- **Two cases have rows without a time.** They are dropped, and the build counts them.
- **Left out:** `rabbitmq-exporter` and `istio-init`, which are tools and not part of the application.
- **Databases can be suspects.** `carts-db` and others are listed as services, although no fault was injected there. This makes the task harder: more candidates than in RE1-OB.
- **Leakage check:** from normal data alone, a classifier guesses the right service in 0.16 of cases. Chance is 0.20, and the limit is 0.30.
- **Who calls whom** comes from the public manifests and source code of Sock Shop, not from the data.
