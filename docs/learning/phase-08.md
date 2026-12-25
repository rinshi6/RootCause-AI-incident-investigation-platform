# Phase 8: searching past incidents (RAG)

## What was built

Three new ways to investigate that give the model past incidents as hints. RAG means retrieval-augmented generation: search first, then let the model write with what was found.

| Variant | When past incidents are searched |
|---|---|
| `llm_vector_rag` | Once, before the model starts, by meaning |
| `llm_hybrid_rag` | Once, before the model starts, by meaning and keywords, then reranked |
| `llm_agentic_rag` | Whenever the model asks, in its own words |

| File (under `backend/src/rootcause/`) | Purpose |
|---|---|
| `retrieval/symptoms.py` | Describes an incident in words, and as a pattern without names |
| `retrieval/ranking.py` | BM25, rank fusion and similarity, as pure functions |
| `retrieval/search.py` | Combines them into one search |
| `retrieval/library.py` | The past incidents in PostgreSQL, bound to one incident |
| `retrieval/models.py` | The two tables |
| `investigation/history.py` | Turns past incidents into evidence; the search tool |
| `llm/client.py` | `embed`, with the same retries and spending limit as other calls |
| `evaluation/knowledge.py` | Creates past incidents from development cases |
| `evaluation/retrieval.py` | Compares the search methods |
| `evaluation/model.py` | Compares all variants on the same cases |

```mermaid
flowchart LR
  C[collect] -->|vector, hybrid| H[history]
  C -->|no RAG, agentic| R[root_cause]
  H --> R
  R -->|asks| T[tools]
  T --> R
  T -.->|agentic only| K[(past incidents)]
  H -.-> K
```

Methods, protections and results are in [Searching past incidents](../05-retrieval.md).

## Ideas to understand

**Embedding.** A model turns a text into 1,536 numbers, so that texts with similar meaning get similar numbers. "Similar" is measured by the angle between two such lists.

**Why keywords as well?** Embeddings blur exact names. BM25 finds `cartservice` when you write `cartservice`. Each method can find things that the other misses. In our measurements, adding vectors did not help, because all descriptions use the same few words.

**Rank fusion.** A BM25 score of 7 and a similarity of 0.7 cannot be added. Positions can: an incident that is near the top of both lists wins.

**Reranking.** The first search is rough and fast, and the second looks closely at the best 20. Ours compares patterns such as "the most affected service lacks memory, others are slow". On development cases this was the largest improvement of the phase.

**Same words on both sides.** Past incidents and the question are described by the same function. If one were a polished report and the other raw measurements, the search would compare writing styles.

**Hints, not proof.** A past incident becomes evidence without a service and without numbers. The verifier demands evidence about the suspected service, so "it was `cartservice` last time" can never be the only reason. A test plants exactly this answer.

**A rule the database enforces.** Code that filters for development cases can have a bug. The table therefore has a check (`split = 'development'`) and a foreign key on case *and* split to the label table. A validation case fails the first if it is honest, and the second if it lies.

**No vector index.** PostgreSQL compares the question with all 90 vectors. This is exact and fast at this size. An index such as HNSW gives up some accuracy for speed, which pays off from many thousands of entries.

## Run and verify

```powershell
powershell -ExecutionPolicy Bypass -File infra\wsl\dev.ps1 up
uv run python -m rootcause.manage migrate            # adds two tables
uv run python -m rootcause.manage import-labels re1-ob
uv run python -m rootcause.manage build-knowledge re1-ob
```

The dataset must have been imported (`POST /datasets/import`). Expected from the last command: `45 past incidents stored, 90 texts without an embedding`. With `--pay` it also creates the embeddings, for at most $0.01. Later runs pay only for texts that changed.

Then start the API and the worker, investigate an incident with `{}`, and open `GET /incidents/{id}/similar`. You get up to three past incidents. This is free, because it uses keywords and the pattern only.

Tests, without cost:

```powershell
uv run pytest backend/tests/unit/test_retrieval.py
uv run pytest -m integration backend/tests/integration/test_history.py
```

`uv run pytest` alone now skips the integration tests. They recreate the database `rootcause_test` on the server in `.env`, so they should run only when you ask for them.

Compare the variants (shows the highest cost first; `--pay` runs it):

```powershell
uv run python -m rootcause.evaluation.model --split validation --cases 5 --limit-usd 0.02
```

## Common errors

| Message | Cause and fix |
|---|---|
| `import the dataset re1-ob first` | Past incidents belong to a project, which the import creates |
| Violation of `fk_historical_incidents_opaque_case_id_split` | The labels are not imported, or a case is not a development case |
| Gap `history: history_unavailable` | There are no embeddings yet. Run `build-knowledge` with `--pay` |
| Gap `history: model_not_configured` | No `OPENAI_API_KEY`. The question itself needs an embedding too |
| `/similar` returns an empty list | The analyzers found nothing unusual, or the collection is empty |

A gap does not stop an investigation. The model continues without past incidents, and the report says so.

## Interview discussion

**"How did you build your RAG system?"** I started with the question of what a good result is, wrote that down as a graded definition, and measured a random order first. Then I added one method at a time. The first surprise was that keyword search mostly found incidents of the same service instead of the same problem.

**"How do you know that retrieval does not leak answers?"** Past incidents contain answers on purpose, so I separate at three levels: experiments are split as a whole, the database refuses anything but development cases, and each search excludes its own incident. During evaluation on development cases I also hide other runs of the same experiment.

**"Why not a vector database?"** I have 90 vectors. PostgreSQL stores them next to the rest of the data, in the same transactions and with the same permissions. I would think about a separate system when an exact scan becomes too slow and an index in PostgreSQL does not help.

**"Agentic or classic RAG?"** Classic search costs one embedding, and code decides the question, so it is predictable. The agentic variant can ask follow-up questions but may search badly or not at all. I built both. On five cases the agentic one got one more right, but that is a single run, so I do not claim an advantage.

**"What is the weak point?"** The past incidents are generated, so they are far more uniform than real reports. A good result here would not prove that the search works on documents written by tired people at night. And none of the validation problems is in the collection, so the search can teach patterns but never deliver the answer. That is fair, but harder than daily operation, where incidents repeat.

## Assignments

1. **Break a protection.** Remove the foreign key from migration `0005_history.py` in a scratch branch and run `test_history.py`. Which test fails, and what would have happened without it?
2. **Change the words.** Add the first metric that became unusual to `describe_symptoms`. Run `python -m rootcause.evaluation.retrieval` before and after, on development cases only. Is the difference larger than the interval?
3. **Weigh the lists.** Give BM25 double weight in `fuse`. Write the test by hand first. Then argue whether 5 validation experiments are enough to choose a weight.
