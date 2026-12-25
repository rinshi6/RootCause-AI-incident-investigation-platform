# Final evaluation

This document was written in two steps. Section 1 was written on 2026-12-25, **before** the archive RE1-SS was opened and before any method was scored on the 50 test cases of RE1-OB in the way described here. The results are added below it, whatever they are.

## 1. The plan, fixed in advance

### Questions

1. **Statistics.** Does `sustained_shift`, the method of this project, find the root cause more often than BARO, the published method, on cases that nobody used to design it?
2. **Model.** Does an investigation with a language model find it more often than the statistics alone?

### Data

| Set | Cases | Experiments | Used for |
|---|---:|---:|---|
| RE1-OB validation | 25 | 5 | Choosing **one** of the four model variants |
| RE1-OB test | 50 | 10 | Both questions |
| RE1-SS, another application (Sock Shop) | 125 | 25 | Both questions; the harder and cleaner check |

An experiment is a combination of service and fault. It was repeated 5 times.

**Not perfectly clean:** in Phase 1, IQR, z-score and BARO were scored on all 125 raw cases of RE1-OB, so the average difficulty of the test cases was visible. Sustained shift was never scored on them. RE1-SS had not been opened at all.

### Rules

1. **Nothing is tuned any more.** The detectors, the alarm threshold, the prompts, the tools and the checks stay as they are in commit `249af70`. For RE1-SS, only the reading of the files and the list of who calls whom may be added. They are based on the structure of the files and on public documentation, never on scores.
2. **Main measure:** AC@1, the share of cases with the right service in first place, with the onset detected by our own code. AC@3, AC@5 and MRR are reported too.
3. **Uncertainty:** 95% bootstrap intervals that draw whole experiments, because repetitions succeed or fail together.
4. **Test:** a paired permutation test, which also treats an experiment as one unit. For each experiment the two methods are swapped at random. A p-value below 0.05 counts as a difference. Each question has one test per data set; everything else is description.
5. **Choosing the variant:** the highest MRR on the 25 validation cases. If two are within 0.02 of each other, the simpler one wins, in the order no search, vector, hybrid, agentic. Only the chosen variant runs on the test sets, which also keeps the cost low.
6. **What a user gets counts.** An answer that fell back to the statistics counts as the variant's answer. An abstention counts as wrong, because every case has a fault.
7. **Past incidents** come from RE1-OB development cases only, for RE1-SS too. That is the situation of a team that starts with a new system.
8. **Once.** The test sets are scored one time. An interrupted run may continue, but finished cases are not repeated. If an error in the evaluation itself is found later, both results are published, with the reason.
9. **The default of the API** changes from statistics to the model only if the model is significantly better on both test sets.
10. **Everything is published,** also if our method or the model loses.

### What this plan can and cannot show

If two methods differ in only `k` experiments, always in the same direction, the smallest possible p-value is 2 / 2^k. So they must differ in at least **6 experiments** to get below 0.05. RE1-OB has 10 test experiments, and the statistics were already right in most development and validation experiments. A significant difference on RE1-OB is therefore unlikely even if the model is better, and rule 9 is hard to meet. That is intended: a default that costs money needs strong evidence. "Not significant" must be read as "not shown", never as "equally good".

### How the plan is enforced

`rootcause.evaluation.final` refuses to run if the methods differ from commit `249af70`, if this document or the evaluation code is not committed, or if the result file already exists. It takes the variant from the validation results and offers no option for it.

## 2. Commands

```powershell
uv run python -m rootcause.processing download re1-ss      # 79 MB
uv run python -m rootcause.processing build re1-ss
uv run python -m rootcause.processing check re1-ss

uv run python -m rootcause.evaluation.model --split validation        # shows the cost; --pay runs it
uv run python -m rootcause.evaluation.final re1-ob                    # statistics, free, once
uv run python -m rootcause.evaluation.final re1-ss
uv run python -m rootcause.evaluation.final re1-ob --model            # shows the cost; --pay runs it
uv run python -m rootcause.evaluation.final re1-ss --model
```

## 3. Judging the explanations

Code checks that cited evidence and numbers exist. Whether the evidence really supports a sentence is a judgement, and the dataset has no label for it. So a person judges a random sample:

```powershell
uv run python -m rootcause.evaluation.review make     # writes data/eval/review.csv
uv run python -m rootcause.evaluation.review score    # after the column "verdict" is filled in
```

