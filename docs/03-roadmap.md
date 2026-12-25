# Roadmap, cost and acceptance criteria

## 1. Six-week plan

The pace assumes about 25 hours of your time per week, spent mostly on reading, running, testing and understanding the code. **The full specification does not fit in six weeks at that pace.** This plan delivers the MVP and an honest evaluation, then uses the remaining time for a deployable demo.

| Week | Phases | Result at the end of the week |
|---|---|---|
| 1 | 2, 3 | Repository, containers, verified download, leakage-safe Parquet data |
| 2 | 4, 5 | Working API; statistical ranking scored on validation data. **A usable product without an LLM** |
| 3 | 6, 7 | Budgeted OpenAI client; the investigation graph runs end to end |
| 4 | 8, 9 (start) | Hybrid retrieval measured; incident list and investigation pages |
| 5 | 9 (finish), 10 | Evaluation page; five variants compared; external test on RE1-SS |
| 6 | 12 and 13 (basics), 14 | Containers, CI, tracing, README with measured results, demo |

**After week 6:** logs and traces (RE3-OB, RE2-OB), chat assistant, Phase 11 data engineering, AWS deployment.

**If time runs short,** cut in this order: notifications, analytics page, PDF export, remediation detail. Never cut the leakage tests or the evaluation, which are what set this project apart.

The scoring code is built in Phase 5, not Phase 10, so every later change can be measured.

## 2. Acceptance criteria

A phase is complete when every item is demonstrated, not just written.

| Phase | Accepted when |
|---|---|
| 1. Design | Documents reviewed; open questions answered; decisions approved |
| 2. Setup | A fresh clone starts with documented commands; PostgreSQL (with `vector`) and Redis are healthy; lint, type check and one test pass in CI; the repository contains no secrets |
| 3. Data | A corrupted archive is rejected; all 125 cases convert or have a recorded reason; re-running gives identical hashes; no service, fault or path name from the labels appears in case IDs or metadata; the service cannot be predicted from metadata or pre-fault values better than chance, with folds grouped by pair |
| 4. Backend | Migrations run up and down; a duplicate `Idempotency-Key` creates one investigation; roles are enforced; the inference role is denied access to `eval`; a killed worker's job is resumed |
| 5. Statistics | All seven requested methods implemented and compared on validation data; "onset given" and "onset detected" reported separately; AC@k and MRR verified against hand-calculated examples and the RCAEval scorer; BARO included as an external baseline |
| 6. OpenAI | Structured output is validated; retries tested with simulated 429 and 5xx; an investigation cannot exceed its limit in tests; every call's tokens and cost are stored; CI makes no paid calls |
| 7. Workflow | A full investigation completes; it resumes after a crash; a failed analyzer yields a partial report; the verifier rejects a planted false citation and a planted wrong number; a prompt-injection test case changes nothing |
| 8. Retrieval | No validation or test case can be inserted into the knowledge base; vector, BM25 and hybrid compared with Recall@K, MRR and NDCG on the proxy labels |
| 9. Frontend | Three pages work with real data; progress survives a page reload; dark and light mode; keyboard use and contrast checked |
| 10. Evaluation | Five variants on the same cases, with confidence intervals and paired tests; cost and latency included; RE1-SS run once; results published **even if the LLM does not win** |
| 11. Data engineering | The local Spark job matches the pandas output within a stated tolerance; incremental runs create no duplicates; quality failures stop the job |
| 12. Observability | One trace covers request, worker and model call; p95 latency and cost visible in Grafana; a Locust baseline recorded |
| 13. Deployment | Images build in CI and pass a vulnerability scan; `terraform apply` and `destroy` both succeed; a rollback has been rehearsed |
| 14. Documentation | Someone else can run the demo from the README; every number in the README and resume bullets links to a stored evaluation run |

## 3. OpenAI cost estimate

