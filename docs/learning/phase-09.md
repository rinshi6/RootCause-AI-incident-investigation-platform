# Phase 9: the dashboard

## What was built

A web dashboard with three pages, all with real data from the API.

| Page | Address | Shows |
|---|---|---|
| Incidents | `/` | Totals, investigations per day, most suspected services, and the list with filters |
| Investigation | `/incidents/{id}` | Live progress, root causes, charts, service calls, timeline, evidence, similar incidents, actions to approve, human review |
| Evaluation | `/evaluations` | Stored results of all methods, with 95% intervals |

The chat assistant, PDF export, logs and traces come after the MVP, as planned in Phase 1.

| File (under `frontend/`) | Purpose |
|---|---|
| `src/app/api/session/route.ts` | Sign in and out; keeps the access token in a cookie |
| `src/app/api/v1/[...path]/route.ts` | Forwards requests, and the progress stream, to the API |
| `src/lib/backend.ts` | What only the dashboard's server may know |
| `src/lib/api-types.ts` | TypeScript types, generated from the API |
| `src/components/incident/data.ts` | Loads an incident and follows its progress |
| `src/components/incident/metric-charts.tsx`, `call-graph.tsx` | Recharts and React Flow |
| `src/components/evaluation/view.tsx` | Results with their intervals |
| `src/components/ui/` | Building blocks copied from shadcn/ui |
| `e2e/dashboard.spec.ts` | Browser tests |

New in the backend: `GET /analytics`, `GET /evaluations/results`, `GET /auth/me`, and filters for the incident list (`investigation/overview.py`, `api/routers/analytics.py`).

```mermaid
sequenceDiagram
  participant B as Browser
  participant N as Dashboard server (Next.js)
  participant A as API
  B->>N: email and password
  N->>A: POST /auth/token
  A-->>N: access token
  N-->>B: cookie that scripts cannot read
  B->>N: GET /api/v1/investigations/{id}/events + cookie
  N->>A: the same request + Authorization header
  A-->>B: progress events, passed through as they arrive
```

## Ideas to understand

**Backend for frontend.** The browser talks only to the dashboard's own server, which adds the access token. If a harmful script ever runs in the page, it can act while the page is open, but it cannot steal the token and use it elsewhere. A token in `localStorage` could be copied by any script.

**The price of cookies.** The browser adds a cookie to every request, also when another website caused it. This attack is called CSRF. Two things stop it: the cookie is `SameSite=Lax`, and the server refuses every write whose `Origin` header is not our own address.

**A forwarder must not forward everything.** `..` in the path would reach pages outside `/api/v1`, and `/auth/token` would hand the token to the browser. Both are refused, and only listed headers pass.

**Server components and client components.** Next.js runs a component on the server unless the file says `"use client"`. Here the server part is small: it checks that a session exists and draws the frame. The pages change all the time, so they load their data in the browser.

**Server state is not UI state.** What the API knows lives in TanStack Query, which caches it, retries and refreshes. What the user chose lives in the address (`/?severity=critical`), so a reload or a shared link shows the same list. Very little is left for `useState`.

**Why progress survives a reload.** Every event contains the complete progress, not only the change. A new page needs one event to know everything. The alternative, sending differences, needs event numbers and a memory of old events.

**Types from the API.** `openapi.json` is generated from the Python code, and `api-types.ts` from `openapi.json`. If a field is renamed in Python, the dashboard no longer compiles. Two checks in CI make sure that nobody forgets to generate them again.

**Accessible charts.** A color never carries a meaning alone: states have an icon and a word, and every chart and the call graph can be shown as a table or a list. A service keeps its color while others are added or removed. The four line colors were checked for color blindness.

**Honest numbers.** The evaluation page shows the interval next to every result. When all cases gave the same result, resampling yields "100% to 100%". That looks like certainty but only means too few cases, so the page says exactly that.

## Run and verify

