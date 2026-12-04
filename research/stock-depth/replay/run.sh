#!/usr/bin/env bash
# Size-aware RangeCall term replay (TASK B). Read-only eth_call / headers on chain 4663 archive state.
# Needs UHI_RPC_4663 in the environment (archive RPC URL; never printed or written by these scripts).
# Reads research/stock-replay (term logic + cached swap paths) without writing there. Calls are cached in ./cache,
# so a rerun with a warm cache makes almost no requests.
set -euo pipefail
cd "$(dirname "$0")"
: "${UHI_RPC_4663:?set UHI_RPC_4663 (chain 4663 archive RPC) in the environment}"
python3 00_quoter.py   # find + verify Uniswap v3 QuoterV2 on 4663; pool tokens/decimals -> results/00-quoter.json
python3 01_days.py     # UTC day boundary blocks from headers -> results/01-days.json
python3 02_terms.py    # offline: unchanged term() of ../../stock-replay/02_replay.py -> results/02-terms.json
python3 03_quotes.py   # QuoterV2 exact-output quotes at size at each term's blocks -> results/03-quotes.json
python3 04_score.py    # offline: buyer / writer at real depth, bars from PREREG.json -> results/04-summary.json, 04-term-sizes.csv
python3 05_counter.py  # aggregator split, TWAP bound, recovery, range share (not pre-registered) -> results/05-counter.json
