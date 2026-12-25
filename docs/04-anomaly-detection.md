# Statistical anomaly detection

How the system finds the faulty service without a language model, how well it works, and where it fails. This is the baseline that the model variants must beat.

Every number here comes from [statistics-re1-ob-canonical.json](../experiments/statistics-re1-ob-canonical.json) or [statistics-re1-ob-full.json](../experiments/statistics-re1-ob-full.json), unless the text says otherwise. To repeat the runs:

```powershell
uv run python -m rootcause.evaluation
uv run python -m rootcause.evaluation --windows full
```

## 1. Summary

- `sustained_shift`, our own variant of the IQR method, ranks the right service first in **0.94 of development cases and 0.80 of validation cases**, without being told when the fault began.
- **On validation it is not significantly better than IQR or BARO** (0.76 each). The large lead on development cases is partly the result of designing the method there.
- It fails completely on one validation experiment: packet loss in `productcatalogservice`, 0 of 5.
- Sustained shift has not been run against the labels of the 50 test cases or on RE1-SS. They are for Phase 10. The test cases are not completely untouched: the first check in Phase 1 scored IQR and z-score on all 125 raw cases, and so does the BARO cross-check in section 5.

## 2. How an investigation works

1. **Find the onset.** The first 120 seconds are assumed to be normal. For every second, take the distance from normal of the most unusual metric, capped at 30. The onset is the best single step in that series.
2. **Score each metric.** Take the typical (median) distance after the onset from the median before it, measured in usual spreads.
3. **Rank the services.** A service scores as high as its most unusual metric.
4. **Abstain** if there are fewer than 150 seconds of data, or if no service reaches 12.

## 3. The methods

| Method | Question it asks | Good at | Weak at |
|---|---|---|---|
| Static threshold | Is it above a fixed limit learned from normal data? | Simple, instant, easy to explain | One limit per metric for all situations; must be relearned when load changes |
| Z-score | How many standard deviations from the mean? | Cheap, well known | Earlier spikes inflate the standard deviation and hide a fault |
| Rolling z-score | Is it unlike the last 60 seconds? | Sudden jumps; needs no onset | After a minute the fault is the new normal; reacts to every blip |
| IQR | The same as z-score, with median and quartiles | Robust to earlier spikes | A single later spike still counts fully; very steady metrics get huge scores |
| Isolation Forest | Is this combination of a service's metrics rare? | Unusual combinations of ordinary values | Slowest; hard to explain; ignores how *far* a value has moved |
| Change point | Where is the best step, and how large is it? | Needs no onset; precise for clear steps | Slow drifts; there is always a "best" step, even in noise |
| Correlation | Does it move together with user-facing latency? | Shows what is related | Victims correlate as well as the cause; says nothing about size |
| **Sustained shift** | Is the *typical* later value far away, by an amount that matters? | Ignores spikes and tiny changes in steady metrics | Faults that last less than half of the observed time |
| BARO (outside baseline) | Largest rise over the median, in IQRs | Published and compared on this dataset | Only sees increases; shares the weaknesses of IQR |

Sustained shift changes two things in IQR. It uses the median distance instead of the largest, and the spread is at least 10% of the metric's usual level.

## 4. Results

Share of cases where the right service comes first (AC@1) or in the first three (AC@3). "Given" means that the method was told the true onset; "detected" means that it used ours. **Only "detected" describes the product.** Change point and correlation ignore the onset, so their two columns are equal.

| | Development, 50 cases | | | Validation, 25 cases | | | |
|---|---:|---:|---:|---:|---:|---:|---:|
| Method | AC@1 given | AC@1 detected | AC@3 detected | AC@1 given | AC@1 detected | AC@3 detected | MRR detected |
| Static threshold | 0.72 | 0.72 | 0.94 | 0.68 | 0.68 | 0.76 | 0.75 |
| Z-score | 0.74 | 0.60 | 0.94 | 0.76 | 0.76 | 0.80 | 0.81 |
| Rolling z-score | 0.28 | 0.26 | 0.60 | 0.24 | 0.24 | 0.72 | 0.50 |
| IQR | 0.72 | 0.74 | 0.88 | 0.76 | 0.76 | 0.80 | 0.81 |
| Isolation Forest | 0.48 | 0.64 | 0.92 | 0.36 | 0.44 | 0.76 | 0.63 |
| Change point | 0.46 | 0.46 | 0.82 | 0.44 | 0.44 | 0.92 | 0.66 |
| Correlation | 0.12 | 0.12 | 0.26 | 0.40 | 0.40 | 0.48 | 0.52 |
| BARO | 0.72 | 0.74 | 0.92 | 0.76 | 0.76 | 0.80 | 0.81 |
| **Sustained shift** | 0.96 | **0.94** | 1.00 | 0.80 | **0.80** | 0.80 | 0.85 |

