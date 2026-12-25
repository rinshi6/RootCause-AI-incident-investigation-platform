# Phase 10: evaluation

## What was built

A way to answer "is it better?" that is hard to fool, also by ourselves.

| File (under `backend/src/rootcause/`) | Purpose |
|---|---|
| `evaluation/final.py` | Scores the test cases once, and refuses if the plan was broken |
| `evaluation/model.py` | Compares the variants, with a budget and stored outcomes |
| `evaluation/scoring.py` | AC@k, MRR, intervals and the permutation test |
| `evaluation/review.py` | A table in which a person judges the model's explanations |
| `processing/systems.py` | What differs between the two applications: services and data stores |
| `incidents/topology.py` | Who calls whom, now also for Sock Shop |

The plan and the results are in [Final evaluation](../06-evaluation.md). The plan was written first.

```mermaid
flowchart LR
  P[Write and commit the plan] --> V[4 variants on 25 validation cases]
  V --> C[A fixed rule chooses one]
  C --> T1[50 test cases, Online Boutique]
  C --> T2[125 cases, Sock Shop]
  S[Statistics] --> T1
  S --> T2
  T1 --> R[Publish, whatever it says]
  T2 --> R
```

## Ideas to understand

**Development, validation, test.** You design on development cases, choose on validation cases and measure on test cases. Each look at a set makes it a little less honest, because you react to what you see. Test cases are therefore used once.

**Writing the plan first (pre-registration).** With 9 methods, 5 variants, 4 measures and 2 data sets, there are hundreds of comparisons. About one in twenty has p < 0.05 by luck. If you pick the comparison afterwards, you will find something. So the plan names one comparison per question in advance.

**Rules that code enforces.** `final.py` compares the detectors and prompts with the commit named in the plan. A changed prompt stops the run. This helps against forgetting, not against someone who wants to cheat.

**The unit is the experiment, not the case.** Five recordings of "carts loses packets" mostly succeed or fail together. Counting them as five independent proofs would make the intervals too narrow and the p-values too small.

**The permutation test.** Suppose two methods are equally good. Then it would not matter if we swapped their results within an experiment. The test goes through all possible swaps and counts how many give a difference at least as large as the real one. That share is the p-value. It assumes nothing about distributions and needs about ten lines.

**A ceiling can make a question unanswerable.** The statistics turned out to be wrong in only 1 and 2 experiments of the test sets. Even a perfect model cannot be significantly better there. This could have been noticed earlier: a benchmark must be hard enough for the question.

**A small test has limits.** To get p < 0.05, two methods must differ in at least 6 experiments. "Not significant" means "we could not show it", not "they are equal".

**An external test set.** Sock Shop is another application, with other services and other names. A method that has only learned the habits of Online Boutique fails here.

**Paid work must survive an interruption.** Each finished investigation is saved immediately. Its key contains the code, the prompts, the model and the cost limit. The same command continues where it stopped, and changed code never uses old answers.

**What code cannot judge.** The verifier proves that cited evidence and numbers exist. Whether they support the sentence is a judgement, so a person makes it, without seeing which answers were right.

## Run and verify

Free:

```powershell
uv run python -m rootcause.processing download re1-ss
uv run python -m rootcause.processing build re1-ss
uv run python -m rootcause.processing check re1-ss
uv run python -m rootcause.evaluation                       # development and validation, a few minutes
uv run pytest -q backend/tests/unit/test_scoring.py backend/tests/unit/test_model_evaluation.py
```

`check` should print `service guessed from innocent data: 0.16 (limit 0.30)`.

Free, but **only once**. The result file blocks a second run:

```powershell
uv run python -m rootcause.evaluation.final re1-ob
uv run python -m rootcause.evaluation.final re1-ss
```

Paid. Without `--pay` these only show the highest possible cost:

```powershell
uv run python -m rootcause.evaluation.model --split validation
uv run python -m rootcause.evaluation.final re1-ob --model
uv run python -m rootcause.evaluation.final re1-ss --model
```

## Common errors

| Message | Cause and fix |
|---|---|
| `commit the plan and the evaluation code first` | There are uncommitted changes in `backend`, `uv.lock` or the plan |
| `the methods changed after the plan was made` | A file in `anomaly`, `investigation`, `llm` or `retrieval` differs from the frozen commit. A new method needs a new plan and new test cases |
| `exists: this set was already scored` | Working as intended. Do not delete the file to try again |
| `compare all variants on all validation cases first` | The model run on the test cases needs the choice from validation |
| `... investigations are missing` | The budget is used up or OpenAI could not be reached. Run the same command again; finished cases are kept |

| `MemoryError`, `BrokenProcessPool`, or other programs crash | Too little free memory. Close programs. Each process needs about 150 MB since `OPENBLAS_NUM_THREADS=1` is set; before that it was 900 MB |

## Known limits

- The test cases of Online Boutique were part of a first check in Phase 1, before the split was made. Sock Shop is the cleaner result.
- Both applications are demos with injected faults, one at a time. Real incidents are messier.
- Every case contains a fault. How often the system raises a false alarm is measured on the normal part of the recordings only.
- The model may know both applications, because they are public. That can make it look better than it would on private systems.

## What came out

| Right service first | Statistics | Model | BARO |
|---|---:|---:|---:|
| Online Boutique, 50 test cases | 0.92 | 0.90 | 0.70 |
| Sock Shop, 125 cases | 0.94 | 0.90 | 0.85 |

The statistics and the model may stay silent, and a silent case counts as wrong. BARO always answers. If the statistics must answer too, they reach 0.92 and 0.97.

**The most useful lesson:** on validation the model looked much better, 0.96 against 0.80. On new cases the lead was gone. Without the test sets, we would have published the wrong conclusion.

## Interview discussion

**"So was the model a waste?"** No. The measurement is the result: I can say what it costs, where it fails and why the default is the cheaper method. The model still writes explanations with checked references. I would rather show a negative result that holds than a positive one that does not.

**"How do you know the model is better than plain statistics?"** I describe the design before any number: same cases, same evidence, one planned comparison, an outside baseline (BARO) and a second application. Then I give the result with its interval, also if the model did not win.

**"Why not McNemar's test?"** I used it at first. It treats every case as independent, but five repetitions of one experiment are not. The permutation test over experiments fixes that.

**"Why does your test set run only once?"** Because each run followed by a change turns it into a validation set. The command refuses a second run, and the refusal is tested.

**"Would you use a model as the judge?"** Only after comparing it with human judgements on the same sample. Otherwise I would replace one unknown error rate with another.

**"What would you change with more money?"** More experiments, not more repetitions. Ten more recordings of the same fault add little. Ten new combinations of service and fault add a lot.

## Assignments

1. **Fool yourself on purpose.** Draw 40 random "methods" that guess a service, and compare each with a random baseline on the validation cases. How many have p < 0.05? What does that say about picking the best of 9 methods?
2. **Measure the power.** Assume the model is right in 95% of experiments and the statistics in 80%. Simulate 10, 25 and 50 experiments. How often does the permutation test find the difference?
3. **Judge the explanations.** After the paid runs, use `rootcause.evaluation.review`. Ask a second person to judge the same table without seeing yours, and count how often you agree.
