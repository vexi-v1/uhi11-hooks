#!/usr/bin/env bash
# Rerun the stock-token RangeCall replay. Read-only JSON-RPC; endpoint URLs are read by variable name from the
# .secrets env file (override with STOCK_POOLS_ENV_FILE) and never printed. Pages are cached in ./cache, so a rerun
# of steps 1 and 4 makes few or no new requests; step 3 pins a new head each run.
set -euo pipefail
cd "$(dirname "$0")"
python3 01_fetch.py     # pool creation blocks, every Swap since creation, UTC day boundary blocks
python3 02_replay.py    # offline: every daily term, bars from PREREG.json -> results/02-*.{csv,json}
python3 04_check.py     # archive state at every term block, stage-1 swap counts, Decimal re-derivation
python3 03_supply.py    # open all-stock positions above the price at a fresh head -> results/03-*
python3 03b_distance.py  # post-hoc distance buckets of the stranded positions
