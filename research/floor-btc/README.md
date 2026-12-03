# RangeCall escrowed floor on an Ethereum fork, with real WBTC and USDC

This folder repeats `research/stock-floor` for BTC, the owner's second asset class. It runs on a private fork of
Ethereum mainnet against the official Uniswap v4 PoolManager (`0x000000000004444c5dC75cB358380D2e3dE08A90`), with the
real WBTC (8 decimals) and USDC (6 decimals) contracts.

**Negative result first.** On the pre-registered day the real BTC path does **not** knock the series out. No day in
the 60-day window would have: the largest open-to-high rise was 6.07%, and the cap sits 7.24% above the open. As
pre-registered, the folder therefore shows:

1. **REAL path, live exercise** at the decision mark (23:58:59 UTC). Hook A takes **1.24999999 WBTC** = range
   remainder 0.99999999 + floor 0.25. Twin B takes 0.99999999. The mark ($77,750.18) is below the strike
   ($82,771.10), so this exercise **loses** money for the holder: A − B = **−1,255.230328 USDC** at the mark.
2. **REAL path, no exercise.** The right lapses at expiry. Writer A gets range + floor back plus its premium:
   writer A − (plain LP + held floor) = **+215.032423 USDC**, which is exactly premium A.
3. **CONSTRUCTED sweep.** One trader swap per pool to 10 ticks beyond the cap ($87,014.65), right after the real
   decision mark, knocks both series out. After that:
   - **Hook A** (`floorBps = 2500`): the holder still takes the escrowed **0.25 WBTC** physically at the strike,
     plus the same cash claim.
   - **Twin hook B** (`floorBps = 0`): `claim()` pays the same 2,052.833851 USDC and **0 WBTC**.

Everything here is local: chain id 31337, Anvil on `127.0.0.1:18621`, no transaction sent to any public network.

## Rerun

You need Foundry (`anvil`, `forge`, `cast`), Python 3 (standard library only) and, only for `data.mjs`, Node 20+ with
`logkit.mjs` from the `onchain-event-logs` skill (`UHI_LOGKIT` can point to it). Set `CHAINSTACK_RPC_1` to an
Ethereum archive endpoint (`UHI_1_RPC_VAR` can name a different variable). Never write the endpoint into a file in
this repo. From the repo root:

```sh
# 1. Data (optional: results/ is committed). Ranking, day rule and real marks, under PREREG.json.
node --env-file=<file that sets CHAINSTACK_RPC_1> research/floor-btc/data.mjs
# 2. Fork run (about 30 s). Scratch build directories, port 18621 unless UHI_FLOOR_ANVIL_PORT says otherwise.
FOUNDRY_OUT=<scratch>/forge-out FOUNDRY_CACHE_PATH=<scratch>/forge-cache UHI_FLOOR_ANVIL_PORT=18621 \
  python3 research/floor-btc/run.py --out research/floor-btc/evidence/run3
# 3. Compare with run1: exit 0 when only local Anvil block hashes differ.
python3 research/floor-btc/compare.py research/floor-btc/evidence/run1 research/floor-btc/evidence/run3 \
  research/floor-btc/evidence/repeatability-run3.json
```

- **`data.mjs`** reads only (`eth_getLogs`, `eth_call`, `eth_getBlockByNumber`, `eth_getCode`) and caches everything
  in `cache/` (gitignored). The first run made 893 HTTP requests (2,700 JSON-RPC items) in 2 min 21 s. With the cache
  in place, a rerun under the skill's `no-network.mjs` preload made 0 requests and wrote byte-identical
  `results/*.json`.
- **`run.py`** passes the URL to Anvil only through a temporary `foundry.toml`, never on a command line. It compiles
  the hook, the lens and the two v4 test routers with the default profile, the same as `research/stock-floor`.

**Repeatability.** `evidence/run1` and `evidence/run2` are two full runs, compared in `evidence/repeatability.json`:

- `fork.json` is byte-identical.
- `WBTC.json` differs in 121 local block-hash fields and nothing else.
- Every transaction hash, amount, gas figure and address is identical.

## Pre-registration

`PREREG.json` was written at 2026-12-03T22:05Z, before any Ethereum log or BTC price in the window was fetched. At
that time 2026-12-03 was not yet complete, so the pinned head is the last block before 2026-12-03T00:00:00Z: block
**26,545,881** (23:59:59Z).

