# RangeCall in four minutes

## The sentence (15 seconds)

"A stock holder's sell range earns a call premium. A fixed share of the inventory is held out of the
pool for the buyer. So even after public swaps sweep the range and knock it out, the buyer can still
take that share physically at the strike. The swept part settles in cash. No oracle."

Do not say "guaranteed size at a known price" about the live range: swaps can empty it. Only the
escrowed floor is firm, and only until expiry.

## Part 1: the floor survives a knock-out (Robinhood Chain fork, about 2 minutes)

A local Anvil fork of Robinhood Chain (4663) at block 120,990,887, the last block before
2026-11-23 UTC, with the official v4 PoolManager and the real NVDA and USDG token contracts. NVDA is
currency1. Two copies of the current hook sit on the same ticks: hook A with `floorBps = 2500` and
twin B with `floorBps = 0`, next to a hookless pool. One Safe buys both rights in one transaction.
The price path is **real but sampled**: 27 end-of-block marks of the real v3 pool on that day, each
replayed by one trader swap per pool. The day was picked because it knocked out. The NVDA knock-out
lands at the 14:00 UTC mark, about 4 minutes after the real crossing, because that crossing reversed
inside its own block. A run takes about 40 s with a warm cache.
[Receipts and caveats](../research/stock-floor/README.md)

```sh
export CHAINSTACK_RPC_4663=<archive endpoint for chain 4663>   # never written to a file
python3 research/stock-floor/run.py --out research/stock-floor/evidence/run3
```

| Live cue | Say or show |
| --- | --- |
| The sale | "The LPs' NVDA range is sold as one right. A quarter of the range size again sits in escrow, outside the pool." |
| The knock-out | "A public swap runs through the whole range. The hook closes the position inside that swap and sets aside the cash claim. The swapper's amounts are the same as with no floor." Real block 121,460,230 (14:00 UTC); local knock-out swap `0xd664f5e4…12f2`, 358,210 gas against 233,370 on the hookless pool. |
| The exercise | "Ten hours after the knock-out the holder still exercises: 25.000000000033971108 NVDA at the strike, 3,456.569891 USDG, plus the funded 342.910202 USDG claim. The twin hook without a floor pays the same claim and delivers 0 NVDA." Safe tx `0xa6c56106…4dfd` (280,473 gas) against the twin's `claim()` `0xdcf78934…6af0`. |
| The guard | "One atom tighter on the strike limit and the whole transaction reverts, with state unchanged." Safe tx `0x7eb4e977…3eed`: status 0, no logs, inner revert `StrikeAboveMax()`. Every captured balance, claim, phase and right is the same before and after. |
| The writer | "On this day the floor writer ends 982.092377 USDG behind a plain LP that kept the same 25 NVDA, and the no-floor writer 313.921101 USDG behind. The holder's gain is the writer's loss. The floor buys certainty of size, not value." |

## Part 2: the inventory decision (Ethereum fork, about 1 minute)

This receipt comes from the hook before the floor existed. At `floorBps = 0` the current hook settles
the same amounts. The Safe already owns a right. It needs 0.75 WETH, and the LP's range still holds
0.683635 WETH. From the repo root, with Python 3.10+ and Foundry 1.3.5:

```sh
python3 research/rangecall-fork/offline/replay.py inventory --evidence reviewer-inventory.json
```

Read the `Exercised` and `Swap` entries under the same receipt, then the `Holder` balances:

- The range supplied 0.683635 WETH and an ordinary pool supplied 0.066365 WETH. The Safe ends with
  0.75 WETH and 643.999172 USDC.
- Taking cash and buying all 0.75 on the matched pool would leave 621.969093 USDC. The saving is
  22.030079 USDC before gas.
- The writer redeems 19.777109 USDC less than a matched plain LP.

The replay restores a saved fork state, chain 31337, and needs no archive endpoint. Use a new evidence
filename each run. Add `--fetch-foundry` on a machine with only Python.
[Receipts and the cash alternative](../research/rangecall-fork/SAFE.md) · [Offline replay](../research/rangecall-fork/offline/README.md) · [Two hosted runs](../research/rangecall-fork/hosted/README.md)

The interactive runs also work on the current hook at `floorBps = 0`, with the same token amounts as
the committed receipts and lower gas. `python3 demo/rangecall/run.py --present` (local Anvil, no
endpoint) took about 3 s. `research/rangecall-fork/run.py --safe --present` needs an Ethereum archive
endpoint.

## Close (30 seconds)

"Without price impact, the buyer's gain is the writer's loss. On 132 NVDA days the writer averaged
+9.38 bp against a plain LP and the buyer −9.38 bp against waiting. They were never both ahead. We tested whether buyers would pay to
avoid price impact, and the data did not support it. What RangeCall sells is size: a holder who
already plans to sell higher earns a premium, and a solver or desk buys a floor of stock that a
running market cannot take away before expiry. All of it ran on local forks. There is no real bidder
yet." [Limits and evidence](design-evidence.md#5-honest-limits)
