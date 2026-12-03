#!/usr/bin/env bash
# Rerun the impact-cost census. Needs UHI_RPC_4663 (read-only archive RPC for chain 4663) in the environment only
# for step 2, and only on a cold cache; with ./cache present every step runs offline (0 requests).
# Example (the env file holds CHAINSTACK_RPC_4663; nothing is printed):
#   ( set -a; . <path-to>/chainstack-rpc-20261204.env; set +a; UHI_RPC_4663="$CHAINSTACK_RPC_4663" ./run.sh )
set -euo pipefail
cd "$(dirname "$0")"
python3 01_candidates.py   # offline: >= 20 bp single-swap stock buys + reversion outcomes from cached paths
python3 02_fetch.py QQQ    # Swap logs by block, tx receipts (from, to, logs), slot0 at block-1 for the check pools
python3 02_fetch.py SPCX
python3 03_census.py       # offline: impact cost, classes, concentration, time of week -> results/03-census.json
python3 04_check.py QQQ    # offline: independent recomputation of a pool total from Transfer logs + slot0 (QQQ, SPCX)
python3 04_check.py SPCX
