# Phase 5: statistical anomaly detection

## What was built

An investigation now names suspects. The worker finds when the incident started, scores every metric, ranks the services, saves its evidence, and says so when it finds nothing. No language model is involved.

| File (under `backend/src/rootcause/`) | Purpose |
|---|---|
| `anomaly/detectors.py` | The seven requested methods and `SustainedShift`, all with the same `score(before, after)` |
| `anomaly/analysis.py` | `find_onset` and `analyze`: the complete investigation, including abstention |
| `evaluation/scoring.py` | AC@k, MRR, group bootstrap, paired test (a permutation test since Phase 10), precision and recall |
| `evaluation/baro.py` | The published baseline |
| `evaluation/statistics.py`, `evaluation/__main__.py` | Compares all methods and writes `experiments/*.json` |
| `investigation/service.py` | `complete` saves the findings, `root_causes` reads them |
| `backend/migrations/versions/0002_findings.py` | Tables `anomalies` and `root_cause_predictions` |

`anomaly` knows nothing about the database or the labels. import-linter checks that.

The results, and how far to trust them, are in [Statistical anomaly detection](../04-anomaly-detection.md).

## Ideas to understand

**Why the median?** Take the values 1, 2, 3, 4, 100. The mean is 22 and describes none of them. The median is 3. One extreme value cannot move it. The interquartile range does the same job for spread.

**Statistical and practical significance.** A metric that is always 5.00 and moves to 5.02 is many spreads away from normal, and nobody cares. The 10% floor in `SustainedShift` asks for a change that also matters.

**Anomaly is not cause.** When the database slows down, everything that calls it slows down too. The loudest service is often a victim. This is why packet loss fails.

**Onset given and onset detected.** Papers often tell the method when the fault began. A real system has to find out. Mixing the two makes results look better than the product is.

**Development and validation.** You improve a method on one set and check it on another. Each time you look at validation and react, it becomes a little more like development. That is why the test cases stay closed until Phase 10.

**Repetitions are not independent.** Five runs of one experiment are closer to one observation than to five. The group bootstrap draws whole experiments, and the interval grows from comfortable to honest.

**Abstaining.** There is always a "most unusual" service, even on a quiet day. Without a threshold, the system would accuse one every time.

## Run and verify

The database needs the new tables once:

```powershell
powershell -ExecutionPolicy Bypass -File infra\wsl\dev.ps1 up
uv run python -m rootcause.manage migrate
uv run python -m rootcause            # terminal 1
uv run python -m rootcause.worker     # terminal 2; restart it if it was running
```

At <http://127.0.0.1:8000/docs>, start an investigation as in Phase 4 and call `GET /api/v1/incidents/{id}/root-causes`. Expected: up to five services with a score, and for each the metrics that changed, with the usual value, the new value and the time.

Compare the methods (about 90 seconds; needs the processed dataset, but no containers):

```powershell
uv run python -m rootcause.evaluation
```

Tests:

```powershell
uv run pytest backend/tests/unit/test_anomaly.py backend/tests/unit/test_scoring.py
uv run pytest -m dataset
uv run pytest -m integration
```

## Common errors

| Message | Cause and fix |
|---|---|
| `relation "anomalies" does not exist` | Run `manage migrate` |
| 404 "no completed investigation" | The worker is not finished, or the investigation is from Phase 4. Start a new one |
| `abstained: true`, `not_enough_data` | `observed_until` leaves fewer than 150 seconds |
| `abstained: true`, `no_anomaly_found` | No service reached the threshold. This is an answer, not an error |
| `labels.parquet` not found | Run `rootcause.processing download re1-ob`, then `build` |
| The evaluation is very slow, or the computer swaps | It uses three processes. Stop the containers first |

## Interview discussion

**"Why not start with the LLM?"** Without a baseline, I could not say whether the model helps. The statistics cost nothing per incident and take about 0.04 seconds. The model has to beat them where they fail.

**"Your method scores 0.94, and BARO 0.74. Did you beat the paper?"** No. I designed mine on those cases. On validation it is 0.80 against 0.76, which is one case out of 25. I can say that it is not worse.

**"Tell me about a bug you found through evaluation."** The onset step averaged 42 metrics. A CPU rise of 300 times in one of them vanished in the average, and the system abstained. I fixed it with synthetic single-metric faults, so that I would not tune on the validation set. I still report that validation was seen twice.

**"How do you know that there is no leakage?"** I ran the same ranking on data from before the fault. It is right about as often as guessing.

**"What would you do about packet loss?"** Use the call graph. If all callers of one service slow down together and it looks fine itself, suspect the shared dependency.

## Assignments

1. **Break the floor.** Set `floor` in `SustainedShift` to `0.0` and run the unit tests and the evaluation. Which kinds of fault get worse, and why?
2. **Add a detector.** Write one that uses the median absolute deviation instead of the IQR. Add it to `_detectors` and to the unit tests. Judge it on development cases only.
3. **Use the call graph on paper.** For Online Boutique, write down which services call `productcatalogservice`. Then describe a rule that would solve the packet loss case, and one situation in which the rule would be wrong.
