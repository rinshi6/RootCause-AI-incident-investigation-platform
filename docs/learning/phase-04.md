# Phase 4: database, API and worker

## What was built

You can sign in, import the 125 incidents, browse them, read their metrics, and queue an investigation that a separate process picks up. The investigation checks the telemetry and stops there. Phase 5 adds the analysis.

| File (under `backend/src/rootcause/`) | Purpose |
|---|---|
| `core/config.py` | `Settings` for the API and worker, `AdminSettings` for admin commands |
| `core/database.py`, `core/errors.py` | Shared table base, connection pool, errors with a meaning |
| `identity/` | Users, passwords, tokens, audit log |
| `incidents/` | Projects, services, incidents, dataset import, telemetry reader |
| `investigation/` | Requests, idempotency, and the job queue |
| `evaluation/` | Labels; nothing used during inference may import it |
| `api/` | Routes, role checks, rate limits, problem details |
| `worker.py` | Claims and runs investigations |
| `manage.py` | `migrate`, `create-user`, `import-labels` |
| `backend/migrations/` | The database schema and its permissions |

```mermaid
stateDiagram-v2
  [*] --> queued: request
  queued --> running: claim (attempt + 1)
  running --> completed: result saved
  running --> running: lease expired, claimed again
  running --> queued: unexpected error
  running --> failed: bad data, or 3 attempts used
```

## Ideas to understand

**Permissions instead of promises.** The API logs in as `app_inference`. If someone writes a query that reads labels, PostgreSQL refuses it. New tables are closed until a migration opens them.

**A lease instead of a lock.** A worker does not own an investigation; it borrows it for 60 seconds and keeps extending. If the process dies, nobody has to notice. The time simply runs out.

**The late worker.** Suppose worker A freezes, its lease expires, B finishes the job, and then A wakes up. Without protection, A would overwrite B's result. Each claim has a number (`attempts`), and saving works only with the current one. This is called a fencing token.

**`FOR UPDATE SKIP LOCKED`.** Two workers ask for the next job at the same moment. The second skips the row the first has locked and takes the next one, without waiting.

**Idempotency.** A client whose connection drops cannot know whether its request arrived, so it sends it again. The same `Idempotency-Key` returns the first investigation. A unique constraint decides this, because "check, then insert" fails when two requests arrive together.

**Keyset pagination.** `OFFSET 10000` reads and discards 10,000 rows, and a new incident shifts every page. We remember the last row instead: "give me what comes after this time and ID". The ID matters, because all replayed incidents start at the same time.

**The simulated present.** `until` and `observed_until` cut the data inside the reader. No caller can receive later rows and forget to drop them.

## Run and verify

Your `.env` needs three new values; see `.env.example`. Then:

```powershell
powershell -ExecutionPolicy Bypass -File infra\wsl\dev.ps1 up
uv run python -m rootcause.manage migrate
uv run python -m rootcause.manage import-labels re1-ob
uv run python -m rootcause.manage create-user you@example.com --role admin
uv run python -m rootcause            # terminal 1
uv run python -m rootcause.worker     # terminal 2
```

Open <http://127.0.0.1:8000/docs>, choose **Authorize**, and sign in with your email as the username. Then try, in this order:

1. `POST /api/v1/datasets/import` with `{"dataset": "re1-ob"}`. Expected: `created: 125`. Run it again: `existing: 125`.
2. `GET /api/v1/incidents`, and copy an `id`.
3. `POST /api/v1/incidents/{id}/investigate` with `{}`. Expected: 202 and `queued`.
4. `GET /api/v1/incidents/{id}/status`. Expected: `completed`, with 480 seconds and 42 metrics in the summary.

Tests: `uv run pytest -m integration`. They use their own database, `rootcause_test`, so your data is safe.

## Common errors

| Message | Cause and fix |
|---|---|
| `Field required` for `postgres_inference_password` or `auth_secret` | `.env` is missing the new values |
| `password authentication failed for user "app_inference"` | Run `manage migrate`; it also sets the passwords of the roles |
| `relation "users" does not exist` | Run `manage migrate` |
| Status stays `queued` | The worker is not running |
| `telemetry_unavailable` | The dataset was rebuilt after the import, or `data/processed` is missing |
| 429 when signing in | More than 10 attempts in a minute. Wait for the seconds in `Retry-After` |

## Interview discussion

**"Why PostgreSQL as a queue?"** The request, its status and its result are one row in one transaction. With a separate broker, I would have to handle the case where one was written and the other was not. I would switch when throughput demands it.

**"Is it exactly-once?"** No. A worker can die after doing the work and before saving, so the work may run twice. It is at-least-once execution with exactly one saved result.

**"How do you test a crash?"** A test starts a real worker process, checks that nobody can steal its job while it lives, kills it, and checks that another worker finishes the job.

**"Why look up the user on every request if you have a JWT?"** So that locking someone out works at once. It costs one primary-key lookup. The alternative is short tokens with refresh tokens, which is more code.

**"What would you change for production?"** Separate secrets per process, HTTPS, refresh tokens or single sign-on, and refusing sign-ins when the rate limiter is down.

## Assignments

1. **Read a query plan.** In `psql`, run `EXPLAIN ANALYZE` on the incident list with and without a status filter. Which index is used with 125 rows, and why might it be none?
2. **Resolve an incident.** Add `PATCH /api/v1/incidents/{id}` that changes `status`, for engineers only, with an audit entry. Write the role test first.
3. **Break the fence.** In `_update_claimed`, remove the `attempts` condition and run the worker tests. Explain the failure as if to a colleague.
