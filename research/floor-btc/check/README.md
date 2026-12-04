# Independent check of research/floor-btc

The code in this folder re-derives the floor-btc result. It shares nothing with `../data.mjs`, and `../cache` is not
read. `capture.py` drives `../run.py` unchanged and only observes it.

## Verdict

All 23 checks in `evidence/verify.json` pass. The archive re-derivation in `evidence/data_check.json` agrees with
`../results` on every field it covers.

The no-knock-out result is genuine:

- No swap of the selected pool ended at or beyond the cap tick on any of the 60 days.
- On the chosen day, the highest replayed post-bid mark is tick 67,032 (hour16). The strike edge is 67,190 and the
  cap is 67,680.
- The only `KnockedOut` events are in the three CONSTRUCTED sweep transactions, to tick 67,690. Each of the two
  hooks emits one; the plain pool emits none.

## Rerun

From the repo root, with the archive endpoint only in the environment:

```sh
# 1. Archive re-derivation: ranking (USDC pools only), day rule, marks. About 10 min, about 2,300 RPC calls.
CHAINSTACK_RPC_1=<archive endpoint> python3 research/floor-btc/check/data_check.py \
  --out research/floor-btc/check/evidence/data_check.json
# 2. Instrumented fork rerun on its own port (18631; the builder used 18621). About 25 s.
CHAINSTACK_RPC_1=<archive endpoint> FOUNDRY_OUT=<scratch>/forge-out FOUNDRY_CACHE_PATH=<scratch>/forge-cache \
  UHI_FLOOR_ANVIL_PORT=18631 python3 research/floor-btc/check/capture.py \
  --out research/floor-btc/check/evidence/run3 --raw <scratch>/raw3.json
# 3. Recompute everything from the raw capture and the archive.
CHAINSTACK_RPC_1=<archive endpoint> FOUNDRY_OUT=<scratch>/forge-out python3 research/floor-btc/check/verify.py \
  --raw <scratch>/raw3.json --evidence research/floor-btc/check/evidence/run3 \
  --data research/floor-btc/check/evidence/data_check.json --out research/floor-btc/check/evidence/verify.json
# 4. Repeatability against the builder's run1.
python3 research/floor-btc/compare.py research/floor-btc/evidence/run1 research/floor-btc/check/evidence/run3 \
  research/floor-btc/check/evidence/repeatability-run1-run3.json
```

The raw capture is 1.3 MB, with call traces, and is not kept in the repo. Step 4 exits 1 for one reason: `fork.json`
records the Anvil port, which differs by design (18621 against 18631). `WBTC.json` differs only in 121 local
block-hash fields. Every transaction hash, amount and gas figure is identical to run1.

## What is checked

- **Data (`data_check.py`).**
  - Pin and window:
    - pin block 26,545,881, the last block before 2026-12-03;
    - window start 26,330,541;
    - the v4 PoolManager has no code at block 21,688,328.
  - Candidates:
    - v3 pools from `getPool` at the pin;
    - v4 USDC pools from `Initialize` logs, filtered by currency topics: 121 pools.
  - Volume: Σ|USDC| from raw Swap logs. For all 129 USDC candidates, the swap counts and raw volumes equal
    `../results/ranking.json`. The winner is v3 WBTC/USDC 0.3% `0x99ac…bc35`, with 143,663,136.157184 USDC.
  - Day rule:
    - 60 days, all eligible; the selected day is 2026-10-29 (+6.0746%);
    - 11 days had a swap inside the range, 0 beyond the cap.
  - Marks: all 26 marks are equal to `../results/term.json` (block, hash, timestamp, sqrtPrice, tick, liquidity),
    and the Swap-event fold equals `slot0` at every mark.
  - The spike: the day's high is the third of three swaps in one transaction, `0x800fc0fd…`. That transaction moved
    the price from $79,733.16 to $85,989.02. The next block's swap set it back to $79,884.33.
- **Fork (`verify.py`).**
  - Fork setup:
    - the fork header equals the archive header;
    - the runtime code of PoolManager, StateView, SafeL2, SafeProxyFactory, MultiSendCallOnly, USDC, WBTC and the
      CREATE2 deployer equals the archive code at block 26,294,679;
    - `decimals()` is 8 for WBTC and 6 for USDC;
    - the only state edits are 12 `anvil_dealERC20` calls.
  - Hooks:
    - each address equals the CREATE2 address computed from the deploy input;
    - the low 14 bits are `0x2040`;
    - the runtime of 23,576 B equals the artifact outside the immutables;
    - floorBps is 2500 or 0, in both the constructor tail and `floorBps()`.
  - Deposits and premiums:
    - writer A pays 125,000,000 sat, writer B and the plain LP 100,000,000;
    - hook A's WBTC claims rise by 25,000,000;
    - premiums are A 215.032423 and B 172.025938 USDC.
  - Path: all 66 replay swaps (22 per pool) end at the real mark's sqrtPrice and tick, with no `KnockedOut` event.
  - REAL live exercise from one parent block at the decision mark:
    - A 124,999,999 sat for 103,463.875504 USDC; B 99,999,999 sat for 82,771.100242 USDC;
    - A − B = −1,255.230328 USDC;
    - conservation holds per transaction.
  - REAL lapse:
    - writer A − (plain LP + held floor) = +215.032423, exactly premium A;
    - writer B − plain LP = +172.025938.
  - CONSTRUCTED focal transaction `0x5aecebc6…`, decoded from the receipt:
    - 25,000,000 sat goes from the PoolManager to the Safe;
    - 18,639.941440 USDC goes from the Safe to the PoolManager;
    - `Exercised` reports a strike of 20,692,775,291 and a claim of 2,052,833,851;
    - `FloorSettled` is (25,000,000, 0);
    - the ERC-6909 burns and mint balance.
  - Lens quote = execution: the lens-built calldata carries `maxStrike` = 20,692,775,291 and `minClaim` =
    2,052,833,851. Execution paid exactly these amounts. The identical call with `maxStrike − 1` reverts inside hook A
    with `0x45ee963b` (`StrikeAboveMax()`), and the Safe reverts with GS013, logs empty and balances unchanged.
  - Decimals:
    - `ceil(ceil(25e6·sL/2^96)·sL/2^96)` gives 20,692,775,291, equal to the strike paid;
    - the naive product 0.25 × the strike price is 20,692.775264 USDC.
  - Control: `claim()` on B pays 0 WBTC and 2,052.833851 USDC.
  - `claim()` on A: `FloorSettled(0, 25,000,000)`.
  - Lapse redeem: `FloorSettled(0, 25,000,000)`. The same signed transaction fails before expiry with `0x8d8cd0fa`
    (`FloorPending()`), so the two share a hash.
  - All branches share one parent block.
  - Holder against the cash-only twin: +1,060.886867, or +1,017.880382 after premiums.
  - Writers against the plain LP at the CONSTRUCTED mark:
    - A − (plain LP + held floor) = −2,898.688295;
    - B − plain LP = −1,880.807913;
    - A and B receive the same WBTC. Their USDC differs by exactly the premium difference + the strike.
  - Lifecycle conservation, from raw Transfer logs and `balanceOf`:
    - local blocks 26,294,687–26,294,777, 154 logs;
    - per token, the deltas sum to 0 and equal the log nets;
    - total supply is unchanged;
    - no address outside the parties appears.
