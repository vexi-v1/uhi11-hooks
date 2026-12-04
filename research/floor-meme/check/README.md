# Independent verification of research/floor-meme

Written by a second agent. Nothing here imports the builder's arithmetic (`../rpc.py`, `../select.py`,
`../path.py`, `../report.py`, `../compare.py`). `capture.py` uses `../run.py` only as the fork driver (the same
transactions in the same order) and records raw receipts and raw calldata. `verify_fork.py` then decodes them with
its own code. Exact integer math (TickMath, mulDiv, strikeQuote, capQuote, auction price, claim) is re-typed in
`ck.py` / `evidence_check.py` from `docs/rangecall/SPEC.md` and `src/rangecall/RangeCallMath.sol`.

## Rerun

From the repo root, with `CHAINSTACK_RPC_4663` and `CHAINSTACK_RPC_1` set in the environment (never on a command
line; Anvil gets the URL through Foundry's `${VAR}` interpolation in a temporary foundry.toml):

```sh
python3 -B research/floor-meme/check/data_check.py 1    --out research/floor-meme/check/data-1.json      # ~6 min
python3 -B research/floor-meme/check/data_check.py 4663 --out research/floor-meme/check/data-4663.json   # ~25 min uncached
python3 -B research/floor-meme/check/eth_rank_check.py  --out research/floor-meme/check/eth-rank-1.json
python3 -B research/floor-meme/check/evidence_check.py research/floor-meme/evidence/4663-run1 research/floor-meme/check/data-4663.json --out research/floor-meme/check/evidence-4663.json
python3 -B research/floor-meme/check/evidence_check.py research/floor-meme/evidence/4663-run2 research/floor-meme/check/data-4663.json --out research/floor-meme/check/evidence-4663-run2.json
python3 -B research/floor-meme/check/evidence_check.py research/floor-meme/evidence/1-run1 research/floor-meme/check/data-1.json --out research/floor-meme/check/evidence-1.json
UHI_MEME_CHAIN=4663 UHI_MEME_ANVIL_PORT=18656 FOUNDRY_OUT=<scratch>/forge-out FOUNDRY_CACHE_PATH=<scratch>/forge-cache \
  python3 -B research/floor-meme/check/capture.py --out research/floor-meme/check/rerun-4663 --raw research/floor-meme/check/rerun-4663-raw.json --days 2026-11-20,2026-11-21,2026-11-27,2026-12-01
UHI_MEME_CHAIN=1 UHI_MEME_ANVIL_PORT=18656 FOUNDRY_OUT=<scratch>/forge-out FOUNDRY_CACHE_PATH=<scratch>/forge-cache \
  python3 -B research/floor-meme/check/capture.py --out research/floor-meme/check/rerun-1 --raw research/floor-meme/check/rerun-1-raw.json --days 2026-11-27,2026-11-29,2026-11-30
python3 -B research/floor-meme/check/verify_fork.py research/floor-meme/check/rerun-4663-raw.json research/floor-meme/check/rerun-4663 research/floor-meme/evidence/4663-run1 research/floor-meme/check/evidence-4663.json --out research/floor-meme/check/verify-fork-4663.json
python3 -B research/floor-meme/check/verify_fork.py research/floor-meme/check/rerun-1-raw.json research/floor-meme/check/rerun-1 research/floor-meme/evidence/1-run1 research/floor-meme/check/evidence-1.json --out research/floor-meme/check/verify-fork-1.json
python3 -B research/floor-meme/check/token_fork_check.py 4663 --port 18656 --out research/floor-meme/check/token-4663.json
python3 -B research/floor-meme/check/token_fork_check.py 1    --port 18656 --out research/floor-meme/check/token-1.json
```

`check/cache/` (the selected pools' raw Swap logs, about 66 MB) is gitignored.

## What holds

- **Pins.** 4663 head 128,552,762 (ts 1796255999, next block 1796256000) and window start 104,623,300. Ethereum
  head 26,545,881 and start 26,330,541. Both satisfy the PREREG timestamp rule.
- **Pool identity.**
  - CASHCAT/WETH `0xd42a…2b09`: `factory()` is `0x1f7d…2efa`, and the factory's `getPool` maps back to it.
    token0 CASHCAT (18 decimals, supply 1e9), token1 WETH, fee 3000. The base is currency0.
  - PEPE/WETH `0x1195…7b58`: same checks on the canonical factory.
  - MOW and HPHONE: their Initialize logs show currency0 = native ETH, so they are not eligible.
- **Volume recount** (every Swap log of the pool, ETH/USD from the reference pool's slot0 at each window start):
  - CASHCAT: 247,522 swaps and 246,443 txs (exact match); $67,257,010 vs $67,249,231 (+0.012%).
  - PEPE: 10,628 swaps and 10,617 txs (exact match); $1,802,301 vs $1,800,210.
  - Every v3 PEPE/SHIB × USDC/WETH pool and every listed v4 pool was recounted. PEPE/WETH 0.3% is the largest
    eligible one.
- **Senders** (seeded random sample of 1,500 txs):
  - CASHCAT: 543 distinct; the top sender has 11.8%.
  - PEPE: 402 distinct; the top sender has 28.2%.
  - Both pass the 200 bar.
- **Second pool.** StateView `0xf333…673b` reports PoolManager `0x8366…0951`. v4 CASHCAT/USDG deviates from the
  selected pool by a median of 0.0403% and at most 0.3816% over 15 checkpoints, the same as the builder's numbers.
- **Tokens.** A real holder was impersonated (no `anvil_dealERC20`). `transfer` and `transferFrom` of the lot are
  exact, totalSupply is unchanged, balances are unchanged after a day, and the EIP-1967 slot is empty, on both tokens.
- **Every day on both chains (28 days), from chain data:**
  - the boundary blocks meet the PREREG rule;
  - the opening tick gives the same center, strike and cap;
  - the outcome comes from the first real swap entering the range before the bid, the distance at the bid (≥ 50
    ticks), the first real swap beyond the cap after the bid, and the decision price against K1. It matches the
    builder's outcome on 28 of 28 days;
  - every recorded mark (378 on 4663, 365 on Ethereum) equals the chain's slot0 or Swap log;
  - ETH/USD at the decision block matches to 6 decimals.
- **Real latch transactions.** The 11-20, 11-27 and 12-01 receipts exist (status 1). Each has a CASHCAT pool Swap at
  the stated block and log index with tick ≥ cap, at the stated time. No earlier swap after the bid crossed the cap.
- **Arithmetic.** All 28 evidence days were recomputed exactly. base0, notional, floor, auction premium (A and B),
  claimFunded, strikeQuote(floor) (rounded up, < 2 wei above exact) and the holder and writer results all match.
  So do the 14-day means:
  - CASHCAT holder A / B: +46.836952 / +42.006845 bp.
  - CASHCAT writer A / B vs plain LP: +89.756682 / +94.586789 bp.
  - PEPE holder A / B: −8.218382 / −7.029240 bp.
- **Pure transfer.** holder A − B = −(writer A − B) on every day.
- **Raw receipts** (seven days re-forked on port 18656: CASHCAT 11-20, 11-21, 11-27, 12-01; PEPE 11-27, 11-29,
  11-30):
  - every local replay swap ends at the real mark price (522 swaps: 306 on 4663, 216 on Ethereum);
  - KnockedOut fires first on the capSwap step, on both hooks;
  - Sold premiums equal the exact recomputation;
  - the focal calldata (decoded from the Safe transaction) has maxStrike == Exercised.strikePaid and
    minClaim == claimAmount, so the lens quote equals the execution;
  - the Safe received exactly the floor and paid strike − claim;
  - PoolManager ERC20 delta == net ERC6909 claims, per token;
  - the maxStrike − 1 transaction reverts and moves no token; redeem while the floor is pending reverts;
  - twin B's claim pays 0 tokens and the same claim;
  - holder results from raw transfers equal the builder's;
  - the rerun's summary rows are identical to run1's.
- **Repeatability.** run1 and run2 match: fork, sample and summary are byte-identical. In the day files only
  `blockHash` and `parentBlockHash` leaves differ.
- **Leaks.** No secret, endpoint host or path appears in any file of the folder, the gitignored cache included. The
  only URLs are the local anvil address and on-chain token names in the cache.

## What does not hold

1. **README bullet (lines 38-41) and the builder's claims about 11-20 and 12-01.** They say holder A − B after
   premiums was −0.015925 and −0.273327 WETH, and call this "the floor's strike value given up". Those are the
   *focal* (irrational) proof branch.
   - In the rational branch (claim on both hooks, which the summary uses), A − B is −0.002770 and −0.004267 WETH:
     only the premium difference.
   - The README's own detail table labels the focal numbers correctly. Means are unaffected.
2. **PREREG.json timestamps.**
   - The file was created at 22:58:43Z (before any data file: the first cache file is from 22:59:42Z) and last
     modified at 23:31:35Z.
   - The erratum and amendments say they were written at 00:05Z, 00:40Z and 00:55Z. All three are later than the
     file's last write.
   - Amendment 1 (exact sender count) was written after the Ethereum sample had failed (ranking-1.json,
     23:28:01Z). The exact count it introduced had already been computed (cache/senders-exact-1, 23:28:34 to
     23:29:54Z) before the last write of PREREG.
   - The ordering against outcomes still holds. The rules predate every price path and fork result (first fork
     01:05Z). Amendment 2 predates the 4663 scan (23:31:40Z).

## Not re-derived

- The whole-chain 4663 ranking (111,847 traded pools). It was not rescanned, so "no eligible pool between MOW and
  CASHCAT" rests on the builder's table. MOW, HPHONE, CASHCAT and the second pool were checked individually.
- The inner revert reasons of the failing transactions. The receipts show status 0 and no token moves. The error
  selectors in the evidence match `StrikeAboveMax()` 0x45ee963b and `FloorPending()` 0x8d8cd0fa, but the revert
  data was not re-captured.
