# Phase 1: learning guide

## What to know before each phase

You do not need all of this now. Learn each group just before the phase that uses it.

| Before phase | Concepts | You are ready when you can... |
|---|---|---|
| 2 | Containers, virtual environments, Git branches | explain the difference between an image and a container |
| 3 | Pandas, Parquet, time series, data leakage | explain why a random split is wrong for this dataset |
| 4 | Async Python, SQL joins and indexes, transactions, HTTP status codes | explain what `SELECT ... FOR UPDATE SKIP LOCKED` does |
| 5 | Mean, deviation, quantiles, precision, recall, MRR | calculate MRR by hand for three rankings |
| 6 | Tokens, structured output, function calling, backoff | explain why retries need jitter |
| 7 | State machines, checkpoints, idempotency | describe what happens if a worker dies after a model call but before saving |
| 8 | Embeddings, BM25, rank fusion | say when keyword search beats vector search |
| 9 | React, TypeScript, server-sent events | explain how a stream resumes after a disconnect |
| 10 | Confidence intervals, paired tests | explain why 74% and 78% on 50 cases may be the same |

## Four ideas behind the design

**1. Symptom and cause.** A caller waits for its callee, so slowness spreads *up* the call graph. If `frontend` and `currencyservice` are both slow, the deeper service is the better suspect. It is only a clue: an overloaded caller can also harm a healthy callee.

**2. Leakage.** Leakage is information available in testing that would not exist in real use. In RE1-OB, the start timestamp alone predicts the fault type with 90% accuracy, because experiments ran in batches. A system could look excellent while having learned only the recording schedule.

**3. Why not nine agents?** Each model call adds cost, delay and a new way to fail. A step deserves a model only when it needs judgement over unstructured or conflicting information. Finding the largest deviation does not. Weighing conflicting evidence might.

**4. Evidence ledger.** Code creates numbered facts, and the model may only refer to them. Checking a citation then becomes a lookup, not a matter of opinion.

## Discussing this in an interview

**"Why a modular monolith?"** I had one developer and no part that needed separate scaling. Splitting would have added network failures and distributed transactions for no benefit. Boundaries are enforced in CI, and ingestion is the first part I would extract, because its load would grow independently.

**"How do you know the AI helps?"** I compare it with a statistical baseline on the same cases, using paired tests, on data split by experiment type, plus a second system it was never tuned on.

**"How do you prevent hallucinations?"** I do not claim to prevent them. Code rejects invented citations and mismatched numbers, and the evaluation measures the unsupported claims that remain.

**"What was the hardest problem?"** Leakage. In the code-fault data, the faulty service was the only one with a new pod in all 30 cases, so a one-line rule would score 100%. I report results with that signal masked.

Expect follow-ups such as: What if PostgreSQL is down? How would you handle 1,000 services? Why not fine-tune? What would you do differently?

## Assignments

Try these yourself before Phase 3. Do not look for the answers in the repository; share your attempt and I will review it.

1. **Leakage detective.** Using only the file listing of `RE1-OB.zip` (`unzip -l`), write a rule that separates cpu and mem cases from the others. Then name two more places where labels might hide.
2. **MRR by hand.** The true service is ranked 1st, 3rd and not at all in three cases. Calculate AC@1, AC@3 and MRR.
3. **Failure analysis.** Choose one arrow in the investigation sequence diagram. Describe what happens if the process dies exactly there, and which table shows it.
4. **Challenge a decision.** Pick one entry in `docs/decisions.md` and argue the opposite in five sentences.
