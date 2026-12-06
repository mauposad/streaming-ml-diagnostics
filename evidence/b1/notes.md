# B1 Falling Behind – evidence notes (owner: Iris)

Machine: MacBook Pro (Apple Silicon), macOS, Docker Desktop, Python 3.12 venv
Branch: b1-throughput

## Baseline smoke test (2026-11-18 ~13:28)
- docker compose up: broker / mlflow / scorer healthy
- replay -> Kafka -> featurizer produced feature rows; model trained
- POST /score -> {"score":1.0,"spike":true}

## Run 1 – documented rate, concurrent (2026-11-18 13:39)
- Clean state: docker compose down -v; rm data/processed/features.parquet; up -d
- Terminals: A featurizer.py | B scripts/sample_lag.sh lag_baseline_run1.csv 5 | C time replay.py --file data/challenges/b1_long_ticks.jsonl --rate 500
- Replay: 15,640 msgs in 39.1s real -> actual arrival ~400 msg/s (not 500; per-message sleep + produce overhead). LOG-END-OFFSET slope between samples ≈410 msg/s (39.1s includes startup).
- LAG bounded and oscillating (max 1,703 at t=31s, 106 at t=37s); reached 0 within one sample (~6s) after LOG-END-OFFSET hit 15,640
- elapsed_s counts from sampler start, not replay start; actual interval ≈6s (5s sleep + docker exec time); 98s→110s gap likely from a Ctrl+C press during sampling (rows after t=55 are post-drain, all LAG=0)
- CURRENT-OFFSET advances in steps (offsets stored, published by auto-commit ~5s), so 5s sampling shows a sawtooth
- File: lag_baseline_run1.csv

## Run 2 – pre-filled topic, then featurizer (2026-11-18 13:47)
- Clean state; replay --rate 0 first; then featurizer; then sampler (2s)
- First sample already LAG=0 -> featurizer drained the full backlog within a few seconds
- Confirmed clean run: features.parquet = 13,050 rows, mtime 13:47
- File: lag_drain_run1.csv (shows LAG 0 throughout; sampler started too late to capture drain)

## Max throughput (2026-11-18 ~14:17, clean state)
- time replay.py --rate 0: 15,640 msgs in 1.32s -> ~11,800 msg/s (Kafka write is not the bottleneck)
- time featurizer.py --max_messages 13000 (pre-filled topic): 5.70s real. 13,000 feature rows ≈ 15,400 raw msgs consumed (non-ticker msgs are filtered) -> ~2,700 raw msg/s incl. startup (conservative)
- Conclusion: documented arrival (~400/s) is ~1/7 of featurizer capacity on this machine -> no sustained backlog

## cProfile (featurizer, 13,000 rows; separate clean run ~14:18; see cprofile_baseline_top30.txt)
- run_featurizer total ~5.5s
- consumer.poll: 3.17s (~58%), 15,570 calls, one message per poll (also includes group-join wait at startup)
- _append_parquet: 1.75s (~32%), 520 calls; read_parquet 0.58s + to_parquet 0.98s (re-reads and rewrites the whole file every 25 rows)
- parse/compute/produce: small (not in top 30)

## Open questions / next
- Teammates run the documented rate (Test A) + max speeds (Test B) on their machines. If one shows growing LAG at rate 500, run the official before/after there (same machine for both).
- Otherwise calibrate one fixed rate > ~2.7k msg/s on this Mac and document it (limitation: each run only ~4–5s long, few lag samples).
- Asked instructor in checkpoint whether calibrating a higher rate is the intended approach.
- Test whether per-batch parquet cost grows with file size (per-batch timing).
- Start sampler BEFORE featurizer in drain runs (Run 2 sampler started too late).

---
# Phase 2 (2026-11-29): reproduce backlog + test write time vs lag (instructor feedback)

Instructor feedback on checkpoint: "For B1, test whether write time grows alongside lag."

## Design
- Initial condition: features.parquet pre-seeded with a fixed 400,000 rows (scripts/make_b1_seed.py,
  deterministic; reference features repeated with shifted timestamps) to emulate a featurizer that has
  been running for a while (the original code keeps appending to the same file). Same seed for before/after.
- Rate: documented --rate 500 (actual ≈400 msg/s, replay real 39.3s / 39.1s). Sampling every 2s.
- One script runs every trial identically: scripts/run_b1_trial.sh (down -v, copy seed, sampler, featurizer, replay, wait drain).
- Only difference between before/after: featurizer --write_mode rewrite (original) vs append (change).
- Diagnostic instrumentation: featurizer --timing_csv logs per-flush write_ms / batch_ms / total_rows.

## Offline benchmark (scripts/bench_parquet_write.py -> bench_parquet_write.csv), same Mac
- rewrite (re-read + rewrite whole file) per flush: 13k rows 4.6 ms | 200k 47 ms | 400k 97 ms | 800k 188 ms | 1.6M 424 ms | 3.2M 826 ms (≈ linear, ~0.25 ms per 1k rows)
- append-only (write 25 new rows): 0.5–0.7 ms at every size
- Time budget per 25-row batch at ~400 msg/s ≈ 62 ms -> original write exceeds budget beyond ~260k rows
- Explains Run 1: starting from an empty file, write ≈ 5 ms << 62 ms, so no backlog.