### Pool ranking (`results/ranking.json`)

- **Window:** the 30 complete UTC days 2026-11-03 to 2026-12-02 (blocks 26,330,541–26,545,881).
- **Volume:** Σ|stable amount| of Swap events.
- **Candidates:**
  - v3 pools from the canonical factory for WBTC and cbBTC against USDC and USDT, at every fee tier;
  - every v4 pool of the official PoolManager whose `Initialize` pairs them. That scan covered blocks
    21,688,329–26,545,881 and found 483 logs, 201 of them on these pairs.
- **Eligibility:** only USDC pools count, because the run must use real USDC. USDT pools are ranked for reference.

| Rank | Pool | Swaps | 30-day volume |
|---|---|---|---|
| 1 | v3 WBTC/USDT 0.05% `0x56534741…` (USDT, not eligible) | 80,965 | 1,471,745,780 USDT |
| **2** | **v3 WBTC/USDC 0.30% `0x99ac8ca7087fa4a2a1fb6357269965a2014abc35` (selected)** | 11,143 | **143,663,136 USDC** |
| 3 | v3 WBTC/USDT 0.30% (not eligible) | 8,527 | 78,796,241 |
| 4 | v4 cbBTC/USDC 0.30%, no hook, `0x7067a500…` | 7,100 | 51,511,636 |
| 5 | v4 WBTC/USDC 0.05%, no hook, `0x3ea74c37…` | 31,713 | 36,175,341 |
| 6 | v4 WBTC/USDC 0.30%, no hook | 5,779 | 17,495,563 |
| 9 | v3 WBTC/USDC 0.05% | 17,252 | 3,847,710 |
| 10 | v3 cbBTC/USDC 0.30% | 3,176 | 1,164,876 |
| 13 | v3 cbBTC/USDC 0.05% | 1,673 | 23,591 |

The other 207 candidates are in the JSON.

### Day rule (`results/days.json`)

- **Window:** the last 60 complete UTC days, 2026-10-04 to 2026-12-02.
- **Rise:** the highest post-swap price of the selected pool in (opening, end], divided by the price at the end of
  the opening block, minus 1.
- **Eligibility:** the stock-replay rule. A day is skipped if a swap entered the range before the bid, or if the bid
  price is within 50 ticks of the strike edge.
- **Result:** all 60 days are eligible. The selected day is the rank-1 day, **2026-10-29**: open $81,064.64, high
  $85,989.02, +6.07%.
- **The high is one transaction.** Transaction `0x800fc0fde891430589e3f7a43d9345a1ee5da4a01c9fe6684794e5ba3c04f8be`
  in block 26,300,829 pushed the thin 0.3% pool from $79,733 to $85,989. The next block's swap
  (`0x72e634d4…`) took it back to $79,884.
  - The ranking by open-to-high therefore picks a microstructure spike, not a BTC move. The hourly marks around it are
    $80,470–80,510.
- **Across the 60 days:** 11 days had a swap inside the range (high ≥ strike edge), but no day had one beyond the cap.
  No geometry-faithful real path in the window knocks out.

## Setup

