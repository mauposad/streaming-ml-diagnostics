# B1 — Falling Behind: reproduction, results, and explanation

## Scope and environment

B1 asks why the featurizer's Kafka backlog grows under load, and whether one bounded change fixes it. The work covered a baseline at the documented rate, capacity measurements, profiling, an offline write benchmark, a controlled reproduction of the backlog, one change to how feature rows are persisted, and checks that the new layout preserves feature values and stays readable by training and monitoring.

Machines (results are compared only within the same machine):

| Machine | Used for |
|---|---|
| MacBook Pro, Apple Silicon, macOS, Docker Desktop, Python 3.12 venv | Baseline, capacity tests, cProfile, benchmark, first seeded before/after (Nov 18 and Nov 29) |
| MacBook Pro M4, macOS 26.6.2 | Independent baseline and capacity test (Nov 24) |
| Linux WSL2, 16 vCPU, Docker Engine | Final seeded before/after on merged `main` after the partial-batch fix (Dec 1) |

All commands run from the repository root with the venv active and Docker running.

## Units and measurement windows

- **Units.** Kafka offsets and LAG count **raw messages** on `ticks.raw`, including subscription/heartbeat messages the featurizer skips. The featurizer's timing log counts **feature rows**. The B1 workload `data/challenges/b1_long_ticks.jsonl` is 15,640 raw messages and yields 13,060 feature rows, so 1 feature row ≈ 1.198 raw messages.
- **Arrival rate.** `--rate 500` sleeps after every message, so the actual arrival is lower: ≈400 raw/s on the Macs (15,640 in ~39 s), ≈460 raw/s on WSL2 (~34 s).
- **Sampling.** `scripts/sample_lag.sh` records `CURRENT-OFFSET`, `LOG-END-OFFSET` and `LAG` for `featurizer_group` every 2 s (baseline runs: 5 s); effective spacing is ~3–6 s because `docker compose exec` adds latency. `CURRENT-OFFSET` advances in ~5 s auto-commit steps, which makes LAG look saw-toothed.
- **Replay window:** samples with a numeric LAG while `LOG-END-OFFSET` < 15,640. **Drain:** from the first sample with `LOG-END-OFFSET` = 15,640 to the first sample with LAG = 0 (resolution = sampling interval).
- **Arrival / consume / lag trend:** least-squares slopes of `LOG-END-OFFSET`, `CURRENT-OFFSET` and LAG over the replay window.
- **Write budget per 25-row flush** = 25 × 1.198 ÷ arrival × 1000 ≈ **75 ms at 400 raw/s** (≈65 ms at 460 raw/s). An earlier version of this analysis used 25 ÷ 400 = 62 ms, treating feature rows as raw messages; it was corrected after instructor feedback. The conclusions did not change.

`scripts/analyze_b1.py` recomputes every number below from the saved evidence and writes [`evidence/b1/summary_b1.md`](evidence/b1/summary_b1.md).

## Diagnosis and hypothesis

1. **Baseline (pilot condition).** Empty starting file, documented rate: LAG stayed bounded (peak ≈1.7k raw) and reached 0 within one sample after replay ended, on two Macs. No sustained backlog.
2. **Capacity.** On the Mac, replay at `--rate 0` sent 15,640 messages in 1.32 s (≈11,800 raw/s), so Kafka ingest is not the bottleneck. The featurizer drained a pre-filled topic (13,000 rows) in 5.70 s (≈2,700 raw/s incl. start-up), ≈7× the documented arrival. The M4 gave similar values (3.07 s, 7.47 s).
3. **Profile.** cProfile (13,000 rows, empty start): ~58% in `consumer.poll` (one message per call, includes group-join wait), ~32% in `_append_parquet`, the remainder in parsing/feature math. `_append_parquet` re-reads the whole `features.parquet`, concatenates 25 rows and rewrites the whole file on every flush.
4. **Benchmark.** Offline, on the Mac, the rewrite cost grows linearly with file size: 4.6 ms at 13k rows, 47 ms at 200k, 97 ms at 400k, 188 ms at 800k, 424 ms at 1.6M, 826 ms at 3.2M. Writing only the new 25 rows stays at 0.5–0.7 ms. The rewrite crosses the 75 ms budget at ≈310k rows.

