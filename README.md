# 94-879 Track B Starter Kit

A trimmed-down, portable pipeline (Kafka -> features -> model -> MLflow ->
Evidently) for running and diagnosing a real streaming ML system locally.

No live Coinbase connection is required. `data/sample/sample_ticks.jsonl`
is a recorded 782-message slice of BTC-USD ticker data; `scripts/replay.py`
publishes it into Kafka to stand in for the live feed.

## Final submission guide

This project extends the supplied starter kit to investigate B1 backlog,
B2 false health signals, and B3 input drift. Start with the
[final technical memo](https://docs.google.com/document/d/1n9Fx52mPnUd5HJ2pa9z4aQZ7huqzCYrgVIBcjcQFL1M/edit?tab=t.8p6wcp6cj8c6)
for the combined conclusions, deployment recommendations, and two consequential
AI-assistance examples with human verification (Section 5).

### Results, reproduction, and saved evidence

| Challenge | Findings and operating recommendation | Reproduction and evidence |
|---|---|---|
| B1: Falling Behind | [B1 operating recommendation](reports/b1_operating_recommendation.md) | [Final runbook](https://github.com/mauposad/streaming-ml-diagnostics/blob/cebdc2005a0a2e3de395c4c1418669dfe7bb054b/B1_README.md), [timing/lag summary](https://github.com/mauposad/streaming-ml-diagnostics/blob/cebdc2005a0a2e3de395c4c1418669dfe7bb054b/evidence/b1/summary_b1.md), and [saved reader/compaction check](https://github.com/mauposad/streaming-ml-diagnostics/blob/cebdc2005a0a2e3de395c4c1418669dfe7bb054b/evidence/b1/layout_check.txt). |
| B2: Green but Broken | [B2 operating recommendation](reports/b2_operating_recommendation.md) | [Fault/repair/readiness runbook](B2_README.md) and [archived baseline, fault, and recovery records](evidence/b2/). |
| B3: Healthy but Wrong? | [Teammate's final findings and conditional recommendation](https://github.com/mauposad/streaming-ml-diagnostics/blob/c33cd1ec96b89a875d95ecbf492b11ce6fb0de2b/reports/b3_drift_findings.md) | The findings link the explicit reference/current inputs, [monitoring output](https://github.com/mauposad/streaming-ml-diagnostics/blob/c33cd1ec96b89a875d95ecbf492b11ce6fb0de2b/reports/drift_report.html), threshold comparison, and reproduction steps. |

### Supplemental submission verification

The final submission ZIP includes a `validation/` folder alongside `project/`.
The same supplemental records are also available in this repository's
[validation folder](validation/), including the [B3 verification script](validation/verify_b3_artifact.py),
[B2 service-check results](validation/b2_service_verification.json), and
[653-row B3 paired scores](validation/b3_paired_scores.csv).
These checks were recorded during packaging on December 6, 2026; they supplement
the original experiments in `evidence/` and do not represent new Docker trials.
See the [validation guide](validation/README.md) for file descriptions and scope.

From the repository root, use a separate Python 3.12 environment:

```bash
python3.12 -m venv .venv-validation
source .venv-validation/bin/activate
python -m pip install -r validation/requirements-verified.txt
python validation/verify_b3_artifact.py --out /tmp/trackb-validation
```

The B2 check runs with `python validation/verify_b2_service.py`. It writes
`validation/b2_service_verification.json`; preserve the saved record or use a
disposable checkout before rerunning it. The validation scripts support both
the repository layout and the ZIP's `project/` layout. This sync only adds
supplemental files and documentation; the submitted ZIP remains unchanged.
Preserve `models/artifacts/model.pkl` before running the Quickstart training
step, which replaces the model required for the saved B3 comparison.

### Versions and starter boundary

The submitted ZIP's `project/` snapshot is integrated main commit
`cfeb7555fa5fbca5db12a5f09eb99f88b2261587`, including B1/B2/B3 and the supplied
model. The links below identify the historical source for each experiment;
`validation/` records the supplemental checks against that integrated snapshot.

| Component | Reproducible source |
|---|---|
| Unmodified starter | [`e4ec31d`](https://github.com/mauposad/streaming-ml-diagnostics/tree/e4ec31d206908a2c69db55dab9cc34d5fc80335e). |
| B1 final implementation and measurements | `b1-final`, commit [`cebdc200`](https://github.com/mauposad/streaming-ml-diagnostics/tree/cebdc2005a0a2e3de395c4c1418669dfe7bb054b). Includes the directory reader, layout checks, and compaction script. |
| B2 implementation and archived experiments | Included in `main`; experiment source pinned at [`fa2c214`](https://github.com/mauposad/streaming-ml-diagnostics/tree/fa2c2143246bb86374a0a17e5703934d134f8e8c). The two B1/B2 operating reports are also available in `main`. |
| B3 final findings and diagnostic experiment | `b3/conditional-drift-findings`, commit [`c33cd1e`](https://github.com/mauposad/streaming-ml-diagnostics/tree/c33cd1ec96b89a875d95ecbf492b11ce6fb0de2b). |

For an exact rerun, use a separate checkout of the corresponding commit, follow
its setup/runbook, and retain the original model artifact where score comparisons
require it. Compare that revision against the starter commit to identify team
changes. The setup below establishes the baseline; the challenge runbooks define
the controlled experiments and expected outputs. B1's trial runner resets Kafka
volumes and processed data, so use an isolated test environment and new run labels
to preserve archived evidence.

B1 compaction is implemented; automatic scheduling remains proposed, and
compaction requires coordinated access. B2 readiness detection is implemented;
traffic withholding and resumption are recommended operator procedures, not an
automatic traffic gate. B3's final interpretation is maintained in the linked
teammate-authored report.

## Prerequisites

- **Python 3.11 or 3.12.** Newer Pythons (3.13/3.14) don't have prebuilt
  wheels for the pinned data-science packages this kit depends on, which
  triggers a source build that fails. Check with `python3 --version`
  (macOS/Linux) or `python --version` (Windows); if you have a newer
  default, install 3.12 and point the venv creation command at it
  explicitly (e.g. `python3.12 -m venv venv`).
- Docker Desktop (Mac/Windows) or Docker Engine (Linux), installed and
  **running** before you run any command below. On Windows, start Docker
  Desktop first and wait for it to fully launch.

### Creating and activating the virtual environment

macOS / Linux:
```bash
python3 -m venv venv
source venv/bin/activate
```

Windows (PowerShell):
```powershell
python -m venv venv
venv\Scripts\Activate.ps1
```

Windows (Command Prompt):
```cmd
python -m venv venv
venv\Scripts\activate.bat
```

The rest of this README uses macOS/Linux-style commands (bash) but every
command is written on a single line, so it should paste directly into
PowerShell or Command Prompt too. The one exception is JSON quoting in the
`curl -d` command in the Smoke test section below. See the note there if
you're using Command Prompt specifically.

## What's here (and what isn't)

| Kept | Cut |
|---|---|
| Kafka producer/consumer flow (replay -> featurizer) | Live Coinbase WebSocket ingestion |
| `features/featurizer.py` (windowed features) | EDA notebooks |
| One baseline + one small model, logged to MLflow | Full train/val/test model comparison suite |
| A minimal Flask scoring service | PDF report generation |
| One Evidently drift/quality report | Model card / GenAI appendix docs |
| Docker Compose (Kafka, MLflow, scorer) with healthchecks | n/a |

## Quickstart

```bash
cp .env.example .env
pip install -r requirements.txt

# 1. Start the stack
docker compose -f docker/compose.yaml up -d --build

# 2. Replay sample market data into Kafka
python scripts/replay.py --rate 20

# 3. Compute features (run for a bit, then Ctrl+C, or use --max_messages)
python features/featurizer.py --max_messages 400

# 4. Train the baseline + logistic regression model (logs to MLflow)
python models/train_baseline.py

# 5. Restart the scorer so it loads the newly trained model from the mounted directory
docker compose -f docker/compose.yaml restart scorer

# 6. Generate the B3 reference/current drift/quality report
python monitoring/drift_report.py --reference data/challenges/b3_reference_features.csv --current data/challenges/b3_current_features.csv
```

## Smoke test

Run this sequence after the quickstart to confirm the stack is
actually working: five checks, one command block, no custom test script.
Each command's expected output is noted as a comment.

```bash
# 1. Containers running
docker compose -f docker/compose.yaml ps
# Expect: broker, mlflow, scorer all "running (healthy)"

# 2. Kafka reachable
docker compose -f docker/compose.yaml exec broker /opt/kafka/bin/kafka-broker-api-versions.sh --bootstrap-server localhost:9092
# Expect: broker version info printed, no connection error

# 3. Sample event flow works (replay -> Kafka -> features)
python scripts/replay.py --rate 50
python features/featurizer.py --max_messages 50
# Expect: replay prints "sent 782 messages total to topic 'ticks.raw'";
# featurizer prints "produced 50 feature rows" and exits

# 4. MLflow reachable
curl -sf http://localhost:5001 > /dev/null && echo "MLflow OK"
# Expect: "MLflow OK"

# 5. Scoring service responds (run models/train_baseline.py first if you
# haven't yet -- the scorer needs a model artifact to give a real score)
curl -sf http://localhost:8000/health
curl -s -X POST http://localhost:8000/score -H "Content-Type: application/json" -d "{\"midprice_returns\":0.001,\"spread_normalized\":0.0002,\"order_book_imbalance\":0.1,\"trade_intensity\":12}"
# Expect: {"model_loaded": true, "status": "ok"} then a JSON score
```

> **Windows PowerShell:** `> /dev/null` and `&&` don't work the same way
> on Windows. Use these instead for steps 4 and 5:
> ```powershell
> # 4. MLflow reachable
> curl.exe -sf http://localhost:5001 > $null; if ($LASTEXITCODE -eq 0) { Write-Host "MLflow OK" } else { Write-Host "MLflow NOT OK" }
>
> # 5. Scoring service responds
> curl.exe -sf http://localhost:8000/health
> Invoke-RestMethod -Method Post -Uri http://localhost:8000/score -ContentType "application/json" -Body '{"midprice_returns":0.001,"spread_normalized":0.0002,"order_book_imbalance":0.1,"trade_intensity":12}'
> ```
> If `/health` shows `model_loaded: false`, restart the scorer:
> `docker compose -f docker/compose.yaml restart scorer` (make sure
> `models/train_baseline.py` has been run first, so the artifact exists).

> **Windows Command Prompt note:** the `-d` payload above uses
> double-quotes with escaped inner quotes so it works in `cmd.exe`, where
> single quotes aren't treated as a string delimiter. If you're in
> PowerShell or a Mac/Linux terminal, both single- and double-quoted
> versions work fine.

> **Note:** the first time you run step 2 or 3 against a brand-new topic,
> you may see one `UNKNOWN_TOPIC_OR_PART` message before things settle --
> that's Kafka creating the topic on first write, not a real failure.

`scripts/kafka_consume_check.py` is also available standalone if you want a
scripted pass/fail check on a topic, but it's optional -- the sequence
above is the one to run first.


## Track B challenge support

The controlled files used by Challenges B1-B3 are documented in
`CHALLENGE_SUPPORT.md`. In particular, B1 uses an extended monotonic-timestamp
workload rather than `--loop`, B2 uses a one-fault Compose override, and B3 uses
explicit reference/current datasets.

For B3, the input CSVs, monitoring output, and rule for counting changed decisions are linked in the [B3 supporting evidence](reports/b3_drift_findings.md#supporting-evidence).
Team write-ups with reproduction steps and evidence maps: `B1_README.md`
(Falling Behind), `B2_README.md` (Green but Broken), `reports/b3_drift_findings.md`
(Healthy but Wrong?).

## Services

| Service | URL | Notes |
|---|---|---|
| Kafka | `localhost:9092` | KRaft mode, no Zookeeper |
| MLflow | http://localhost:5001 | SQLite backend |
| Scorer | http://localhost:8000 | `GET /health`, `GET /ready`, `POST /score` |

## Repository layout

```
docker/          compose.yaml, Dockerfile.scorer
scripts/         replay.py, kafka_consume_check.py
features/        featurizer.py (shared by live + replay)
models/          train_baseline.py, artifacts/ (created at train time)
scoring/         score_service.py
monitoring/      drift_report.py
data/sample/     sample_ticks.jsonl (recorded, replayable)
data/challenges/ B1 extended workload + B3 reference/current data
CHALLENGE_SUPPORT.md  commands for the three Track B challenge conditions
```

## Acknowledgments

This starter kit is based on a foundation submission by Matt Yarkunas
(94-879, prior semester), used with his permission.