**Uncertainty.** The 95% interval of sustained shift is 0.86 to 1.00 on development and **0.40 to 1.00 on validation**. The validation interval is that wide because the 25 cases are only 5 different experiments, repeated 5 times each. Repetitions succeed or fail together, so the bootstrap draws whole experiments.

**Onset.** The median error is +14 s on development and +12 s on validation. It is within 30 seconds in 0.86 and 0.92 of cases.

**Alarm.** Is there a fault at all? With the threshold of 12, the complete analysis raised no false alarm on the normal part of any of the 75 cases. It found 0.90 of the development faults and all validation faults.

## 5. How far to trust these numbers

- **The method was designed on the development cases,** so those scores are optimistic. The p-value of 0.031 against BARO on development has the same bias. (Until Phase 10 this document said 0.002. That test counted every case as independent; the new one treats the five repetitions of an experiment as one unit.)
- **Validation has been looked at twice.** The first version of the onset step averaged over all 42 metrics and scored 0.68 on validation. A fault in a single metric was diluted. I chose the replacement using development cases and synthetic faults in one metric, but a validation failure is what revealed the problem. The 0.80 is therefore slightly optimistic too.
- **Leakage control.** Using only data from before the fault, sustained shift finds the service in 0.06 to 0.08 of development cases, which is about chance (1 in 11). So its score does not come from traces of the experiment setup. This came from an exploratory script; a dataset test repeats a looser version of the check on every CI run.
- **The 10% floor is not finely tuned.** Floors from 5% to 100% gave similar development scores, also in an exploratory run.
- **The scorer was cross-checked.** Our AC@k equals RCAEval's own `Evaluator` on 125 real and 500 random rankings, and unit tests compare AC@k and MRR with values calculated by hand.
- **BARO was cross-checked.** On all 125 raw cases with the onset given, our version scores 0.736, 0.928 and 0.984 for AC@1, 3 and 5. The authors report 0.74, 0.93 and 0.98.

## 6. Where it fails

| Fault | Development | Validation |
|---|---:|---:|
| CPU, delay, disk, memory | 1.00 | 1.00 |
| Packet loss | 0.70 | **0.00** |

AC@1 of sustained shift, onset detected. **Packet loss is the open problem.** When `productcatalogservice` loses packets, its own metrics barely move, while the services that call it slow down. They get the blame. IQR and BARO fail in the same way.

No scoring of single metrics can fix this, because the evidence is in *who calls whom*. This is a clear opening for the model in Phase 7, which gets the call graph as a tool.

**Since Phase 7,** the evidence also lists services whose callers became slow together. In all 5 validation cases with packet loss, `productcatalogservice` is at the top of that list. Read this with care: the list was designed *after* seeing this failure, so the validation cases no longer test it fairly. On the 5 development cases with packet loss that raise an alarm, it names the right service once and never first. The statistical ranking does not use the list. In the first trial, on one of these cases, the model ranked the service second instead of the statistics' fourth place, but still blamed a caller.

**Two ways to count.** The product stays silent below the alarm threshold, and a silent case counts as wrong there. That lowers AC@1 on development from 0.94 to 0.86 (5 of 50 cases abstain). Validation stays at 0.80. `rootcause.evaluation.model` uses this stricter count for the model and the statistics alike.

## 7. What the short window costs

The canonical windows are cut to 480 seconds to remove leakage. With the full recordings, sustained shift scores 0.96 instead of 0.94 on development and the same 0.80 on validation. Z-score and change point are affected more, in both directions. The leakage control costs our method next to nothing.

## 8. A numerical trap

Some metrics are constant except for rounding noise of about 1e-17. Dividing by a spread that small produced scores in the trillions and put innocent services first. Spreads below a billionth of the metric's level now count as zero. scikit-learn has a similar rule, which our first version of BARO lacked.