**Hypothesis:** the bottleneck is the full-file rewrite. It is cheap in the pilot because the file starts empty, but once the file passes ≈310k rows each flush exceeds the time available, so LAG grows steadily at the documented rate. **Falsifying observations:** LAG does not grow at the documented rate when the run starts from a large file; or switching to append-only writes, with everything else equal, does not stop the growth.

## Response (one bounded change)

`features/featurizer.py --write_mode append` writes each 25-row flush as its own file `data/processed/features_parts/part-<run_id>-<batch>.parquet` and never re-reads existing data. The default `--write_mode rewrite` is the original behavior, so before and after use the same code with one flag. Batch size, polling, feature computation and Kafka settings are unchanged.

Supporting changes (all marked `[B1]` in the code):

| File | Change |
|---|---|
| `features/featurizer.py` | `--write_mode rewrite|append`; `--timing_csv` per-flush timing log (diagnostic only); flush of the final partial batch when the topic drains (added by a teammate on Dec 1) |
| `features/feature_store.py` | `load_features()` / `load_features_from()`: one reader for both layouts (base file, then part files in write order) |
| `models/train_baseline.py` | reads through `load_features_from`; default `--features data/processed` (directory) so append-mode rows are included |
| `monitoring/drift_report.py` | `--reference/--current` also accept a processed-data directory |
| `scripts/compact_features.py` | compaction: folds part files into `features.parquet`, verifies, archives the parts |
| `scripts/make_b1_seed.py`, `run_b1_trial.sh`, `sample_lag.sh`, `bench_parquet_write.py`, `analyze_b1.py`, `verify_b1_layout.py` | reproduction and measurement tooling |
| `tests/test_b1_feature_store.py` | layout equality, training/monitoring readers, compaction |

## Validation: seeded before/after

Initial condition: `features.parquet` pre-seeded with a fixed 400,000 rows (`scripts/make_b1_seed.py --rows 400000`) to represent a featurizer that has been running for a while; the original code keeps appending to one file indefinitely. The seed repeats the supplied reference feature rows (`data/challenges/b3_reference_features.csv`) with timestamps shifted forward each cycle, so it is deterministic; a 13k-row version is about the same size on disk as real featurizer output (178 KB vs 183 KB). 400k was chosen from the benchmark: clearly above the ≈310k budget crossing, small enough for ~1-minute runs. Every trial is one invocation of `scripts/run_b1_trial.sh` (clean Kafka volume, same seed copied in, sampler, featurizer, replay at `--rate 500`, wait for LAG = 0).

| Trial | Machine | Mode | Arrival (raw/s) | LAG trend in replay window (raw/s) | Peak LAG | Drain after last message | Write per flush, median (p95) | Write share of flush cycle | Throughput rows/s (raw-equiv/s) |
|---|---|---|---|---|---|---|---|---|---|
| before_seed400k | Mac | rewrite | 399 | **+99** | 4,747 | ≤16 s | 94.7 ms (116) | 99.6% | 250 (299) |
| after_seed400k | Mac | append | 403 | **−4** | 1,637 | < 3 s | 3.2 ms (5.1) | 4.5% | 355 (425) |
| final_rewrite | WSL2 | rewrite | 471* | **+356** | 11,967 | ≤99 s | 239.9 ms (363) | 98.9% | 100 (120) |
| final_append | WSL2 | append | 510* | +96† | 2,252 | ≤5 s | 2.2 ms (3.6) | 3.7% | 400 (479) |

\* Slope over 6–7 samples; whole-replay average is ≈460 raw/s. † Six saw-toothed samples; peak LAG, a ≤5 s drain and whole-run throughput at or above arrival show the featurizer kept up.

**Prediction check (Mac).** From the benchmark alone: 96.5 ms rewrite at 400k rows + 0.4 ms other work per flush → capacity ≈309 raw/s against 399 arriving → predicted LAG trend ≈ **+91 raw/s**. Observed **+99 raw/s**; occasional slower live writes (p95 116 ms) explain the gap.