| Item | Value |
|---|---|
| Fork | Ethereum block 26,294,679 (2026-10-28T23:59:59Z), the opening block of 2026-10-29. The block hash matches the archive header. |
| Tokens | WBTC `0x2260fac5…c599` (currency0, `decimals()` 8) and USDC `0xa0b86991…eb48` (currency1, `decimals()` 6), both read on the fork. |
| Real price source | v3 WBTC/USDC 0.30% `0x99ac8ca7…bc35`. Its end-of-block `slot0` at every mark equals the fold of its Swap events (`term.json` `foldCheck`). |
| Range | The stock-floor geometry. Ticks [67,190, 67,680], width 490. Strike $82,771.101056 (+2.11%), cap $86,927.681823 (+7.24%), open $81,064.640141. |
| Pools | Hook A's pool, hook B's pool and a hookless plain pool. All at the real opening `sqrtPriceX96`, fee 500 (pre-registered; the real pool's fee is 3000), tick spacing 5 (10 is taken by a live hookless pool). Background: the real pool's active liquidity 2,439,861,302,376 over ticks [64,560, 69,690] in each pool. |
| Lot | 1 BTC target: liquidity 118,878,680,577, deposit 100,000,000 sat of range base. Writer A also escrows `ceil(100,000,000 × 2500 / 10000)` = **25,000,000 sat (0.25 WBTC)**, with no rounding remainder. The hook's lot `base0` is 99,999,999 sat: the 1 sat lost converting liquidity to amount stays in the pool. |
| Schedule | Auction 01:00 to 02:00 UTC, reserve 20 bp, expiry 2026-10-30T00:00:00Z. One Safe 1.4.1 (SafeL2) buys both rights in one MultiSendCallOnly transaction at 01:59:13 local time. Premium A is 215.032423 USDC (25.98 bp of 82,771.100242 notional); premium B is 172.025938 USDC (20.78 bp). Gas 502,247. |
| Path | REAL sampled path: end-of-block `slot0` of the real pool at the opening block, every whole UTC hour, the bid block and the decision block (last before 23:59). That is 26 marks; 25 are replayed and 22 change the price. There are no cap marks: no swap after the bid ended beyond the cap. The local tick equals the real tick at every mark, and hooked equals plain `BalanceDelta` at every mark. |

## Results (evidence/run1)

All amounts are raw units unless they carry a `$` or a unit. Gas is local Anvil gas at 0.1 gwei. Transactions
marked "Safe tx" include Safe 1.4.1 overhead.

### 1. REAL path, live exercise at the decision mark (pre-registered fallback)

No mark after the bid is inside the range (the highest is hour16 at $81,473.68). So the pre-registered fallback mark
is the decision block, 26,301,839 (23:58:59 UTC, $77,750.179737, below the strike). Both exercises run from one
parent, with lens calldata `prepareExerciseWithMinBase(hook, 1, max, baseNow, 0, "")`.

| | Hook A (Safe tx) | Twin B (Safe tx) |
|---|---|---|
| Tx | `0x6aabddfd8fcb23eb56cbea1457bf1f1dcaa5526e3301b577320076a9503c3b58`, 324,472 gas | `0x15983da4006f7b00ef73a0a1c9fa34b297d8a3ac1624b4cf0cee734d1e29dafb`, 321,471 gas |
| WBTC delivered | 124,999,999 = remainder 99,999,999 + floor 25,000,000 | 99,999,999 |
| Strike paid / claim | 103,463.875504 / 0 USDC | 82,771.100242 / 0 USDC |
| Lens quote = execution | yes, exact | yes, exact |
| Conservation | WBTC PoolManager→Safe, USDC Safe→PoolManager; sum 0, every delta matches the Transfer logs | same |
| Value at the mark | −6,276.151610 USDC | −5,020.921282 USDC |

A − B is **−1,255.230328 USDC**: the floor bought $5,020.92 above the market. A rational holder would not exercise at
this mark. The transaction is shown because it proves that the floor joins a live exercise. It is not a gain.

### 2. REAL path, no exercise: the right lapses

From the same decision parent, time moves to expiry. Then `close(1)` on both hooks (status `Expired`), the writers
redeem and the plain LP withdraws.

| At the decision mark | USDC |
|---|---|
| Writer A − (plain LP + held floor) | **+215.032423** (= premium A) |
| Writer B − plain LP | **+172.025938** (= premium B) |

Writer A receives 124,999,999 sat and 215.032423 USDC. Writer B and the plain LP each receive 99,999,999 sat. The
range was never touched, so the writers' only difference from a plain LP is the premium. Conservation holds for
both tokens.

### 3. CONSTRUCTED: sweep beyond the cap, then the floor proof

- **The sweep.** At 23:59:03 local time, one trader swap per pool goes to tick 67,690 ($87,014.648633), 10 ticks
  past the cap.
  - Hook A tx `0xd4bba3df292c87a2957f83b25f07b0b303968829b32784225375669281f714ee`: 348,484 gas, the same on hook B,
    against 247,960 on the plain pool.
  - Both hooks emit `KnockedOut` inside that swap, with `claimFunded` 2,052.833851 USDC each.
  - The hooked `BalanceDelta` equals the plain pool's. The trader's delta is +48.89204327 WBTC and
    −4,026,057.111310 USDC.
  - Escrow after the knock-out: A 25,000,000, B 0.
- **The mark.** Every comparison below uses this CONSTRUCTED price, not a real one.

#### Focal: floor exercised after the knock-out

Call: `exerciseWithMinBase(1, e, e, claimFunded, strikeQuote(e), "")`, with the bytes produced by
`RangeCallExerciseLens.prepareExerciseWithMinBase`.

| | |
|---|---|
| Focal tx (Safe tx) | `0x5aecebc6af3e06e482c698ca980ca05edd5d50e3e45bea1fd5ce41a6679c7bea`, 256,147 gas |
| WBTC delivered to the Safe | **25,000,000 sat = 0.25 WBTC** |
| Strike paid / claim received | 20,692.775291 / 2,052.833851 USDC; net −18,639.941440 USDC |
| Lens quote = execution (`Exercised` event) | yes, exact in raw units |
| Events | `FloorSettled(1, 25000000, 0)`; status stays `KnockedOut`; escrow becomes 0; the right is burned |
| ERC-20 Transfers | PoolManager→Safe 25,000,000 WBTC; Safe→PoolManager 18,639.941440 USDC |
| ERC-6909 in the PoolManager | hook A burns 25,000,000 WBTC claims and 2,052.833851 USDC claims, and mints 20,692.775291 USDC claims |
| Balances | Safe [0, 260,395.941639] → [0.25, 241,756.000199]. Hook A ERC-20 0 → 0. Hook A claims [25,000,000, 85,081.400520] → [0, 103,721.341960] |
| Conservation | sum 0 per token, every delta matches the Transfer logs, no outside address |

**Decimals check.** The strike paid is `strikeQuote(25,000,000 sat)` re-derived in Python from the exact TickMath
port: 20,692,775,291 raw, equal to the executed amount.

- The plain product 0.25 × $82,771.101056 is 20,692.775264.
- The 27 raw-unit difference is the first `mulDivRoundingUp` of `strikeQuote`. It rounds the intermediate up by up
  to one unit, which the second factor `sL/2^96 ≈ 28.8` scales into USDC raw units, in the LPs' favour.
- 8-decimal amounts flow through deposit, escrow, lens, exercise and payouts with no scaling assumption. The code
  never assumes 18 decimals.

#### Control: `claim()` on twin B, from the same parent block

`0xe20e716fca34e0cc10a375a366a9ace67489f075bbba12bd1d6c01b99c3f9f20`, 128,366 gas. It pays 0 WBTC and 2,052.833851
USDC. Conservation holds.

Two more branches from the same parent:

- **`claim()` on hook A** (`0x1c63fdcf…6b77`). It pays the same 2,052.833851 USDC and forfeits the floor:
  `FloorSettled(1, 0, 25000000)`.
- **The holder does nothing.** At expiry, writer A's first `redeem` (`0x5ca923bf…6958`) releases the floor: writer A
  gets 25,000,000 sat and 83,028.566669 USDC, and the event is `FloorSettled(1, 0, 25000000)`.

#### Failing transactions, same parent

- **The focal call with `maxStrike` one atom low** (Safe tx, `safeTxGas = 0`):
  `0x2a88e4bdea1303fe0ccc5c6b99d25917d3e65cc9e4ffcda103bc7a133d24aa44`, 110,650 gas.
  - Status 0, Safe error GS013, no logs.
  - The inner call's revert data is `0x45ee963b`, which is `StrikeAboveMax()`.
  - The state afterwards equals the parent: Safe balances and nonce, both rights, both phases, both lens receipts,
    the writers, the hook claims, the hook ERC-20 balances, the PoolManager balances and all three pools' `slot0`.
- **Writer A `redeem` while the floor is pending, before expiry:**
  `0x5ca923bf0886a6fa35be5e50212d9df42195705519b95e0b3d1be49825176958`, 31,118 gas.
  - Status 0, revert data `0x8d8cd0fa`, which is `FloorPending()`.
  - The state is unchanged.
  - The same signed transaction later succeeds on the lapse branch, so the two share a hash.

#### Holder vs the cash-only twin, at the CONSTRUCTED mark ($87,014.648633)

| | USDC |
|---|---|
| Focal on A (0.25 WBTC + net USDC), valued at the mark | 3,113.720718 |
| Control on B (cash only) | 2,052.833851 |
| **Focal − control** | **+1,060.886867**: 0.25 × (mark − strike price), less the 27 raw units of strike rounding |
| Premium A − premium B | 43.006485 |
| **After premiums** | **+1,017.880382** |

#### Writers vs a plain LP at identical ticks, after expiry, at the CONSTRUCTED mark

| | USDC |
|---|---|
| Writer A − (plain LP + held floor) | **−2,898.688295** |
| Writer B − plain LP | **−1,880.807913** |
| Writer A − writer B | −1,017.880382 (the mirror of the holder's gain after premiums) |

- **Exact identity:** writer A and writer B receive the same WBTC (0). Their USDC differs by exactly
  (premium A − premium B) + the floor's strike.
- **Plain LP:** its range is fully converted to 84,866.368097 USDC at the constructed price.
- **Knocked-out writers:** B receives 82,985.560184 USDC. A receives 103,721.341960 USDC, which includes the floor's
  strike.
- **Conservation** holds for the three payouts.

#### Conservation over the whole lifecycle

From just after funding to the last payout on the focal branch, read with `eth_getLogs` on the fork: local blocks
26,294,687–26,294,777, 154 Transfer logs. For both tokens the balance deltas sum to 0, every party's delta equals the
net of its Transfer logs, and no address outside the listed parties appears.

### Contracts

| | Address | Runtime |
|---|---|---|
| Hook A (floor 2500) | `0x4bce75112ffbdad2ddeeb9b47645de737ef12040` | 23,576 B |
| Hook B (floor 0) | `0xf74ee3117677385fb65645cb29c8490474d32040` | 23,576 B |

- Both hooks end in `0x2040` (`beforeInitialize` and `afterSwap`) and are CREATE2-deployed through `0x4e59b448…956c`.
- Each runtime equals the compiled artifact outside immutables, which the script checks. That is the same 23,576 B
  as in `research/stock-floor`.
- The official contracts on the fork (sizes and keccaks are in `fork.json`):

  | Contract | Runtime |
  |---|---|
  | PoolManager | 24,009 B |
  | StateView | 3,531 B |
  | SafeL2 1.4.1 | 24,421 B |
  | SafeProxyFactory | 3,054 B |
  | MultiSendCallOnly | 410 B |
  | USDC proxy | 2,186 B |
  | WBTC | 4,582 B |

## What is real and what is local

**Real (Ethereum, chain 1):**

- The state at block 26,294,679, read through the archive endpoint.
- The PoolManager, StateView, the Safe 1.4.1 contracts, the CREATE2 deployer, WBTC and USDC.
- The pool ranking, the day ranking and every replayed price mark.
- The background depth level.

**Local:**

- Chain id 31337.
- Accounts from `anvil --mnemonic-seed-unsafe 1023`.
- Funding through `anvil_dealERC20`, which writes the balance slot. Nobody is impersonated.
- The hooks, lens, test routers and the three pools.
- The uniform background liquidity.
- Every trade.
- **The CONSTRUCTED sweep and its price.**

## Caveats

- **No real knock-out.** The floor's knock-out mechanics are shown only on a CONSTRUCTED price. The real BTC path of
  the selected day, and of every day in the window, stayed below the cap.
- **The day rule picked a spike.** The selected pool is the most traded BTC/USDC pool, but it is a thin 0.3% pool:
  active liquidity at the open was 2.44e12. Its day high came from one transaction that was reversed in the next
  block. Hourly end-of-block marks do not see such spikes, which is why no mark entered the range.
- **The live exercise is below the strike.** The pre-registered fallback mark is the decision block, where an
  exercise is irrational. It proves the mechanics, not a gain.
- **Fee.** The local pools use fee 500, as pre-registered. The real pool charges 3000. This affects only swap fees,
  which are identical across the three local pools.
- **Economics.** As in `research/stock-floor`, the floor moves who holds the BTC after a sweep and is zero-sum
  without price impact. The holder's +1,017.88 USDC after premiums is writer A's −1,017.88 against writer B.
- **One holder for both rights.** The same Safe holds both rights. Each comparison is between branches from one
  parent block.
- **Gas.** It is local Anvil gas at 0.1 gwei. L1 data and priority fees are not modelled.

## Files

| File | Contents |
|---|---|
| `PREREG.json` | Ranking, day rule, term and no-knock-out plan, written before the data |
| `data.mjs` | Ethereum reads and outputs: `results/ranking.json`, `results/days.json`, `results/term.json` |
| `run.py`, `forklib.py` | The fork scenario, adapted from `research/stock-floor` |
| `compare.py` | The repeatability check |
| `evidence/run1`, `evidence/run2`, `evidence/repeatability.json` | Two runs and their comparison |
