# research/stock-fork ported to the floor hook: floorBps 0 and 2500

`research/stock-fork/run.py` is the verified life cycle on a Robinhood Chain (4663) fork with real NVDA (stock is
currency1) and SPCX (stock is currency0) through a Safe 1.4.1. It only runs at commit `c5a04ce`: it uses the
nine-argument constructor and `hook.receipt`. This folder copies it (the original is not edited), ports it to the
current hook, and runs it on the same fork block and the same real hourly path as `research/stock-fork/evidence/run1`.
"Real path" means real archive price marks; each mark is replayed by one constructed swap per hour on local v4
pools, so fills and fees inside the range are constructed, not the real order flow. The window is the largest
96-hour rise of the week, chosen with hindsight to show an exercise; it is not an expected result.

- **floorBps 0** reproduces every token amount of the committed evidence exactly. Only gas, hashes, the hook address
  (and what is derived from it) and the hook's code size differ.
- **floorBps 2500**, same focal Safe transaction: the hook sells the range remainder **plus the 25 escrowed tokens**
  at the strike, so the spot top-up shrinks by 25 tokens. The holder saves 317.93 USDG more (NVDA) and 235.82 USDG
  more (SPCX) than at floorBps 0. It pays 18.46 / 16.49 USDG more premium. The writer is 273.79 / 208.46 USDG further
  behind a plain LP that holds the same floor in its wallet.

The rules were written down in `PREREG.json` before the script existed and before any run.

## Rerun

You need Foundry (`anvil`, `forge`, `cast`) and Python 3 (standard library only). Set `CHAINSTACK_RPC_4663` to an
archive endpoint for chain 4663. Never write the endpoint into a file in this repo. Then, from the repo root:

```sh
export FOUNDRY_OUT=<scratch>/out FOUNDRY_CACHE_PATH=<scratch>/cache UHI_FLOOR_ANVIL_PORT=18661
python3 research/stock-fork-floorhook/run.py --floor-bps 0    --out research/stock-fork-floorhook/evidence/floor0-run3
python3 research/stock-fork-floorhook/run.py --floor-bps 2500 --out research/stock-fork-floorhook/evidence/floor2500-run3

# floorBps 0 against the committed evidence (exit 0 = no difference outside gas / hashes / hook address / hook size / port)
python3 research/stock-fork-floorhook/compare_committed.py research/stock-fork/evidence/run1 \
  research/stock-fork-floorhook/evidence/floor0-run3 research/stock-fork-floorhook/evidence/vs-committed-floor0-run3.json
# repeatability (exit 0 = only local block hashes differ)
python3 research/stock-fork-floorhook/compare.py research/stock-fork-floorhook/evidence/floor2500-run1 \
  research/stock-fork-floorhook/evidence/floor2500-run3 research/stock-fork-floorhook/evidence/repeatability-run3.json
# side-by-side numbers
python3 research/stock-fork-floorhook/summary.py research/stock-fork-floorhook/evidence/floor0-run1 \
  research/stock-fork-floorhook/evidence/floor2500-run1 research/stock-fork-floorhook/evidence/summary.json
```

- **Endpoint and port.** `forklib.py` is copied from `research/stock-floor`. It reads the URL only from the environment
  variable and never prints or writes it. Anvil binds `127.0.0.1:18661`, or the port in `UHI_FLOOR_ANVIL_PORT`.
- **Archive reads.** The hourly marks come from `cache/`, a copy of `research/stock-fork/cache/` (gitignored). Without
  the cache, `path.py` fetches them again with read-only calls. The fork itself still needs the endpoint.
- **Build.** The hook, the lens and the two v4 test routers are built with the default profile (optimizer runs 800,
  `via_ir` off) into `$FOUNDRY_OUT`. The hook's runtime is 23,576 B, and `deployedBytecode` has SHA-256
  `ac26f01d61a4d36191742bdaf09daef3293ab647746c6a39522ca617644ebc78`.
- **Time.** One run (both tokens, one fork) takes about 55 s.

## What the port changes

| | `research/stock-fork` (c5a04ce) | here |
|---|---|---|
| Constructor | 9 arguments | 10 arguments: `..., minLotQuote 1e6, floorBps` |
| Receipt | `hook.receipt(1)` after the bid (read, never used) | `RangeCallExerciseLens.receipt(hook, 1)`, which decodes `hook.seriesSlots(1)`. It is read after the deposit, after the bid, at the decision, after the focal exercise and after the redemption, and checked against the events. |
| Deposit check | writer paid = plain LP paid | writer paid = plain LP paid + `ceil(rangeBase × floorBps / 10000)`, and the lens escrow equals that amount |
| Writer identity | writer = (plain stock − bought, plain USDG + premium + strike − claim) | the same, plus `floorIn` stock. With floorBps 0 it is the committed identity. |
| Writer vs plain LP | (writer − plain) at the mark | (writer − plain − floorIn stock held) at the mark. With floorBps 0 it is the committed number. |
| New fields | | only under the top-level key `port` |