**Does write time grow alongside LAG?** Within one 40 s trial the file grows only 400k → 413k rows (+3%), so per-flush write time stays roughly flat (Mac quarters: 94, 93, 99, 94 ms). LAG grows because each flush is consistently over budget. Write time is set by file size (benchmark), so in a long-running deployment both write time and the rate of LAG growth would keep increasing.

### Feature values, readers and compaction

- **Values preserved.** `tests/test_b1_feature_store.py` builds feature rows with the featurizer's own functions from the B1 workload, saves them with rewrite and with append (including a final partial batch), and checks the two read back frame-equal (values, dtypes, order). On the WSL2 final trials both modes persisted all 13,060 new rows, rewrite kept the first 400,000 rows identical to the seed, and append left the seed file byte-identical (`evidence/b1/notes.md`, "Final verification").
- **Training and monitoring read the new layout.** The same test shows `train_baseline.load_training_data()` and `drift_report.load_table()` return identical data for both layouts, and a logistic regression fitted as in `train_baseline.main()` has identical coefficients. `scripts/verify_b1_layout.py` repeats the reader, training-fit and compaction checks on a real append-mode output directory and records the result in `evidence/b1/layout_check.txt`.
- **Compaction: implemented as a script, scheduling proposed.** `scripts/compact_features.py` snapshots the current part files, writes base + parts to a temporary file, verifies it frame-equal, atomically replaces `features.parquet`, and moves the snapshotted parts to `features_parts_compacted/<timestamp>/`. Parts written during compaction are left for the next run. It is not scheduled automatically; we propose running it periodically (for example hourly, or when part count exceeds a threshold) by cron or the orchestrator.

## Reproduction

~~~bash
# 0. setup (once)
python3.12 -m venv venv && source venv/bin/activate
pip install -r requirements.txt && cp .env.example .env

# 1. baseline: empty starting file, documented rate (pilot condition)
bash scripts/run_b1_trial.sh baseline_empty rewrite none 500 5

# 2. capacity: max producer and featurizer speed (clean state first)
docker compose -f docker/compose.yaml down -v && rm -rf data/processed && docker compose -f docker/compose.yaml up -d broker
time python scripts/replay.py --file data/challenges/b1_long_ticks.jsonl --rate 0
time python features/featurizer.py --max_messages 13000

# 3. profile (clean state + replay --rate 0 first, as in step 2)
python -m cProfile -s cumtime features/featurizer.py --max_messages 13000 > evidence/b1/cprofile_rerun.txt 2>&1

# 4. offline write benchmark (no Kafka)
python scripts/bench_parquet_write.py --sizes 13000,200000,400000,800000,1600000,3200000

# 5. seeded before/after (only --write_mode differs)
python scripts/make_b1_seed.py --rows 400000
bash scripts/run_b1_trial.sh before_seed400k rewrite data/b1_seed/features_seed_400000.parquet 500 2
bash scripts/run_b1_trial.sh after_seed400k  append  data/b1_seed/features_seed_400000.parquet 500 2

# 6. layout checks (run step 7 right after the append trial, while data/processed holds its output)
python -m pytest tests/test_b1_feature_store.py -q
python scripts/verify_b1_layout.py

# 7. recompute tables and figures from evidence
python scripts/analyze_b1.py --plot

# 8. compaction (append mode only)
python scripts/compact_features.py --dir data/processed
~~~

Each trial writes `lag_<label>.csv`, `batches_<label>.csv`, `featurizer_<label>.log` and `replay_<label>.log` to `evidence/b1/`. Re-running a label overwrites its files. Seed files (`data/b1_seed/`) and featurizer output (`data/processed/`) are regenerated locally and are not committed.

## Evidence map

