#!/usr/bin/env bash
# Runs the 14 knock-out days with each method (committed, real, realLp), 2 processes at a time (the archive endpoints rate-limit).
# Needs tickmap.py and lpevents.py caches for the real methods, CHAINSTACK_RPC_4663 and CHAINSTACK_RPC_1 in the environment (never printed) and BUILD = forge output dir.
set -u
cd "$(dirname "$0")"
BUILD=${BUILD:?set BUILD to the forge output directory}
S="SPCX:2026-08-04 SPCX:2026-08-07 SPCX:2026-08-12 SPCX:2026-09-03 SPCX:2026-10-02 SPCX:2026-10-05 SPCX:2026-10-20 SPCX:2026-11-23 NVDA:2026-11-23"
E="2026-09-11 2026-09-18 2026-10-29 2026-10-31 2026-11-04"
OUT=${OUT:-evidence}
METHODS=${METHODS:-"committed real realLp"}
for M in $METHODS; do
  python3 run_stock.py $S --method $M --port 18990 --out $OUT/$M --build "$BUILD" &
  python3 run_eth.py $E --method $M --port 18992 --out $OUT/$M --build "$BUILD" &
  wait
done
