# RangeCall escrowed floor on a Robinhood Chain fork, with real stock tokens

This folder shows the one thing the escrowed floor adds, on a private fork of Robinhood Chain (4663) with the
official Uniswap v4 PoolManager (`0x8366a39cc670b4001a1121b8f6a443a643e40951`) and the real NVDA, SPCX and USDG
token contracts.

Public swaps along the **real** price path of 2026-11-23 sweep the range and knock the series out. After that:

- **Hook A** (`floorBps = 2500`): the holder still takes the escrowed **25.000000000033971108 NVDA** physically at the
  strike ($138.262796), plus the same cash claim.
- **Twin hook B** (`floorBps = 0`), same fork, same ticks, same swaps: `claim()` pays the same cash and **0 NVDA**.

The second token order (SPCX, where the stock is currency0) gives the same mechanics: 25.000000000034013623 SPCX
against 0.

Everything here is local: chain id 31337, Anvil, no transaction sent to any public network.

## Rerun

You need Foundry (`anvil`, `forge`, `cast`) and Python 3 (standard library only). Set `CHAINSTACK_RPC_4663` to an
archive endpoint for chain 4663. Never write the endpoint into a file in this repo. Then, from the repo root:

```sh
python3 research/stock-floor/run.py --out research/stock-floor/evidence/run3
python3 research/stock-floor/compare.py research/stock-floor/evidence/run1 research/stock-floor/evidence/run3 \
  research/stock-floor/evidence/repeatability-run3.json
```

How the script handles setup:

- **Endpoint.** It reads the URL only from that environment variable. `UHI_4663_RPC_VAR` can name a different
  variable. The URL is never printed or written: Anvil gets it through a temporary `foundry.toml`, and error text is
  redacted.
- **Port.** Anvil binds `127.0.0.1:18481`, or the port in `UHI_FLOOR_ANVIL_PORT`. The script refuses a busy port.
- **Build.** It compiles the hook, the lens and the two v4 test routers with the default profile (optimizer runs 800,
  `via_ir` off, the size-checked settings). Output goes to `research/stock-floor/cache/forge-out` unless
  `FOUNDRY_OUT` and `FOUNDRY_CACHE_PATH` are set. The evidence runs set both to a scratch directory. The hook artifact
  is byte-identical to the `rangecall`-profile build: runtime 23,576 B, same SHA-256 of `deployedBytecode`.
- **Archive reads.** About 600 read-only calls, cached in `cache/` (gitignored). A run takes about 40 s once the
  cache exists and about 2.5 min without it.

`compare.py` exits 0 when the only fields that differ are local Anvil block hashes. `run1` and `run2` were compared
this way (`evidence/repeatability.json`):

- `fork.json` is byte-identical.
- `NVDA.json` and `SPCX.json` each differ in 125 local block-hash fields and nothing else.
- Every transaction hash, amount, gas figure and address is identical.

## Setup