The table does not say which answers were right, because that would influence the judgement. A second model as the judge would be faster, but nobody would know how often that judge is wrong.

## 4. Results

### Question 1: statistics

Scored once on 2026-12-25 with commit `0d08815`. AC@1 with the onset detected, in brackets the 95% interval. Files: [RE1-OB](../experiments/final-statistics-re1-ob.json), [RE1-SS](../experiments/final-statistics-re1-ss.json).

| Method | RE1-OB test, 50 cases | RE1-SS, 125 cases |
|---|---:|---:|
| **Sustained shift** (ours) | **0.92** (0.76 to 1.00) | **0.97** (0.91 to 1.00) |
| BARO | 0.70 (0.52 to 0.88) | 0.85 (0.75 to 0.93) |
| IQR | 0.70 (0.52 to 0.88) | 0.82 (0.73 to 0.90) |
| Z-score | 0.74 (0.58 to 0.88) | 0.74 (0.62 to 0.86) |
| Static threshold | 0.74 (0.48 to 1.00) | Not used |
| Change point | 0.62 (0.46 to 0.78) | 0.50 (0.35 to 0.66) |
| Isolation Forest | 0.52 (0.30 to 0.74) | 0.62 (0.51 to 0.72) |
| Rolling z-score | 0.24 (0.12 to 0.38) | 0.14 (0.08 to 0.20) |
| Symptom correlation | 0.18 (0.06 to 0.32) | Not used |
| **Planned test: ours against BARO** | p = 0.062, **not shown** | p = 0.002, **better** |

**Answer.** On the new application, our method finds the root cause more often than BARO. On Online Boutique the difference is larger, but there are too few experiments to rule out chance.

| Also measured | RE1-OB test | RE1-SS |
|---|---:|---:|
| Right service in the first 3 (AC@3) | 0.98 | 0.99 |
| Onset: median error | +14 s | +15 s |
| Alarm at threshold 12: precision, recall | 0.96, 0.96 | 0.96, 0.97 |

- **All mistakes are packet loss:** 4 of 50 cases on RE1-OB (all `adservice`), and 4 of 125 on RE1-SS (3 `payment`, 1 `orders`).
- **The alarm is not perfect any more.** On development and validation it raised no false alarm. Here its precision is 0.96.

**A crash before the scoring.** The first two attempts ran out of memory on the development computer, before any score was calculated or shown. The third used one maths thread per process. On 234 ranks of known cases this setting changed nothing. Methods and plan were the same.

### Choosing the model variant

All four variants on the 25 validation cases, once, with `gpt-6-luna`, for $0.093 in total ([file](../experiments/model-gpt-6-luna-validation-20261225-164023.json)).

| Variant | AC@1 | AC@3 | MRR | Cost per case | Median, P95 time |
|---|---:|---:|---:|---:|---:|
| Statistics | 0.80 | 0.80 | 0.850 | $0 | 0.05 s, 0.3 s |
| **Model without past incidents** | **0.96** | 1.00 | **0.980** | $0.0010 | 6.1 s, 9.4 s |
| Model with vector search | 0.92 | 1.00 | 0.960 | $0.0009 | 6.2 s, 7.2 s |
| Model with hybrid search | 0.92 | 1.00 | 0.960 | $0.0009 | 6.3 s, 9.2 s |
| Model that decides when to search | 0.92 | 0.96 | 0.940 | $0.0009 | 6.8 s, 10.6 s |

**Chosen by rule 5:** `llm_no_rag`. Past incidents did not help: the variants differ by a single case.

**Do not read this as "the model is better than the statistics".** The whole gain comes from one experiment, packet loss in `productcatalogservice`: right in 4 of 5 cases instead of 0. The evidence about callers that become slow together was designed *after* seeing exactly these cases, so they are no fair test of it. The packet loss cases in the test sets are.

**The checks:** for the chosen variant, 3 answers broke a rule and were rejected. The model corrected them, and no case fell back to the statistics.

### Question 2: the model

Not run yet. The results above already limit the answer. The statistics are wrong in 1 experiment on RE1-OB and in 2 on RE1-SS, so even a model without any mistake would reach only p = 1.0 and p = 0.5. **This plan can no longer show that the model is better, and by rule 9 the API keeps the statistics as its default.** The run can still show two things: whether the model solves packet loss cases that nobody designed for, and whether it breaks cases that the statistics get right.