You need [Node.js](https://nodejs.org) 24. In PowerShell, from the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File infra\wsl\dev.ps1 up
uv run python -m rootcause.manage migrate
uv run python -m rootcause.manage create-user you@example.com --role admin   # once
uv run python -m rootcause              # terminal 1
uv run python -m rootcause.worker       # terminal 2

cd frontend                             # terminal 3
npm ci
npm run build
npm start                               # http://127.0.0.1:3000
```

While you change the dashboard, use `npm run dev` instead of the last two commands.

1. Sign in. The list is empty, and an admin sees a button to import the dataset.
2. Open an incident and press **Start**. Statistics are free. The other choices use paid OpenAI calls, for at most $0.05 each.
3. Past incidents appear after `uv run python -m rootcause.manage import-labels re1-ob` and `uv run python -m rootcause.manage build-knowledge re1-ob`.

Checks, without cost:

```powershell
cd frontend
npm run lint
npm run types
npm run build
npm run e2e      # needs the containers; recreates the database rootcause_test
```

The browser tests start their own API, worker and dashboard on ports 8100 and 3100, with demo data and without an OpenAI key. They use Edge on Windows. Expected: `12 passed`, in about a minute.

After a change of the API, from the project folder:

```bash
uv run python -m rootcause.api.schema > frontend/openapi.json    # in Git Bash or WSL
cd frontend && npm run api-types
```

Windows PowerShell 5.1 writes `>` in another text encoding, so do not use it for the first command.

## Common errors

| What you see | Cause and fix |
|---|---|
| "The API does not answer. Is it running?" | Start `python -m rootcause`, or set `API_URL` if it runs elsewhere |
| An investigation stays on "Waiting" | The worker is not running |
| Sign-in leads back to the sign-in page | The session ended (60 minutes), or `AUTH_SECRET` changed. Sign in again |
| "This request came from another website." | A proxy in front of the dashboard changes the `Host` header. It must pass on the original one |
| "too many requests" while signing in | The limit is 10 per minute for the whole dashboard, see below |
| `npm run e2e` cannot find a browser | Install Edge, or change `channel` in `playwright.config.ts` |
| `Could not find a production build` | Run `npm run build` before `npm start` or `npm run e2e` |

## Known limits

- **Sign-in limit:** the API counts sign-ins per address, and now all of them come from the dashboard's server. One person who guesses passwords can block others for a minute. Phase 13 has to pass on the real address in a way that cannot be faked.
- **Signing out** deletes the cookie. A token that was copied before stays valid for up to 60 minutes.
- **No live accuracy:** the API cannot read the labels, so the overview shows what people judged. Measured accuracy is on the evaluation page.

## Interview discussion

**"Where do you store the token?"** In a cookie that scripts cannot read, set by the dashboard's own server. I explain the trade-off: this moves the problem from stolen tokens to CSRF, which I then handle with `SameSite` and a check of the origin. A test sends a write from another origin and expects 403.

**"Why server-sent events and not WebSockets?"** Data flows in one direction. SSE is ordinary HTTP: it passes through the forwarder with the same authentication, and the browser reconnects by itself. I would choose WebSockets if the user also sent a stream, such as in shared editing.

**"How do you keep frontend and backend in step?"** The types are generated, and CI fails when they are old. It does not cover the event stream, because OpenAPI cannot describe events. That type is written by hand, and a browser test covers it.

**"How do you test a frontend?"** Twelve browser tests against the real API, worker and database, instead of many tests with imitated parts. They cost about a minute and would notice a wrong cookie, a buffered stream or a missing permission. Only states that are hard to produce, such as a model's answer, use imitated data.

**"What did testing find?"** On a phone, wide tables could be scrolled with a finger but not with a keyboard. The automatic accessibility check found it only when it also ran at phone size. Such checks cannot judge everything, so I also looked at every page.

## Assignments

1. **Attack the forwarder.** Remove the `Origin` check in a scratch branch and run the browser tests. Then write a small HTML page on another port that sends a write. Does `SameSite=Lax` alone stop it? Try it from `localhost` and from `127.0.0.1`, and explain the difference.
2. **Add a filter for the status `open` and `resolved`.** The API already supports it. Which files change, and which do not? Extend the browser test first.
3. **Show the P95 of every step.** Extend `get_totals` with one query, add it to the overview, and generate the types again. Which check fails if you forget the last part?
