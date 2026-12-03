#!/usr/bin/env bash
# Independent verification of ../census. Offline with ./cache; on a cold cache needs UHI_RPC_4663 (read-only archive
# RPC, chain 4663) in the environment only. Nothing here imports census code; v3 reads census/results/03-buys.csv as data.
set -euo pipefail
cd "$(dirname "$0")"
python3 v1_path.py     # offline: up-move counts + >= 20 bp candidates + 60 s reversion from stock-replay paths
python3 v2_chain.py    # getLogs per candidate block, slot0 at block-1: Swap amounts, pre-state proven on chain
python3 v3_totals.py   # offline: totals, size buckets, per-swap diff vs census
python3 v4_class.py    # receipts + tx objects: real-buyer rule, clear arb, self round trip, sandwich, fee/Transfer checks