**Prices** per million tokens, standard tier, from the [OpenAI pricing page](https://developers.openai.com/api/docs/pricing) on 2026-12-24:

| Model | Input | Cached input | Output |
|---|---:|---:|---:|
| gpt-6-luna | 0.10 | 0.01 | 0.50 |
| gpt-6.1-terra | 1.00 | 0.05 | 5.00 |
| gpt-6.2-sol | 2.00 | 0.10 | 10.00 |
| gpt-6.3-astra | 8.00 | 0.40 | 40.00 |
| text-embedding-3-small | 0.02 | | |

**First measurement.** On 2026-12-25, 4 real investigations with Luna cost $0.0011 each on average, about a twelfth of the estimate below, with 4 or 5 calls and 9,000 to 14,000 input tokens each. Four cases are too few to replace the estimate.

**Second measurement.** In Phase 10, 100 investigations on 25 validation cases cost $0.093, so about $0.0009 each: roughly 8,000 to 10,000 input tokens and 700 output tokens. The table below is therefore about 14 times too high for Luna. It is kept to show how the estimate was made.

**Assumptions for one investigation.** These were made before any paid run. Simulated runs on all development and validation cases give an upper bound: with 8 tool calls in each of 5 turns, the root cause loop reserves at most $0.034 with Luna. So the default limit of $0.05 does not cut investigations short.

- Root cause loop: 6 turns, starting at 7,000 input tokens and growing by 1,500 per turn, for 64,500 in total. Output is 1,500 tokens per turn including reasoning, for 9,000 in total.
- Remediation and report: 8,000 input and 2,500 output.
- Total: **72,500 input and 11,500 output**, with no cache savings counted.

**Effect of caching.** On these models, tokens written to the prompt cache cost 1.25 times the input price, and tokens read from it cost the cached price ([guide](https://developers.openai.com/api/docs/guides/prompt-caching)). If every turn reuses the turns before it, one Luna investigation falls from $0.013 to about $0.009. If nothing is ever reused but everything is written, it rises to about $0.015. The table counts neither, and the reserve below covers both.

| Model | One investigation | If tokens are double | Full evaluation (550 runs) |
|---|---:|---:|---:|
| gpt-6-luna | $0.013 | $0.026 | $7.15 |
| gpt-6.1-terra | $0.130 | $0.260 | $71.50 |
| gpt-6.2-sol | $0.260 | $0.520 | $143.00 |
| gpt-6.3-astra | $1.040 | $2.080 | $572.00 |

The 550 runs are 8 rounds of 25 validation cases (200), 4 LLM variants on 50 test cases (200), and 3 repeats of the best variant (150).

**Recommended plan**

| Item | Cost |
|---|---:|
| All 550 runs on gpt-6-luna | $7.15 |
| Best variant once on 50 test cases with gpt-6.1-terra | $6.50 |
| Best variant once on 50 test cases with gpt-6.2-sol | $13.00 |
| External test: 125 RE1-SS cases on gpt-6-luna | $1.63 |
| Embeddings (500 documents of 600 tokens) | under $0.01 |
| **Total** | **about $28** |

Set aside **$60**, which covers token use at twice the estimate. Set a hard monthly limit in the OpenAI dashboard as well as in the code. The default limit of $0.05 per investigation suits Luna; Terra and Sol runs need a higher limit set explicitly.

Ways to reduce it: develop against simulated replies, cache responses by request hash, and use the Batch tier, listed at half price in the models compared, for the single-call variants. Multi-turn tool loops do not suit batch processing.

**Model choice.** Default to `gpt-6-luna` and move up only if the evaluation shows a gain. Model names belong in environment variables, since models get retired.

## 4. Challenges and responses

| Challenge | Response |
|---|---|
| The LLM may not beat simple statistics | Treat it as an experiment, publish either result, and judge explanation quality separately |
| Hidden label leakage | Controls and CI tests in the dataset analysis |
| Too few cases for small differences | Paired tests, intervals, and RE1-SS as extra data |
| No real historical incidents exist | Generate records from development cases, mark them `origin = derived`, and never describe them as real postmortems |
| Retrieval may bias the model towards familiar answers | Compare with and without retrieval; test pairs are never in the knowledge base |
| Loss faults are hard to locate | Use the call graph and compare each caller with its callee |
| No labels for remediation or explanation quality | Score a sample by hand with a written rubric; report the sample size |
| Results vary between runs | Three repeats of the best variant; report the spread |
| 8 GB of RAM | Containers only for PostgreSQL and Redis; cap WSL memory; process one case at a time |
| Scope growth | Each phase has a stopping point and a cut order |