The holder rule is unchanged. The holder wants the lot's range base `base0` (from the `Sold` event). It exercises
everything `quote(1).baseNow` offers through the lens calldata. That amount is now the range remainder plus the
escrow. The holder tops up the rest on the hookless twin. The control is a cash-only exercise (`baseToBuy` 0) plus an
all-spot buy, in one Safe transaction. With a floor, the cash-only exercise forfeits the floor to the LP pot.

## Results

### floorBps 0 against the committed evidence (`evidence/vs-committed-floor0-run1.json`, same for run2)

| File | Leaves compared | Token amounts and every other field | Gas | Hashes | Hook address and derived | Hook size | Anvil port |
|---|---|---|---|---|---|---|---|
| NVDA.json | 3,150 | **identical** | 114 | 312 | 7 | 1 | 0 |
| SPCX.json | 2,400 | **identical** | 89 | 237 | 7 | 1 | 0 |
| fork.json | 43 | identical | 0 | 0 | 0 | 0 | 1 (18463 → 18661) |

Each file gains exactly one key: `port`. No committed key is missing.

| Field (committed → port, floorBps 0) | NVDA | SPCX |
|---|---|---|
| Hook | `0x4071…2040` → `0x1eab9684734c01ef8e22926758cb40ce7a182040` | `0xfd36…2040` → `0x5bec941be6f19daa68dcd93507b19b39f4762040` |
| Hook runtime | 24,495 B → 23,576 B | 24,495 B → 23,576 B |
| Focal Safe tx gas | 684,262 → 590,709 | 692,332 → 598,819 |
| Cash + spot Safe tx gas | 578,878 → 525,859 | 587,858 → 534,881 |
| Bid (Safe tx) | 335,650 → 290,617 | 335,646 → 290,691 |
| `openSeries` / `deposit` / `redeem` | 147,846 → 125,410 / 264,525 → 267,509 / 149,353 → 151,537 | 148,521 → 126,085 / 244,509 → 247,493 / 151,372 → 153,556 |
| Failing exercise batch (maxStrike −1, minBase +1) | 232,227 → 259,123; 232,274 → 259,158 | 229,222 → 256,160; 229,257 → 256,195 |
| Failing router batch | 674,866 → 581,313 | 673,295 → 579,782 |
| Hooked-pool path swaps | −22 gas each (91 swaps) | −22 gas each (66 swaps) |
| Hook deploy | 5,429,486 → 5,231,884 | 5,429,485 → 5,231,883 |

The amounts that match exactly include:

- **NVDA:** premium 73.847763, range 20.257560155052575831 + spot 79.74243984508281688, strike 2,991.950981, claim
  457.220658, net 15,295.626124 against cash + spot 15,559.737115, saving 264.110991, writer − plain LP −620.184294
  USDG.
- **SPCX:** premium 65.957553, saving 295.572394, writer − plain LP −517.137829.
- Every path-replay delta, the lifecycle conservation sums and the funding.

### floorBps 2500: the same focal Safe transaction with the floor (`evidence/summary.json`)

| | NVDA, floorBps 0 | NVDA, floorBps 2500 | SPCX, floorBps 0 | SPCX, floorBps 2500 |
|---|---|---|---|---|
| Hook | `0x1eab…2040` | `0x06ebf2c0479d377885410f2328595d761fab2040` | `0x5bec…2040` | `0x13f6843f5beeed5fa6c2d9f8dc4cdd4fa40a2040` |
| Escrowed floor | 0 | 25.000000000033848178 | 0 | 25.000000000034003378 |
| Premium (bp of range notional) | 73.847763 (50.0) | 92.309705 (62.5) | 65.957553 (50.0) | 82.446940 (62.5) |
| Want (range `base0`) | 100.000000000135392711 | same | 100.000000000136013510 | same |
| From range | 20.257560155052575831 | same | 30.748578368949606172 | same |
| From floor | 0 | 25.000000000033848178 | 0 | 25.000000000034003378 |
| From spot (twin) | 79.74243984508281688 | 54.742439845048968702 | 69.251421631186407338 | 44.25142163115240396 |
| Strike: range part / floor part | 2,991.950981 / 0 | 2,991.950981 / 3,692.388122 | 4,056.201816 / 0 | 4,056.201816 / 3,297.877521 |
| Claim | 457.220658 | 457.220658 | 306.421273 | 306.421273 |
| Spot USDG in | 12,760.895801 | 8,750.582411 | 9,778.707447 | 6,245.005305 |
| Focal net USDG | 15,295.626124 | 14,977.700856 | 13,528.487990 | 13,292.663369 |
| Cash + spot net USDG | 15,559.737115 | 15,559.737115 | 13,824.060384 | 13,824.060384 |
| Holder saving vs cash + spot | 264.110991 | **582.036259** | 295.572394 | **531.397015** |
| Saving − own premium | 190.263228 | 489.726554 | 229.614841 | 448.950075 |
| Writer − (plain LP + held floor) at the mark | −620.184294 | **−893.972995** | −517.137829 | **−725.597141** |
| Focal / cash Safe tx gas | 590,709 / 525,859 | 576,626 / 511,760 | 598,819 / 534,881 | 585,593 / 520,782 |
| Focal tx | `0xe591c046…af79a` | `0x16bc2ae4…a3517` | `0xb6558309…c608d` | `0x429a68ef…c90f` |

