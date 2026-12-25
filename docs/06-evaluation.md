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

None yet.
