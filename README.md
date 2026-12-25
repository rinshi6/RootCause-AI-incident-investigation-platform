# RootCause AI

Evidence-backed root cause analysis for microservice incidents. Statistics find the anomalies, a language model explains them, and every claim must cite evidence that code can check.

**Status:** early development. See [PROJECT_PROGRESS.md](PROJECT_PROGRESS.md). Investigations rank suspected services with statistics, or let a model investigate with tools and past incidents, and check its answer. A dashboard shows live progress, evidence and evaluation results. On 125 cases of an application that was never used for tuning, the statistics name the right service first in 97%, and the published method BARO in 85% (p = 0.002). A language model on top did not find the cause more often (90% against 94%, p = 0.125; here a case without an alarm counts as wrong), so the statistics are the default and the model is optional, for explanations. Results and limits are in [Final evaluation](docs/06-evaluation.md).

## Run it locally

You need Docker, [uv](https://docs.astral.sh/uv/) and, for the dashboard, [Node.js](https://nodejs.org) 24. uv installs Python 3.12 if it is missing.

First copy `.env.example` to `.env` and change every `change-me` value. Then start PostgreSQL and Redis in one of two ways.

**Docker Desktop, Linux or macOS:**

```bash
docker compose up -d --wait
```

**Windows with Docker Engine inside WSL** (uses less memory; needs Ubuntu 24.04 in WSL). Run in PowerShell from the project folder:

```powershell
wsl -d Ubuntu-24.04 -u root bash infra/wsl/install-docker.sh        # once
powershell -ExecutionPolicy Bypass -File infra\wsl\dev.ps1 up       # start
powershell -ExecutionPolicy Bypass -File infra\wsl\dev.ps1 down     # stop, keeps the data
```

Then prepare the database and start the API and the worker:

```bash
uv sync
uv run python -m rootcause.manage migrate
uv run python -m rootcause.manage create-user you@example.com --role admin
uv run python -m rootcause           # http://127.0.0.1:8000/docs
uv run python -m rootcause.worker    # in a second terminal
```

And the dashboard, in a third terminal:

```bash
cd frontend
npm ci
npm run build
npm start                            # http://127.0.0.1:3000
```

Build the dataset first (see [Data](#data)). Then sign in as the admin and import it with one click.

An OpenAI key is optional. The default variant, `statistical`, never uses it. The variants that start with `llm_` do, and cost at most `max_cost_usd` per investigation. With `OPENAI_API_KEY` in `.env`, `uv run python -m rootcause.llm` shows what a small test call would cost, and `--pay` makes it.

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run lint-imports                  # module boundaries
uv run pytest -m "not integration and not dataset"   # no containers or data needed
uv run pytest -m dataset             # needs the archive, see Data
uv run pytest -m integration         # needs the containers; recreates the database rootcause_test
```

In `frontend/`:

```bash
npm run lint
npm run types
npm run build
npm run e2e                          # browser tests; needs the containers, recreates rootcause_test
```

## Documentation

- [Requirements](docs/01-requirements.md)
- [Dataset analysis and leakage controls](docs/02-dataset-analysis.md)
- [Statistical anomaly detection: methods and results](docs/04-anomaly-detection.md)
- [Searching past incidents: methods and results](docs/05-retrieval.md)
- [Final evaluation: plan and results](docs/06-evaluation.md)
- [Architecture](ARCHITECTURE.md) and [decisions](docs/decisions.md)
- [Roadmap and cost](docs/03-roadmap.md)
- [Learning guide](docs/learning/)

## Data

This project uses [RCAEval](https://zenodo.org/records/14590730) by Pham et al., licensed under CC BY 4.0. The data is not included in this repository. Download it (31 MB), convert it and test it for label leakage:

```bash
uv run python -m rootcause.processing download re1-ob
uv run python -m rootcause.processing build
uv run python -m rootcause.processing check
uv run python -m rootcause.evaluation        # compare the statistical methods
uv run python -m rootcause.evaluation.model  # compare all variants; shows the cost, --pay runs it
uv run python -m rootcause.evaluation.retrieval   # compare ways to search past incidents
```

The final evaluation also uses a second application, Sock Shop (79 MB). Its commands are in the [evaluation plan](docs/06-evaluation.md).
