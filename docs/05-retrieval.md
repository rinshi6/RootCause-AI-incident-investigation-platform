# Searching past incidents: methods and results

An investigation can look up past incidents that resemble the current one. This page explains where those incidents come from, how the search works and what has been measured so far.

**Not measured yet:** vector and hybrid search with real embeddings, and whether past incidents help the model at all. Both need paid calls. The code is ready and tested with simulated embeddings.

## Where the past incidents come from

RCAEval contains no written incident reports, so we generate short descriptions from development cases. Each one has two sections:

| Section | Made from | Example |
|---|---|---|
| Symptoms | The analyzers' measurements | "The most affected service has unusual CPU and memory and latency. Other services have unusual latency. Most affected service: cartservice. …" |
| Resolution | The label, and how it relates to the symptoms | "Root cause: cartservice. It ran short of memory. The most affected service was the root cause." |

- They are marked `origin = derived`. Nobody wrote them after a real incident.
- They do not say how the problem was repaired, because the dataset does not know.
- 45 of the 50 development cases are included. In the other 5, the analyzers raise no alarm, so there are no symptoms to describe.

## Keeping answers out

A past incident contains its answer. That is its purpose, and also the greatest risk for the evaluation.

| Risk | Protection |
|---|---|
| A validation or test case gets into the collection | The database refuses it: `split` must be `development`, **and** case and split together must exist in the label table. Lying about the split does not help |
| An incident finds itself | Every search is bound to one incident and leaves it out |
| A development case finds another run of the same experiment | The evaluation hides the whole experiment. Validation experiments are never in the collection |
| The investigation reads the label table | It has no permission. The collection is written by an admin command with another database role |

**One limit:** the application hides only the incident itself. If you investigate a development case through the API, it can find another run of the same experiment. Accuracy must therefore come from the evaluation commands.

## How the search works

1. Describe the current incident with the same function that described the past ones.
2. **Keywords (BM25):** rare words count more, and repeated words count less and less.
3. **Vectors:** compare the meaning of the texts, using `text-embedding-3-small`.
4. **Fusion:** add up `1 / (60 + position)` from both lists. Their scores have different scales, so only positions are used.
5. **Reranking:** sort the best 20 by the *pattern* of the symptoms, which contains no service names.
6. **Compression:** keep one incident per root cause and fault, at most three, and leave out the list of metrics.

The names are a problem because they dominate words and probably embeddings. A search for "cartservice is short of memory" finds other `cartservice` incidents, although another service that ran short of memory is more instructive. The pattern describes only what kind of metric changed in the most affected service and what changed in the others.

## Results of the free methods

What counts as relevant is **our own definition, not a dataset label**: grade 2 for the same kind of fault, and grade 1 for the same service with another fault. K is 5. "Random" is the average of 200 shuffles.

| Method | Development NDCG@5 | Validation NDCG@5 | Validation P@5 | Validation MRR |
|---|---:|---:|---:|---:|
| Random order | 0.16 | 0.27 | 0.40 | 0.61 |
| Keywords | 0.46 | 0.43 | 0.74 | 0.84 |
| Keywords, reranked | **0.75** | **0.68** | **0.86** | **0.86** |

Read these with care:

- **The intervals are wide.** On validation, the 95% interval of NDCG@5 is 0.28 to 0.65 for keywords and 0.45 to 0.90 with reranking. There are only 5 validation experiments.
- **The reranker was designed on development cases** and with this definition of relevance in mind. The validation cases were then scored for the first time.
- **Recall@5 cannot be high.** A validation search has about 20 relevant incidents, so five results can reach 0.25 at most.
- **Finding a similar incident is not the same as finding the cause.** Only the comparison of the variants can show whether it helps.

**Chunking.** On development cases, one text per incident scored 0.79 after reranking, and one text per section 0.75. That is far less than the uncertainty. We keep the sections, because questions written by the model may refer to symptoms or to causes.

## Repeat it

```powershell
uv run python -m rootcause.evaluation.retrieval                      # free methods
uv run python -m rootcause.evaluation.retrieval --split validation
uv run python -m rootcause.evaluation.retrieval --pay                # adds vectors, at most $0.01
```

The result files are `experiments/retrieval-*.json`.
