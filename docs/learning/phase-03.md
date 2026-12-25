# Phase 3: dataset processing

## What was built

A command that turns the published archive into 125 identical-looking incidents, with the answers stored somewhere else.

| File (under `backend/src/rootcause/`) | Purpose |
|---|---|
| `ingestion/archives.py` | Downloads an archive and accepts it only if its size and MD5 match |
| `ingestion/re1.py` | Reads cases from the zip one at a time, without extracting it |
| `processing/canonical.py` | Gives every case the same columns, length and start time |
| `processing/splits.py` | Development, validation and test, by (service, fault) pair |
| `processing/build.py` | Writes telemetry and labels to separate folders, with a manifest |
| `processing/leakage.py` | Tries to guess the answer from data that must not contain it |
| `processing/profile.py` | Describes the raw archive (exploratory analysis) |
| `processing/__main__.py` | The four commands below |

```text
data/raw/               archive; the names inside are the labels
data/processed/re1-ob/  telemetry and manifest.json; the only part inference may read
data/eval/re1-ob/       labels.parquet, quality.json, profile.json
data/eval/id_salt       links case IDs to raw names; back it up
```

## Ideas to understand

**The shape of data can carry the answer.** Before looking at any value, the row count separates cpu and mem cases from the rest. So every case becomes 480 rows by 42 metrics, starting at the same invented time.

**The fault must not sit in a predictable place.** In the raw data it is almost always in the middle. Here it starts 180 to 300 seconds in. The position comes from a hash of the case name, so it looks random but never changes between runs.

**HMAC, not a plain hash.** The raw names are public, so anyone could hash all 125 and match them. HMAC mixes in a secret salt, which makes that impossible without the salt.

**Never fill from the future.** A gap takes the last known value, for at most 15 seconds. Filling backwards would show the detector something that had not happened yet. A longer gap stays empty, because an honest gap is better than an invented value.

**Swap at the end.** The build writes to a staging folder and then renames it. If it crashes halfway, the previous version is still complete.

**A check must be able to fail.** The leakage check passes at 0.17, but that means little unless it can catch a leak. One test plants one on purpose and requires the check to notice.

## Run and verify

```powershell
uv sync
uv run python -m rootcause.processing download re1-ob   # 31 MB
uv run python -m rootcause.processing build
uv run python -m rootcause.processing check
uv run python -m rootcause.processing profile           # optional
uv run pytest -m dataset
```

Expected from `build` and `check`:

```text
wrote 125 cases to data\processed\re1-ob, rejected 0
125 files match the manifest
service guessed from innocent data: 0.17 (limit 0.30)
fault type, for information only:   0.67
```

Fault type stays predictable, for the reason given in section 6.3 of the [dataset analysis](../02-dataset-analysis.md). That is why RE1 is judged on the service.

To look at one case:

```powershell
uv run python -c "import pandas as pd, pathlib; p = next(pathlib.Path('data/processed/re1-ob').glob('*.parquet')); print(p.name); print(pd.read_parquet(p).iloc[:5, :5])"
```

## Common errors

| Message | Cause and fix |
|---|---|
| `ChecksumError: expected MD5 ...` | The file is damaged. Delete it from `data/raw` and download again |
| `files do not match the manifest` | A processed file was changed. Run `build` again |
| `No such file ... manifest.json` | `check` was run before `build` |
| Dataset tests are skipped | `data/raw/RE1-OB.zip` is missing |
| All case IDs changed | `data/eval/id_salt` was deleted. Restore it, or treat stored results as belonging to the old IDs |

## Interview discussion

**"How do you know there is no leakage?"** I cannot prove there is none. I removed the channels I found, then trained a model to guess the service from data recorded before the fault. It scores 0.17, and chance is 0.20. The test runs in CI, and another test confirms that it catches a planted leak.

**"Why group the folds by pair?"** Repetitions of one experiment resemble each other. With random folds, a model recognizes the experiment and looks accurate. With grouped folds, it has to generalize.

**"Why Parquet and not PostgreSQL?"** Telemetry is written once and read by column. The files take 8 MB, and the database stays small. PostgreSQL will hold only the path and checksum.

**"What is weak about it?"** Labels are separated by folder, which is a convention. Phase 4 moves them behind a database role that inference cannot use. Also, I explored all of RE1-OB before splitting it, so the clean test is RE1-SS, which I have not opened.

## Assignments

1. **Break it.** In `canonical.py`, change `ffill` to `bfill`. Which test fails, and why does that matter in production?
2. **Add a channel.** Think of one more way the processed files could reveal the answer. Add it to `innocent_features` and run `check`.
3. **Read the quality report.** One case in `data/eval/re1-ob/quality.json` has 4,800 missing values in its window. Find out which metric is empty, and explain why the pipeline should not fill it.