| Claim | Evidence |
|---|---|
| Baseline: no sustained backlog at the documented rate (2 machines) | [`lag_baseline_run1.csv`](evidence/b1/lag_baseline_run1.csv), [`lag_yitong_rate500.csv`](evidence/b1/lag_yitong_rate500.csv), [`summary_b1.md`](evidence/b1/summary_b1.md) |
| Capacity ≫ arrival; Kafka not the bottleneck | [`notes.md`](evidence/b1/notes.md) "Max throughput" |
| Time is in poll and full-file rewrite, not feature math | [`cprofile_baseline_top30.txt`](evidence/b1/cprofile_baseline_top30.txt) |
| Rewrite cost grows with file size; append is flat | [`bench_parquet_write.csv`](evidence/b1/bench_parquet_write.csv), [`figs/b1_write_time_vs_file_size.png`](evidence/b1/figs/b1_write_time_vs_file_size.png) |
| Backlog reproduced, then removed by append-only (Mac) | [`lag_before_seed400k.csv`](evidence/b1/lag_before_seed400k.csv), [`lag_after_seed400k.csv`](evidence/b1/lag_after_seed400k.csv), [`batches_before_seed400k.csv`](evidence/b1/batches_before_seed400k.csv), [`batches_after_seed400k.csv`](evidence/b1/batches_after_seed400k.csv), [`figs/b1_lag_before_after.png`](evidence/b1/figs/b1_lag_before_after.png) |
| Same result on a second machine after the partial-batch fix | [`lag_final_rewrite.csv`](evidence/b1/lag_final_rewrite.csv), [`lag_final_append.csv`](evidence/b1/lag_final_append.csv), `batches_final_*.csv`, [`figs/b1_lag_before_after_both_machines.png`](evidence/b1/figs/b1_lag_before_after_both_machines.png) |
| Write time per flush during live runs | [`figs/b1_per_flush_write_time.png`](evidence/b1/figs/b1_per_flush_write_time.png), `batches_*.csv` (`write_ms`) |
| Feature values preserved; training/monitoring read new layout; compaction | [`tests/test_b1_feature_store.py`](tests/test_b1_feature_store.py), [`layout_check.txt`](evidence/b1/layout_check.txt), [`notes.md`](evidence/b1/notes.md) "Final verification" |
| All numbers, recomputed | [`summary_b1.md`](evidence/b1/summary_b1.md) via `scripts/analyze_b1.py` |

## Tradeoffs, limitations and recommendation

**Costs of the change.** One small file per flush (~520 per run); readers must read a directory (handled by `feature_store.py`) and compaction is needed to keep the file count bounded. A reader running during the moment between compaction's file swap and archiving the parts would briefly see those rows twice. Compaction itself still rewrites everything, but on a schedule rather than every 25 rows.

**Not addressed.** Polling one message per call: not the bottleneck at this rate (≈1% of flush-cycle time in the slow runs) but it limits capacity at higher rates. Horizontal scaling: the workload is one BTC-USD stream with a single key, so it lands in one partition, and the features are stateful (previous midprice, 60 s window); more consumers would not receive data or would split that state.

**Limitations.** The seed is synthetic (repeated reference rows). One trial per condition per machine; no run-to-run variance. Only the 400k seed size was run live; other sizes are benchmark-only, so the predicted ≈310k threshold is not directly tested live. Absolute numbers differ across machines (WSL2 rewrite cost ≈2.5× the Mac's), so the threshold is machine-dependent.

**Recommendation.** Deploy `--write_mode append` with scheduled compaction. Monitor the LAG **trend** over a window rather than single values, per-flush write time (from `--timing_csv`), and the part-file count. Next steps: repeat trials, run a few seed sizes live to confirm the threshold, and revisit batched polling if arrival rates rise.

## AI supervision (B1)

1. **Corrected: write-time budget.** An AI assistant computed the per-flush budget as 25 ÷ 400 msg/s = 62 ms, mixing feature rows with raw Kafka messages. After instructor feedback we recomputed it from the workload (15,640 raw → 13,060 rows): ≈75 ms, threshold ≈310k rows instead of ≈260k. We verified the corrected model against the run: it predicts +91 raw/s LAG growth versus +99 observed. Conclusions unchanged; numbers and figure corrected.
2. **Rejected: slide wording.** An AI-drafted slide described the fix as "batched message reads and chunked parquet writes" with a "memory and crash-loss" tradeoff. We rejected it because only the write path changed (polling and batch size untouched), and replaced it with the measured change and its actual tradeoff (small files, compaction).
3. **Accepted after verification: seeded initial state and append-only change.** AI proposed reproducing the backlog by starting from a large file, and the append-only write. We accepted them only after the benchmark supported the mechanism, the prediction was made before the run, and the before/after differed in one flag; a teammate then repeated the comparison on another machine.
