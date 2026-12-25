# Project progress

| Phase | Status |
|---|---|
| 1. Requirements and design | Done |
| 2. Environment and repository | Done |
| 3. Dataset processing | Done |
| 4. Database and backend | Done |
| 5. Statistical anomaly detection | Done |
| 6. OpenAI integration | Done |
| 7. LangGraph workflow | Done; the model comparison on more cases is open |
| 8. Retrieval | Done |
| 9. Frontend | Done |
| 10. Evaluation | Done; the human review of explanations is open |
| 11. Data engineering | Not started |
| 12. Observability | Not started |
| 13. Deployment | Not started |
| 14. Documentation | Not started |

## Phase 1

- [x] Problem statement, requirements, MVP and advanced scope: [docs/01-requirements.md](docs/01-requirements.md)
- [x] RE1-OB and RE3-OB downloaded, checksums verified, contents inspected: [docs/02-dataset-analysis.md](docs/02-dataset-analysis.md)
- [x] Architecture, agent workflow, database, API contracts, folder structure: [ARCHITECTURE.md](ARCHITECTURE.md)
- [x] Technology decisions: [docs/decisions.md](docs/decisions.md)
- [x] Roadmap, cost estimate, risks, acceptance criteria: [docs/03-roadmap.md](docs/03-roadmap.md)
- [x] Prerequisites, interview notes, assignments: [docs/learning/phase-01.md](docs/learning/phase-01.md)
- [x] Design approved (2026-12-24)
- [x] Dataset figures recomputed independently; reference score and leakage controls corrected (2026-12-24)
- [x] Decisions 16 to 18 approved (2026-12-25): [docs/decisions.md](docs/decisions.md)

## Phase 2

- [x] Separate Git repository
- [x] Python 3.12 project with locked dependencies
- [x] Settings, JSON logging, request IDs, health endpoint
- [x] Lint, type check (Windows and Linux) and 9 unit tests pass locally
- [x] Ubuntu 24.04 installed for WSL, memory capped at 1.5 GB
- [x] Phase guide: [docs/learning/phase-02.md](docs/learning/phase-02.md)
- [x] Docker Engine installed inside Ubuntu
- [x] PostgreSQL and Redis healthy; 2 integration tests pass
- [x] Health endpoint checked through a Redis outage and recovery
- [x] CI passes on GitHub (2026-12-25)

## Phase 3

- [x] Verified download; a damaged archive is rejected
- [x] All 125 RE1-OB cases converted, none rejected; rebuilding gives identical files
- [x] Labels and the raw archive kept apart from the processed telemetry
- [x] Service guessed from innocent data at 0.17, where chance is 0.20; the check catches a planted leak
- [x] Exploratory figures reproducible with the `profile` command
- [x] 25 unit tests and 3 dataset tests pass locally
- [x] Phase guide: [docs/learning/phase-03.md](docs/learning/phase-03.md)
- [x] CI passes on GitHub, including the dataset job (2026-12-25)

## Phase 4

- [x] Migrations run up, down and up again, and match the models
- [x] The inference role is denied access to labels
- [x] Roles enforced on every route; a locked-out user loses access at once
- [x] Five parallel requests with one `Idempotency-Key` create one investigation
- [x] The work of a killed worker process is resumed by another worker
- [x] Module boundaries checked by import-linter
- [x] Real API and worker processes run with all 125 RE1-OB incidents
- [x] 33 unit, 3 dataset and 32 integration tests pass locally
- [x] Phase guide: [docs/learning/phase-04.md](docs/learning/phase-04.md)
- [x] CI passes on GitHub (2026-12-25)

## Phase 5

- [x] All seven requested methods and BARO compared on development and validation cases, with the onset given and detected: [docs/04-anomaly-detection.md](docs/04-anomaly-detection.md)
- [x] AC@k and MRR match hand-calculated values; AC@k also matches the RCAEval scorer
- [x] BARO reproduces its published RE1-OB scores
- [x] Investigations save ranked suspects with evidence, or abstain
- [x] Real API and worker processes complete 30 investigations; the typical one takes 0.04 s
- [x] 60 unit, 4 dataset and 34 integration tests pass locally
- [x] Phase guide: [docs/learning/phase-05.md](docs/learning/phase-05.md)
- [x] CI passes on GitHub (2026-12-25)

## Phase 6

- [x] Current models, prices, error codes and retry rules read in the official documentation (2026-12-25)
- [x] Answers are validated; cut-off, malformed and refused answers become clear errors
- [x] Retries tested with simulated 429, 500, 503 and timeouts; billing errors are not retried
- [x] An investigation cannot exceed its limit, also with parallel calls, timeouts and a replaced worker
- [x] Tokens, cost, duration and prompt version of every attempt are stored
- [x] Tests replace the API key and the network, so neither they nor CI can make a paid call
- [x] 85 unit, 4 dataset and 38 integration tests pass locally
- [x] Phase guide: [docs/learning/phase-06.md](docs/learning/phase-06.md)
- [x] Real calls work (17 in the Phase 7 trial, 2026-12-25)
- [x] CI passes on GitHub (2026-12-25)

## Phase 7

