# Project progress

| Phase | Status |
|---|---|
| 1. Requirements and design | Done |
| 2. Environment and repository | Done |
| 3. Dataset processing | Done |
| 4. Database and backend | Done locally; CI not run |
| 5. Statistical anomaly detection | Not started |
| 6. OpenAI integration | Not started |
| 7. LangGraph workflow | Not started |
| 8. Retrieval | Not started |
| 9. Frontend | Not started |
| 10. Evaluation | Not started |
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
- [ ] CI passes on GitHub

## Known gaps

- Memory and disk on the development machine are tight. Later phases must process one case at a time, and RE2 must not be extracted in full.
- On the development machine, the `.venv` activation scripts still point to an old folder. `uv run` is not affected.
- On a development machine one person can read every password in `.env`, so the separation of roles protects against mistakes, not against that person. In a deployment each process must receive only its own secrets.
- Investigations check the telemetry but produce no root causes until Phase 5.
- RE1-SS, RE1-TT and all RE2 archives have not been inspected.
- Token counts in the cost estimate are assumptions until Phase 6.
- The scores in section 8 and the table in section 6.3 of the dataset analysis came from throwaway scripts. Phase 5 rebuilds the scores as repository code.
