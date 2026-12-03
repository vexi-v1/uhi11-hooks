# Independent check of research/stock-floor-ant

This folder re-derives the ANT result with its own code (stdlib only; `chain.py` has its own JSON-RPC client,
Keccak-256 and TickMath). It does not import the scenario's arithmetic. `capture.py` imports `../run.py` only to
drive the same transactions and observe them.

| File | What it does |
|---|---|
| `scan.py` | Read-only archive scan of 4663. It fetches every Swap event of the real pool in its own 9,973-block windows (415,404 swaps over the 13 days). From the headers it re-checks every day boundary, and it re-reads `slot0`/`liquidity` at all 26 end-of-block marks of every day. From the real swap sequence it derives `entrySwap`, `capSwap`, the intraday high and the outcome class. |
| `capture.py` | Instrumented rerun of `../run.py` on its own Anvil port. It records every receipt, the balances before and after each value-moving or proof transaction, the call and prestate traces, every anvil state write, and the final-branch Transfer logs and balances. |
| `verify.py` | Recomputes everything from the raw capture, the scan and the archive. It writes `evidence/verify.json` (514 checks). |
| `evidence/run3` | Plain rerun of `../run.py` on port 18631, compared with `../evidence/run1`. |

## Rerun

From the repo root, with an archive endpoint for chain 4663 in an environment variable (the name is passed, the URL is
never printed or written). Use scratch directories outside the repo for the raw capture and caches.

```sh
UHI_ANT_ANVIL_PORT=18631 FOUNDRY_OUT=<scratch>/out3 FOUNDRY_CACHE_PATH=<scratch>/cache3 \
  python3 -B research/stock-floor-ant/run.py --out research/stock-floor-ant/check/evidence/run3
UHI_ANT_ANVIL_PORT=18632 FOUNDRY_OUT=<scratch>/out4 FOUNDRY_CACHE_PATH=<scratch>/cache4 \
  python3 -B research/stock-floor-ant/check/capture.py --out <scratch>/run4 --raw <scratch>/raw
python3 -B research/stock-floor-ant/check/scan.py --rpc-var CHAINSTACK_RPC_4663 \
  --claimed research/stock-floor-ant/evidence/run1 --cache <scratch>/scan-cache \
  --out research/stock-floor-ant/check/evidence/scan.json
python3 -B research/stock-floor-ant/check/verify.py --rpc-var CHAINSTACK_RPC_4663 --raw <scratch>/raw \
  --scan research/stock-floor-ant/check/evidence/scan.json --claimed research/stock-floor-ant/evidence/run1 \
  --rerun research/stock-floor-ant/check/evidence/run3 --out research/stock-floor-ant/check/evidence/verify.json
```

## Notes

- Anvil's `prestateTracer` in diff mode returns `{}` for a transaction that reverts at the top level. The
  failing-transaction checks therefore rest on three things: status 0 with no logs, the inner revert selector from
  the call trace, and identical ERC-20, PoolManager claim, phase and right snapshots at the parent and child blocks.
- The official addresses were checked against the publishers' own sources on 2026-12-04:
  - Uniswap's deployments feed (records for chain 4663) for PoolManager, StateView and UniswapV3Factory.
  - Robinhood's chain contracts page for USDG.
  - Robinhood's public asset registry for ANT: "Anthropic, PBC Class A Common Stock", 18 decimals.

  On chain, ANT uses the same beacon and proxy code as the registry's NVDA, and the v3 factory's
  `getPool(USDG, ANT, 500)` returns the pool.
