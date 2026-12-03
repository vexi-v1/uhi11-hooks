#!/usr/bin/env bash
# Rerun the stock-pool ranking. Endpoints are read by variable name from the env file in common.py
# (override with STOCK_POOLS_ENV_FILE); no URL is printed or written. Caches in ./cache make a rerun request-free
# for every window already fetched; results/pin.json and results/05-bnb-pin.json pin the heads (delete them to re-pin).
set -euo pipefail
cd "$(dirname "$0")"
python3 -u 01-discover.py   # head pin, 30d/7d blocks, pool universe (11-17 evidence + pools created since)
python3 -u 02-swaps.py      # v4 liquidity screen + 30d/7d Swap volume of every stock pool -> results/02-volume.json
python3 -u 03-infra.py      # eth_getCode + identity calls for the demo infrastructure -> results/03-infra.json
python3 -u 04-top.py 10     # top-10 details, TVL, currency order, named symbols -> results/04-top.json
python3 -u 05-bnb.py        # BNB Chain bStocks comparison (4 pools) -> results/05-bnb.json
python3 -u 06-check.py 2    # independent 7d recount on the public RPC -> results/06-check.json
