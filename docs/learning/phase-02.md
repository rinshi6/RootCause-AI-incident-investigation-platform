# Phase 2: environment and repository

## What was built

A small service that starts, checks its dependencies and reports the result. Every later phase plugs into it.

| File | Purpose |
|---|---|
| `pyproject.toml`, `uv.lock` | Dependencies. The first states what is allowed; the second records the exact versions installed |
| `docker-compose.yml` | PostgreSQL 18 with pgvector, and Redis |
| `backend/src/rootcause/core/config.py` | Typed settings; a missing password stops the program at startup |
| `backend/src/rootcause/core/logging.py` | JSON logs with redaction |
| `backend/src/rootcause/core/health.py` | Runs all dependency checks at once, each with a timeout |
| `backend/src/rootcause/api/app.py` | App factory, request IDs, health endpoint |
| `backend/src/rootcause/__main__.py` | Starts the server |
| `.github/workflows/ci.yml` | Lint, types, unit and integration tests as four parallel jobs |

## Ideas to understand

**App factory.** `create_app(settings, checks)` receives its dependencies instead of importing them. Tests pass in fake checks, so they run without a database. This is dependency injection without a framework.

**Health checks need timeouts.** A database can accept a connection and then never answer. Without a timeout, the health endpoint would hang too, exactly when you need it.

**503 when degraded.** Load balancers read the status code, not the JSON body. The body names the failed dependency but gives no error text, which could reveal host names. The error type goes to the log.

**Request IDs.** Each response has an `X-Request-ID`, which also appears in the application's log lines. A caller may supply one, but it is accepted only if it has safe characters, so nobody can inject fake log entries.

**Ports 5433 and 6380.** A native PostgreSQL often uses 5432 already. Both ports are bound to `127.0.0.1`, so other machines on your network cannot reach them.

**Redis may lose data.** It has no persistence, because it only holds things we can rebuild. Jobs will live in PostgreSQL.

**The Windows event loop.** Async psycopg does not work with the default event loop on Windows. That is why the server starts with `python -m rootcause` and not the `uvicorn` command.

## Run and verify

```powershell
powershell -ExecutionPolicy Bypass -File infra\wsl\dev.ps1 up
uv run python -m rootcause
# in a second terminal
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```

Expected: `status` is `ok`. Then stop Redis with `wsl -d Ubuntu-24.04 -u root docker compose stop redis` and call it again. You should get a 503 with `redis: unavailable` while PostgreSQL stays `ok`. PowerShell shows the 503 as an error, which is correct. Use `start redis` in the same command to recover.

When you finish working, run `dev.ps1 down` to give the memory back to Windows.

## Common errors

| Message | Cause and fix |
|---|---|
| `copy .env.example to .env` | The `.env` file is missing |
| `password authentication failed` | The password changed after the volume was created. PostgreSQL reads it only the first time. `docker compose down -v` resets it and **deletes the local database** |
| Database disappears after a few seconds | Ubuntu shut down because no session was open. Start it with `dev.ps1 up` |
| `Cannot connect to the Docker daemon` | Docker is not running |
| Ubuntu stops suddenly, or Windows warns about low memory | Close browsers and other large programs, then run `dev.ps1 up` again |
| `port is already allocated` | Change `POSTGRES_PORT` or `REDIS_PORT` in `.env` |
| `Psycopg cannot use the 'ProactorEventLoop'` | Start with `python -m rootcause` |

## What went wrong during setup

Ubuntu crashed in the middle of the first Docker install. The crash file reported a hardware error, which suggested a faulty processor. The timeline suggested something else: Windows logged a low-memory warning 10 seconds earlier, and had logged no hardware errors in 90 days. Halving WSL's memory limit and repeating the install worked.

The lesson matches this product's purpose. The loudest signal was probably a symptom, and evidence from a second source pointed to the likely cause. It is still "likely", because nothing proved it.

## Interview discussion

**"Why both `pyproject.toml` and a lock file?"** Ranges express compatibility, and the lock gives identical installs everywhere. CI uses `uv sync --locked`, which fails if the two disagree.

**"Liveness or readiness?"** This endpoint is readiness: "can I serve traffic?" A liveness probe asks "should I be restarted?" and must not check the database, or a database outage would restart every healthy API instance. We will split them when we deploy.

**"Is log redaction enough?"** No. It matches field names only. The main protection is `SecretStr` and never logging whole settings or requests.

## Assignments

1. Add `GET /api/v1/live`, which returns 200 without checking any dependency. Write the test first.
2. `redact_secrets` misses nested values such as `{"config": {"password": "x"}}`. Write a failing test, then fix it.
3. Stop PostgreSQL and request the health endpoint ten times. Read the logs, then describe in three sentences what an on-call engineer would conclude.