- [x] A full investigation completes, from the request to the report, with a simulated model
- [x] After a crash, the next worker continues and does not repeat paid model calls
- [x] A failed analyzer gives a partial report that names the gap
- [x] The verifier rejects a planted false citation and a planted wrong number; after a second violation the statistics answer
- [x] A model that obeys injected text completely changes nothing in the result
- [x] Recommendations come from an approved list and wait for a person's decision
- [x] Real API and worker processes complete 30 statistical investigations with reports; the typical one takes 0.42 s
- [x] 148 unit, 4 dataset and 52 integration tests pass locally
- [x] Phase guide: [docs/learning/phase-07.md](docs/learning/phase-07.md)
- [x] Paid trial on 5 development cases for $0.0044: the model answered 4 and one raised no alarm; no answer was rejected; same ranking as the statistics (`experiments/model-gpt-6-luna-development-20261225-112211.json`)
- [x] After fixing the checks and the prompt: 2 development cases for $0.0017, both right, without filler suspects
- [x] One validation case from each of the 5 experiments, once, for $0.0049: the right service is first in 4 of 5 for the model and for the statistics. On the packet loss case the model ranks it 2nd and the statistics 4th (`experiments/model-gpt-6-luna-validation-20261225-113741.json`)
- [x] The other 20 validation cases, in Phase 10
- [x] CI passes on GitHub (2026-12-25)

## Known gaps

- Memory and disk on the development machine are tight. Later phases must process one case at a time, and RE2 must not be extracted in full.
- On the development machine, the `.venv` activation scripts still point to an old folder. `uv run` is not affected.
- On a development machine one person can read every password in `.env`, so the separation of roles protects against mistakes, not against that person. In a deployment each process must receive only its own secrets.
- Packet loss in a service that many others call is blamed on the callers by the statistics. The model now sees the call graph; it helped on validation, but not on the test cases.
- Whether a real model resists injected text is not tested. The tests assume that it does not, and check that the code around it holds.
- On the packet loss case the model called its support for the wrong service "strong". Its own confidence words are not reliable.
- The approved actions were written for this project and have not been reviewed by an operations team.
- Validation has been looked at twice, so its scores are slightly optimistic. The test cases have only been part of the Phase 1 check and the BARO cross-check.
- RE1-TT and all RE2 archives have not been inspected.
- The test sets are too easy to show an advantage of the model: the statistics are wrong in only 3 of 35 experiments.
- The table in section 6.3 of the dataset analysis, and three checks named in section 5 of the anomaly detection document, came from exploratory scripts that are not in the repository.

## Phase 8

- [x] No validation or test case can be inserted into the collection of past incidents, whether the code is honest about the split or not
- [x] An incident never finds itself, checked for all 125 incidents through the real API
- [x] Keyword search, with and without reranking, compared with a random order on development and validation cases: [docs/05-retrieval.md](docs/05-retrieval.md)
- [x] Vector and hybrid search compared with Recall@K, MRR and NDCG, for $0.00006: no better than keywords with reranking
- [x] Three retrieval variants run with simulated embeddings, and continue without past incidents when the search fails
- [x] Retrieval variants run once on the same 5 validation cases as before, for $0.0136: 4, 4 and 5 of 5 right. No proof that past incidents help
- [x] 168 unit, 4 dataset and 59 integration tests pass locally
- [x] Phase guide: [docs/learning/phase-08.md](docs/learning/phase-08.md)
- [x] CI passes on GitHub (2026-12-25)

## Phase 9

- [x] Three pages work with real data: incidents with totals, investigation, evaluation results
- [x] Live progress continues after a page reload, checked in a browser with a slowed-down worker
- [x] Light and dark mode, chosen by the system or the user
- [x] Contrast and other WCAG 2.2 AA rules checked automatically on every page, in both modes and at phone size; skip link and table scrolling work with the keyboard
- [x] The access token never reaches the browser's scripts; writes from other websites are refused
- [x] Approve or reject actions, judge results, download the report as JSON
- [x] 171 unit, 4 dataset, 62 integration and 12 browser tests pass locally
- [x] Phase guide: [docs/learning/phase-09.md](docs/learning/phase-09.md)
- [x] CI passes on GitHub (2026-12-25)
- After the MVP: chat assistant, PDF export, logs and traces

## Phase 10

- [x] Evaluation plan written before the test cases were scored: [docs/06-evaluation.md](docs/06-evaluation.md)
- [x] RE1-SS downloaded, checked and converted; labels do not leak (service guessed in 0.16 of cases)
- [x] Paid runs have a budget, continue after an interruption, and never repeat a finished case
- [x] The final command refuses to run if the methods or the plan changed, or if a set was already scored
- [x] Rehearsed on validation cases and on synthetic Sock Shop cases
- [x] The evaluation page shows final results, with a p-value only where one was planned
- [x] 179 unit, 5 dataset, 62 integration and 12 browser tests pass locally
- [x] Phase guide: [docs/learning/phase-10.md](docs/learning/phase-10.md)
- [x] Final statistics, once: 0.92 against 0.70 for BARO on RE1-OB test (p = 0.062, not shown), and 0.97 against 0.85 on RE1-SS (p = 0.002)
- [x] All model variants on the 25 validation cases for $0.093: 0.96 without past incidents, 0.92 with them. Chosen: `llm_no_rag`
- [x] The chosen variant, once on each test set, for $0.163: 0.90 against 0.92 for the statistics on RE1-OB test, 0.90 against 0.94 on RE1-SS. **The model is not better**; the statistics stay the default
- [ ] A person judges a sample of the explanations (`data/eval/review.csv`)
- [x] CI passes on GitHub (2026-12-25)