## Live trials (seed 400k, rate 500)
| | before (rewrite) | after (append) |
|---|---|---|
| median write per flush | 94.7 ms (p90 107) | 3.2 ms (p90 4.8) |
| write share of batch time | 99.6% | 4.5% (rest is waiting for arrivals) |
| featurizer throughput | 250 feature rows/s (≈300 raw msg/s), below arrival | 355 rows/s = arrival rate (keeps up) |
| LAG trend during replay (linear fit) | +99 msg/s (growing) | ≈0 msg/s (bounded) |
| max LAG | 4,747 | 1,637 (sawtooth from ~5s auto-commit) |
| LAG = 0 after LOG-END reached 15,640 | 16 s later | immediately (next sample) |
- Prediction from benchmark: capacity ≈ 25 rows / ~0.1 s ≈ 250 rows/s ≈ 300 raw/s vs 400 arrival -> lag +~100 msg/s. Observed +99 msg/s.
- Within a 40s run the file grows only 400k -> 413k (+3%), so per-flush write time stays ~flat (≈94–99 ms by quarter).
  Write time is set by file size; growth over time is shown by the benchmark across sizes, not within one short run.
- Figures: figs/b1_lag_before_after.png, figs/b1_write_time_vs_file_size.png, figs/b1_per_flush_write_time.png
- Raw: lag_*_seed400k.csv, batches_*_seed400k.csv, featurizer_*_seed400k.log, replay_*_seed400k.log

## Tradeoffs / limitations of append mode
- Many small part files (520 per run) in data/processed/features_parts/; readers (train_baseline.py, drift report)
  must read the seed file + the parts directory; needs periodic compaction.
- Parts and the seed file are separate; no single file to inspect.
- Seed is synthetic (repeated reference rows), one machine (Apple Silicon Mac); single trial per condition.
- Poll is still one message at a time; not the bottleneck at this rate, but would matter at higher rates.
- Horizontal scaling not attempted: single BTC-USD stream with stateful features (previous midprice, 60s window).

---
# Final verification on merged main (2026-12-01)

Re-ran both trials on a fresh archive of merged `main` (`bdaf6e2`) to confirm the B1 fix after the
partial-batch flush fix. Same procedure as Phase 2: `scripts/run_b1_trial.sh`, 400k-row seed,
`--rate 500`, 2 s lag sampling. Only difference: `--write_mode rewrite` vs `append`.

Machine: Linux (WSL2, 16 vCPU), Docker Engine. Different machine from Phase 2, so absolute times are
not comparable to the Mac numbers above; compare rewrite vs append within this section only.

| | final_rewrite (original) | final_append (fix) |
|---|---|---|
| replay wall time | 34.1 s | 33.8 s |
| flushes | 523 | 523 |
| median write per flush | 239.9 ms | 2.2 ms |
| p95 write per flush | 372.2 ms | 3.6 ms |
| max write per flush | 1,401 ms | 24.0 ms |
| total write time | 135.9 s | 1.3 s |
| peak sampled LAG | 11,967 | 2,252 |
| LAG = 0 after replay finished | ~108 s | ~6 s |
| final total_rows / LOG-END / final LAG | 413,060 / 15,640 / 0 | 413,060 / 15,640 / 0 |

Correctness checks (both modes): all 13,060 fresh feature rows persisted, including the final partial
batch (13,060 is not a multiple of 25), and frame-equal to an independent append-mode reference run.
Rewrite mode also kept the first 400,000 rows identical to the seed; append mode left the seed file
byte-identical and wrote the new rows to `features_parts/`.

- Raw: lag_final_*.csv, batches_final_*.csv, featurizer_final_*.log, replay_final_*.log
- The featurizer logs stop printing at 12,675 rows because stdout was cut off when the trial stopped
  the process; the timing CSVs and the parquet output record all 13,060 rows.

---
# Corrections and additions after presentation feedback (2026-12-05)

## Budget: raw messages vs feature rows (correction)
- Earlier notes used a 62 ms budget per 25-row flush (25 / 400 msg/s). That mixed units: Kafka offsets and the
  ~400/s arrival count RAW messages; flushes count FEATURE ROWS. The workload is 15,640 raw -> 13,060 rows
  (1 row ≈ 1.198 raw), so 25 rows arrive every ≈30 raw messages.
- Corrected budget ≈ 75 ms at ~400 raw/s (Mac) and ≈ 65 ms at ~460 raw/s (WSL2).
- Corrected benchmark crossing ≈ 310k rows (was "~260k").
- Corrected prediction (Mac, benchmark only): 96.5 ms rewrite + 0.4 ms other -> ≈309 raw/s capacity vs 399 arriving
  -> ≈ +91 raw/s LAG trend; observed +99 raw/s. (The earlier "+100 predicted" used the mixed units.)
- Conclusions unchanged: the 400k seed is well above the threshold; append-only removes the growth.
- figs/b1_write_time_vs_file_size.png regenerated with the corrected budget line.

## Reproducibility
- All numbers recomputed from evidence by scripts/analyze_b1.py -> summary_b1.md (windows and units defined there
  and in B1_README.md). New figure: figs/b1_lag_before_after_both_machines.png (Mac and WSL2 side by side).
- scripts/run_b1_trial.sh accepts seed "none" so the empty-start baseline uses the same script.

## Readers and compaction (added)
- features/feature_store.py: one reader for both layouts; train_baseline.py (default --features data/processed)
  and drift_report.py (directory input) use it.
- scripts/compact_features.py: compaction implemented (snapshot parts -> write+verify -> atomic replace -> archive parts);
  scheduling is proposed, not automated.
- tests/test_b1_feature_store.py: rewrite vs append frame-equal (incl. partial batch), training/monitoring readers,
  identical model coefficients, compaction. scripts/verify_b1_layout.py -> layout_check.txt on real append output.