| Item | Value |
|---|---|
| Fork | 4663 block 120,990,887 (2026-11-22T23:59:59Z). This is the last block before the 2026-11-23 term and the term's `openingBlock` in `research/stock-replay`. One fresh fork per token. |
| Term | Picked because `research/stock-replay/results/02-terms.csv` records a cap latch on that day for both NVDA (cap block 121,457,952) and SPCX (cap block 121,479,555). It is a selected day, not a random one. |
| Tokens | NVDA `0xd0601ce1…9eec` (stock is currency1) and SPCX `0x4a0e65a3…5eea` (stock is currency0), quoted in USDG `0x5fc5360d…1d168`. Both stocks have 18 decimals; USDG has 6. |
| Real price source | The v3 0.05% pools: NVDA `0xd4eb2120…a3`, SPCX `0xc6128433…29` |
| Range | The stock-replay rule: strike edge 200 ticks above the opening price, cap 690 ticks above it, width 490. NVDA ticks [226,540, 227,030], strike $138.262796, cap $145.206046, open $135.475746. SPCX ticks [−227,340, −226,850], strike $134.042611, cap $140.773933, open $131.358245. |
| Pools | Three pools, all at the real opening `sqrtPriceX96`: hook A's pool, hook B's pool and a hookless plain pool. Fee 500. Tick spacing 5 for NVDA and 2 for SPCX, the first free hookless spacing that divides 10. Each pool gets the same background liquidity: the real pool's active liquidity at the opening block, spread uniformly over a band. |
| Lot | 100.000000000135884431 NVDA and 100.000000000136054490 SPCX of range base, the same liquidity in all three pools. Writer A also escrows `ceil(base × 2500 / 10000)`, which is 25.000000000033971108 NVDA and 25.000000000034013623 SPCX. |
| Schedule | Auction 01:00 to 02:00 UTC, reserve 20 bp, expiry 2026-11-24T00:00:00Z. One Safe 1.4.1 (SafeL2) buys both rights in one MultiSendCallOnly transaction at the real 01:59 bid mark. |
| Path | REAL sampled path, not constructed: end-of-block `slot0` of the real pool at the opening block, every whole UTC hour, the 01:59 bid block, the replay's cap block and the block before it, and the last block before 23:59 UTC (the decision block). That is 28 marks, 27 of them replayed (the opening mark is the starting price). Each mark is replayed by one trader swap per pool, with `sqrtPriceLimitX96` set to the real price. The local tick equals the real tick at every mark. |
| Knock-out | NVDA: the replay's cap block ends 36 ticks inside the range, because its crossing happened inside the block. The first mark beyond the cap is 14:00 UTC (block 121,460,230), and both hooks knock out inside the trader's swap to that price. SPCX: the cap block itself ends on the cap tick (14:32:15 UTC, block 121,479,555), and both hooks knock out in the swap to that price. In both cases the knock-out swap's `BalanceDelta` equals the plain pool's. |

## Results (evidence/run1)

All amounts are raw units unless they carry a `$`. Gas is local Anvil gas. Transactions marked "Safe tx" include
Safe 1.4.1 overhead.

### Focal: floor exercised after the knock-out (23:59 UTC decision block, about 10 h after the NVDA knock-out)

Call: `exerciseWithMinBase(1, e, e, claimFunded, strikeQuote(e), "")`, with the bytes produced by
`RangeCallExerciseLens.prepareExerciseWithMinBase`.

| | NVDA (currency1) | SPCX (currency0) |
|---|---|---|
| Focal tx (Safe tx) | `0xa6c561069995cf51d3150c304b197bee28dda4228ed00e0c8977b75e3e6a4dfd`, 280,473 gas | `0x0de8ac687fcd21c4cf9ba32a1413aa91708895bd48e9330197601d2859785530`, 282,382 gas |
| Stock delivered to the Safe | 25.000000000033971108 | 25.000000000034013623 |
| Strike paid / claim received | 3,456.569891 / 342.910202 USDG | 3,351.065270 / 332.443579 USDG |
| Lens quote = execution (`Exercised` event) | yes, exact in raw units | yes |
| Events | `FloorSettled(1, e, 0)`; status stays `KnockedOut`; escrow becomes 0; the right is burned | same |
| ERC-20 Transfers | PoolManager→Safe 25.000000000033971108 NVDA; Safe→PoolManager 3,113.659689 USDG | PoolManager→Safe 25.000000000034013623 SPCX; Safe→PoolManager 3,018.621691 USDG |
| ERC-6909 in the PoolManager | hook A burns e NVDA claims and 342.910202 USDG claims, mints 3,456.569891 USDG claims | same pattern |
| Balances | Safe [0, 43,495.774524] → [25.0…, 40,382.114835]. Hook A ERC-20 0 → 0. PoolManager −e NVDA, +3,113.659689 USDG | Safe [0, 42,168.765396] → [25.0…, 39,150.143705] |
| Conservation (per token, over all parties) | sum 0, every delta matches the Transfer logs, no outside address | same |

### Control: `claim()` on twin B, from the same parent block

