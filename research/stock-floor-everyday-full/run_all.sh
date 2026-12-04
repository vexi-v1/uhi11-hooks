#!/bin/sh
# Fork every PREREG day. Processes per token follow the PREREG time-budget priority (SPCX, NVDA, QQQ):
# 7 SPCX, 5 NVDA, 3 QQQ on ports 18750-18764; each process takes every n-th remaining day of its token, newest first.
# Days that already have an evidence file in <out dir> are skipped, so the script resumes a stopped run.
# Needs CHAINSTACK_RPC_4663 (or UHI_4663_RPC_VAR) and FOUNDRY_OUT with the build (see README). Run from the repo root.
# Usage: research/stock-floor-everyday-full/run_all.sh <out dir> <log dir> ["SPCX:7 NVDA:5 QQQ:3"] [first port]
# The optional third argument sets the processes per token, the fourth the first port (default 18750); every port
# used must be in 18750-18769. Two invocations on disjoint ports may run at once on different tokens.
set -eu
D=research/stock-floor-everyday-full
OUT=$1
LOG=$2
SPECS=${3:-"SPCX:7 NVDA:5 QQQ:3"}
mkdir -p "$LOG"
port=${4:-18750}
for spec in $SPECS; do
  tok=${spec%%:*}
  n=${spec##*:}
  k=0
  while [ $k -lt $n ]; do
    UHI_FULL_ANVIL_PORT=$port python3 $D/run_full.py fork --token $tok --out "$OUT" --shard $k/$n --no-build \
      >> "$LOG/$tok-$k-$n.log" 2>&1 &
    port=$((port + 1))
    k=$((k + 1))
  done
done
wait
