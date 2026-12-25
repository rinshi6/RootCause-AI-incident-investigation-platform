# Project progress

| Phase | Status |
|---|---|
| 1. Requirements and design | Done |
| 2. Environment and repository | In progress |
| 3. Dataset processing | Not started |
| 4. Database and backend | Not started |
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
- [ ] Decisions 16 to 18 approved: [docs/decisions.md](docs/decisions.md)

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
- [ ] CI passes on GitHub (workflow written, never run)

## Known gaps

- Memory and disk on the development machine are tight. Later phases must process one case at a time, and RE2 must not be extracted in full.
- `uv run mypy` and `uv run pytest` fail on the development machine because `.venv` was created in another folder. Recreate it with `uv sync --reinstall`.
- RE1-SS, RE1-TT and all RE2 archives have not been inspected.
- Token counts in the cost estimate are assumptions until Phase 6.
- The figures in the dataset analysis came from throwaway scripts. Phase 3 rebuilds them as repository code.