| | NVDA | SPCX |
|---|---|---|
| Control tx (Safe tx) | `0xdcf7893469fa18bb94eeef864ad221de9290e8240298224d8bf4e7be3e496af0`, 131,458 gas | `0xfe2e5d3d1333a08cc15cd94adc2cdc02630154537b15f9d51ce60517eae32812`, 131,484 gas |
| Received | 0 stock, 342.910202 USDG | 0 stock, 332.443579 USDG |

Two more branches from the same parent:

- **`claim()` on hook A.** It pays the same cash and forfeits the floor: `FloorSettled(1, 0, e)`.
- **The holder does nothing.** At expiry, writer A's first `redeem` releases the floor: e of stock back, plus the
  USDG pot.

### Failing transactions, same parent

- **The focal call with `maxStrike` one atom low** (Safe tx, `safeTxGas = 0`): status 0, Safe error GS013, no logs.
  - NVDA: `0x7eb4e977…3eed`, 110,920 gas. SPCX: `0x4dcb38c1…884c`, 110,820 gas.
  - The inner call's revert data is `0x45ee963b`, which is `StrikeAboveMax()`.
  - The state afterwards equals the parent: Safe balances and nonce, both rights, both phases, both lens receipts
    (escrow still e), the writers, the hook claims, the hook ERC-20 balances, the PoolManager balances and all three
    pools' `slot0`.
- **Writer A `redeem` while the floor is pending, before expiry:** status 0, revert data `0x8d8cd0fa`, which is
  `FloorPending()`. The state is unchanged.

### Holder vs the cash-only twin, at the 23:59 mark

The floor is bought at the strike, so it is worth `e × (mark − strike)` to the holder. That is positive only above
the strike.

