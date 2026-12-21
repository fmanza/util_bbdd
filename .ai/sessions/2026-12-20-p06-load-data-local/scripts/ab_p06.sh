#!/usr/bin/env bash
# A/B alterno del spike B-5: 2 tandas × 3 rondas × 3 variantes, 1M filas. Necesita BENCH_ENV (exporta las URLs).
set -u
source "$BENCH_ENV"
cd "$(git rev-parse --show-toplevel)"
S=.ai/sessions/2026-12-20-p06-load-data-local
OUT=$S/results/ab_p06_1m.jsonl
: > "$OUT"
for tanda in 1 2; do
  for ronda in 1 2 3; do
    for v in connector load_local load_local_1lote; do
      venv/Scripts/python $S/scripts/bench_p06.py $v 1000000 2>/dev/null | tail -1 \
        | sed "s/^{/{\"tanda\": $tanda, \"ronda\": $ronda, /" >> "$OUT"
    done
  done
done
