#!/bin/bash
# scripts/run_b1_trial.sh  [B1]
# One controlled B1 trial with identical starting conditions every time:
#   clean Kafka (down -v) -> copy the same seed parquet -> start lag sampler ->
#   start featurizer -> replay b1_long_ticks at a fixed rate -> wait for drain.
#
# Usage:  bash scripts/run_b1_trial.sh <label> <write_mode> <seed_parquet> [rate] [sample_s]
#   e.g.  bash scripts/run_b1_trial.sh before_seed800k rewrite data/b1_seed/features_seed_800000.parquet 500 2
#         bash scripts/run_b1_trial.sh after_seed800k  append  data/b1_seed/features_seed_800000.parquet 500 2
#         bash scripts/run_b1_trial.sh baseline_empty  rewrite none 500 2      # empty starting file (pilot condition)
# Outputs (evidence/b1/): lag_<label>.csv, batches_<label>.csv, featurizer_<label>.log, replay_<label>.log
set -u
LABEL=$1; MODE=$2; SEED=$3; RATE=${4:-500}; INT=${5:-2}
DC="docker compose -f docker/compose.yaml"
EV=evidence/b1; mkdir -p "$EV"
[ "$SEED" = "none" ] || [ -f "$SEED" ] || { echo "seed file $SEED not found (use 'none' for an empty start)"; exit 1; }

echo "[trial] $LABEL: mode=$MODE seed=$SEED rate=$RATE"
$DC down -v >/dev/null 2>&1
$DC up -d broker >/dev/null 2>&1
echo -n "[trial] waiting for broker healthy"
until [ "$(docker inspect -f '{{.State.Health.Status}}' broker 2>/dev/null)" = "healthy" ]; do echo -n "."; sleep 2; done; echo

rm -rf data/processed && mkdir -p data/processed
[ "$SEED" = "none" ] || cp "$SEED" data/processed/features.parquet

bash scripts/sample_lag.sh "$EV/lag_${LABEL}.csv" "$INT" > /dev/null 2>&1 &
SAMPLER=$!
python features/featurizer.py --write_mode "$MODE" --timing_csv "$EV/batches_${LABEL}.csv" > "$EV/featurizer_${LABEL}.log" 2>&1 &
FEAT=$!
sleep 5

START=$(date +%s)
{ time python scripts/replay.py --file data/challenges/b1_long_ticks.jsonl --rate "$RATE" ; } > "$EV/replay_${LABEL}.log" 2>&1
echo "[trial] replay finished after $(( $(date +%s) - START ))s; waiting for LAG to reach 0 (max 15 min)"

ZEROS=0; WAITED=0
while [ $ZEROS -lt 2 ] && [ $WAITED -lt 900 ]; do
  sleep "$INT"; WAITED=$((WAITED + INT))
  LAST=$(tail -n 1 "$EV/lag_${LABEL}.csv" | cut -d, -f5)
  [ "$LAST" = "0" ] && ZEROS=$((ZEROS + 1)) || ZEROS=0
  echo "  t+${WAITED}s after replay: LAG=$LAST"
done

kill -INT $FEAT 2>/dev/null; sleep 2; kill $FEAT 2>/dev/null
kill $SAMPLER 2>/dev/null; pkill -f "sample_lag.sh $EV/lag_${LABEL}.csv" 2>/dev/null
echo "[trial] done. Max LAG: $(cut -d, -f5 "$EV/lag_${LABEL}.csv" | tail -n +2 | sort -n | tail -1)"
echo "[trial] files: $EV/lag_${LABEL}.csv  $EV/batches_${LABEL}.csv  $EV/featurizer_${LABEL}.log  $EV/replay_${LABEL}.log"