| | NVDA | SPCX |
|---|---|---|
| Mark at 23:59 (real) | $165.279538, 22.0% above open | $133.823796, below the strike $134.042611 |
| Focal minus control at the mark | **+675.418550 USDG** | **−5.470362 USDG** |
| Premium A − premium B | 7.247274 USDG (36.236375 vs 28.989101; 26.21 bp vs 20.97 bp of the range notional, because A's auction bounds include the floor) | 7.026066 USDG (35.130335 vs 28.104269) |
| After premiums | +668.171276 USDG | −12.496428 USDG |

The 23:59 decision time is the stock-replay rule, fixed before the run. For SPCX a rational holder would not
exercise at that mark: the price had fallen back below the strike after the knock-out. The transaction is shown
because it proves delivery in the currency0 order. It is not a gain.

### Below the cap: live exercise takes the range remainder plus the floor

From one parent at the last in-range mark before the knock-out:

- NVDA: the replay's cap block, 13:56:03 UTC, $144.678065.
- SPCX: the block before its cap block, 14:32:15 UTC, $140.569068.

| | NVDA | SPCX |
|---|---|---|
| Hook A takes (Safe tx) | 32.350468721192838577 = remainder 7.350468721158867469 + floor e. Strike 4,472.866245, claim 293.816279. `0xba2b135e…d6a6`, 415,952 gas | 27.937067084562365987 = 2.937067084528352364 + e. Strike 3,744.757410, claim 312.974194. `0x44670d6f…fc77`, 417,078 gas |
| Twin B takes | 7.350468721158867469, strike 1,016.296355, same claim. `0x84021e2e…d10d`, 412,927 gas | 2.937067084528352364, strike 393.692140, same claim |
| A − B at the mark (each side rounded to 6 dp first; exact values are 160.381729 and 163.161436) | +160.381728 USDG | +163.161437 USDG |
| Lens quote = execution, conservation | yes, sum 0 for both tokens | yes |

### Writers vs a plain LP at identical ticks, after expiry, at the same mark

- **Writer A** put in range + floor. It is compared with a plain LP that holds the same range in the hookless pool
  and keeps the floor amount of stock in its wallet.
- **Writer B** put in the range only. It is compared with the plain LP alone.
- **Exact identity:** writer A and writer B receive the same stock. Their USDG differs by exactly
  (premium A − premium B) + the floor's strike.

| At the mark | NVDA | SPCX |
|---|---|---|
| Writer A − (plain LP + held floor) | **−982.092377 USDG** | +54.902952 USDG |
| Writer B − plain LP | **−313.921101 USDG** | +42.406524 USDG |
| Writer A − writer B | −668.171276 USDG (the mirror of the holder's gain after premiums) | +12.496428 USDG |

Why the signs differ:

- **NVDA** ran 22% up and stayed above the cap. The writers lose: the premium does not cover the claim, and writer A
  also sold 25 NVDA at $138.26 that were worth $165.28.
- **SPCX** went back below the strike after its knock-out:
  - the plain LP's range bought the stock back, ending with 100.053 SPCX and 7.32 USDG;
  - the knocked-out writers kept the USDG they got at the cap;
  - writer A also sold the floor above the mark.

This is one selected day per token. It is not evidence about the average writer. `research/stock-replay` has the
130-day replay.

### Conservation over the whole lifecycle

From just after funding to the last redemption on the focal branch, read with `eth_getLogs` on the fork:

- NVDA: local blocks 120,990,895–120,990,997, 178 Transfer logs.
- SPCX: the same block range, 179 logs.

For both tokens the balance deltas sum to 0, every party's delta equals the net of its Transfer logs, and no
address outside the listed parties appears.

### Contracts

| | NVDA | SPCX |
|---|---|---|
| Hook A (floor 2500) | `0xf7f0c59c945c09501a84a5490249570c276d2040` | `0x07f2c0bdea47af1d5b863314ed83de0226ee2040` |
| Hook B (floor 0) | `0x114c5ae994e3209334790127cb41dda09fdb2040` | `0xa486fbdd737be523f9dfceadad3e5cf0cae32040` |

- All four hooks end in `0x2040` (`beforeInitialize` and `afterSwap`) and are CREATE2-deployed through
  `0x4e59b448…956c`.
- Runtime is 23,576 B. It equals the compiled artifact outside immutables, which the script checks.
- The knock-out trader swap costs 358,210 gas on a hooked NVDA pool and 233,370 on the plain pool. For SPCX it is
  355,970 and 229,972.

## What is real and what is local

**Real (chain 4663):**

- The state at block 120,990,887, read through the archive endpoint.
- The PoolManager, StateView, SafeL2 1.4.1, SafeProxyFactory 1.4.1, MultiSendCallOnly 1.4.1 and the CREATE2 deployer.
  Their code sizes and keccaks are in `fork.json`.
- The NVDA, SPCX and USDG token contracts.
- The price marks.
- The background depth level.

**Local:**

- Chain id 31337.
- Accounts from `anvil --mnemonic-seed-unsafe 4663023`.
- Token funding through `anvil_dealERC20`, which writes the balance slot. Nobody is impersonated.
- The hooks, lens, test routers and the three pools.
- The uniform background liquidity shape.
- Every trade.
- Timestamps: each mark's three swaps land in the 2 s up to that mark's real timestamp, or a few seconds after it when
  two marks share one timestamp (the cap block and the block before it). The bid is at 01:59:02.

## Caveats

- **Selected path.** The day was chosen because it knocked out. Moves between marks and inside blocks are not
  replayed. The NVDA knock-out is at the 14:00 mark, about 4 minutes after the real intra-block cap crossing.
- **Economics.** The floor changes who gets the shares after a sweep. It does not change the zero-sum economics
  without price impact: on NVDA the holder's +668 USDG after premiums is writer A's −668 against writer B.
  - The floor earns no swap fees.
  - Hook A's auction start price is capped at `capQuote(base0 + escrow)`, but the floor's upside is not capped.
- **One holder for both rights.** The same Safe holds both rights, so its balances include both premiums. Each
  comparison above is between branches from one parent block.
- **Repeated transaction hashes.** Sibling branches can show the same transaction hash. For example, writer A's
  pending-floor `redeem` and its later successful `redeem` are the same signed transaction (same sender, nonce and
  calldata) mined on different branches. The `label` key in `receipts` tells them apart.
- **Gas.** It is local Anvil gas at 0.1 gwei. Robinhood Chain L1 data fees are not modelled.