- **Holder.** For each of the 25 floor tokens, the holder pays the strike instead of the spot price.
  - NVDA: 147.695525 instead of 160.412536 USDG per token (mark 159.385551).
  - SPCX: 131.915101 instead of 141.348086 (mark 140.913049).
  - The extra saving equals spot avoided minus floor strike, exactly in raw units: NVDA 4,010.313390 − 3,692.388122 =
    317.925268; SPCX 3,533.702142 − 3,297.877521 = 235.824621.
  - After the extra premium: +299.463326 (NVDA) and +219.335234 (SPCX) against floorBps 0.
- **Writer.** Against floorBps 0, the writer is −273.788701 (NVDA) and −208.459312 (SPCX). That is the extra premium
  plus the floor strike minus the floor's value at the exact closing mark (−273.788702 and −208.459312; the writer
  figures are rounded to 6 dp each).
- **Who pays the gap.** The holder gains more than the writer loses: 25.674625 and 10.875922 USDG. This is the price
  impact on the twin's background liquidity that the smaller top-up no longer pays. That LP is outside this
  comparison.
- **What does not change.** Claim, range remainder, range strike, `base0` and the cash + spot control are identical
  across floor settings. The claim is on the range alone, and the twin never sees the hook.

### Checks at floorBps 2500 (both tokens, both runs)

- The lens quote equals execution in raw units: `baseBought`, claim and strike, and the strike equals
  `quote(1).strikeForAll`.
- The V4Quoter amount equals the executed top-up input.
- The lens receipt after the focal exercise shows escrow 0, `baseBought` = range + floor, `strikePaid` and
  `claimFunded` as in `Exercised`, and status Exercised (3).
- **Conservation** for the focal tx, the control tx and the whole lifecycle:
  - every party's per-token deltas sum to 0;
  - every delta equals the net of its Transfer logs;
  - no address outside the parties appears.
  - NVDA: blocks 129,185,080–129,185,277, 377 Transfer logs. SPCX: blocks 129,185,284–129,185,431, 277 logs. These are
    the same as at floorBps 0.
- The three failing one-atom batches all have status 0, no logs and the state unchanged.
  - NVDA gas: 572,030 (router), 271,700 (maxStrike), 271,747 (minBase).
  - SPCX gas: 571,356, 268,773, 268,796.
- All four hooks end in `2040`. Each deployed runtime equals the artifact outside immutables (23,576 B).

### Repeatability

`run1` against `run2`, for each floor setting (`evidence/repeatability-floor0.json`,
`evidence/repeatability-floor2500.json`):

- `fork.json` is byte-identical.
- `NVDA.json` differs in 206 local block-hash fields and `SPCX.json` in 156. Nothing else differs, including
  transaction hashes, amounts and gas.

## Caveats

- **Same selected path as `research/stock-fork`.** It is the largest 96-hour rise in a 7-day window, so it is
  favourable to exercise. It is not a random window.
- **The holder rule is fixed.** It always takes the floor. The floor pays off here because the decision mark is
  above the strike, as it was in the committed run. Below the strike, the floor would cost the holder.
- **Higher premium at floorBps 2500.** The auction bounds include the floor (reserve on notional +
  `strikeQuote(escrow)`, start capped at `capQuote(base0 + escrow)`). Bidding at the same moment pays 62.5 bp instead
  of 50 bp of range notional.
- **`writerMinusPlainAtMarkUSDG` at floorBps 2500.** It credits the plain LP with holding `floorIn` stock. At
  floorBps 0 this is the committed metric.
- **`inventoryInRange` and `hookQuote.baseNow` include the escrow at floorBps 2500.** The range-only part is in
  `port.decision.rangeRemainder`.
- **Gas** is local Anvil gas at 0.1 gwei. Robinhood Chain L1 data fees are not modelled.
