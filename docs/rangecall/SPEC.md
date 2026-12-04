# RangeCall — build specification

Status: specification, revision 4, implemented. Revision 2 was revised after three reviews; every
finding and its decision is listed in section 12. Revision 3 added the escrowed floor. Section 0
states it in full and lists the earlier text it superseded. On 2026-12-04 sections 1–10 were brought
in line with the code; section 0 remains the summary of the floor change. Revision 4 (2026-12-04,
owner decision) changes when the floor leaves the range: at the sale, not at the deposit. Section 0.7
lists what changed; sections 0–10 already state the revision 4 rules. `PROGRESS.md` tracks the
revision 2 build; `RESULT.md` reports revisions 2 and 3, and its floor figures were measured with the
floor taken at the deposit (§0.7).

RangeCall is a Uniswap v4 hook. LPs place base tokens in a hook-owned sell range above the price and the
hook auctions one transferable purchase right over that range. Every deposited token is in the range
until the right is sold; the sale moves the floor's share out of the range. The rest stays in the pool,
serving swaps and earning fees, until the right is exercised, the range is completely filled, or the
right expires.

Checked against the pinned libraries:

| Library | Path | Commit |
| --- | --- | --- |
| v4-core | `lib/v4-periphery/lib/v4-core` | `59d3ecf5` |
| v4-periphery | `lib/v4-periphery` | `c6e4754d` |
| forge-std | `lib/forge-std` | `v1.17.0` |

Compiler `0.8.26`, EVM `cancun`, optimizer on, **no via-IR**. Build and test only with
`FOUNDRY_PROFILE=rangecall forge build` and `FOUNDRY_PROFILE=rangecall forge test`.

Words used throughout:

| Word | Meaning |
| --- | --- |
| base | The token the LPs sell. It is `currency0` or `currency1` of the pool, fixed per hook deployment. |
| quote | The other token of the pool. Premium, strike and claims are paid in quote. |
| price | Quote per base, in raw token units. It rises when swappers buy base from the pool. |
| series | One sell range, one auction, one right, one expiry. |
| strike, `K1` | The price at the edge of the range nearest to the current price. |
| cap, `K2` | The price at the far edge of the range. |
| right | An ERC-6909 token of supply one issued by the hook for a sold series. Its owner is the holder. |
| pot | An amount of ERC-6909 PoolManager claims the hook holds for someone (LPs or the holder). |
| closure | The moment a series stops being a position in the pool: exercise, knock-out, or `close`. |
| `u` | The rounding unit `strikeQuote(1)` (§6.3): the quote price of one base wei at K1, rounded up. Every tolerance in this document is a small multiple of `u`. |

Source references of the form `PoolManager.sol L104` or `libraries/Hooks.sol L131` are relative to
`lib/v4-periphery/lib/v4-core/src/`. References that start with `src/` or `test/` are relative to
`lib/v4-periphery/lib/v4-core/`.

---

## 0. Revisions 3 and 4: the escrowed floor

A curator's hook is deployed with a floor share. LPs deposit into the range only. When the right is
sold, the same call moves that share of the liquidity out of the range, and from then on the hook holds
its base as PoolManager claims **outside the pool**, so swaps never reach it. Before the sale there is
no floor: every deposited token is in the range, and no token is set aside for a right nobody has
bought. The holder can buy the floor at `K1`:

- together with the range in a live exercise;
- alone after a knock-out, until expiry.

`claim()` takes the knock-out cash and gives the floor up to the LPs. The floor is the only firm
delivery, and it is firm only until expiry. The range part still depends on swaps.

### 0.1 Interface changes

| Item | Revision 3 |
| --- | --- |
| Constructor | Tenth and last argument `uint16 floorBps_`. Reverts `InvalidFloor()` if it is above 10,000. Stored as `uint16 public immutable floorBps`. The floor is in bps of the base the sale leaves in the range, so 2500 makes the floor 20% of all base deposited. `floorBps = 0` reproduces revision 2 apart from gas. |
| `Series` | `uint128 escrow` is appended as storage slot s13. It is the floor base still owed to the holder, held as the hook's ERC-6909 claims; 0 before the sale and once settled. `uint128 floorLiquidity` shares slot s13: the liquidity the sale moved out of the range, 0 before the sale. `liquidity` stays the total of the LP shares; from the sale on the pool position holds `liquidity − floorLiquidity`. The raw `sstore` of `openSeries` is unchanged. |
| Views | New `seriesSlots(uint256 id) returns (bytes32[14])`. Removed from the hook: `records`, `record(address)`, `lpVsPlain(uint256)`, `receipt(uint256)` and every Record write. `receipt(IRangeCall hook, uint256 id)` is now on `RangeCallExerciseLens`. It decodes `seriesSlots`, through the internal library `RangeCallReceipts.read`, and `Receipt` gains `uint256 escrow` and `uint128 floorLiquidity` as its last fields. `quote()` stays on the hook. |
| Errors | New `InvalidFloor()` and `FloorPending()`. |
| Events | New `FloorSettled(uint256 indexed id, uint256 baseBought, uint256 toLps)`. `Deposited.baseIn`, `Withdrawn.baseOut` and the return values of `deposit` and `withdraw` are the range amounts, as in revision 2. The sale emits no event of its own for the floor: the PoolManager's `ModifyLiquidity` shows the removal, and `escrow` and `floorLiquidity` are in the series slots. |
| Curator record | No longer stored. It can be rebuilt from `SeriesOpened`, `Sold`, `Exercised`, `KnockedOut` and `Closed` plus the series slots; the test fixture's `_tally` does this. An `Exercised` event on a series whose stored status is still `KnockedOut` is a floor exercise. The fold counts that series once, as knocked out, and adds only its base bought, its strike and its floor term against a plain LP. |
| Exercise ABI | Both `exercise` (five arguments) and `exerciseWithMinBase` are kept. |

### 0.2 Rules

With `e = escrow`, and `x, y, feeBase, feeQuote` from §6.2:

1. **Deposit and withdraw.** As in revision 2: the LP pays or receives the range amount and nothing
   else. All of a deposit goes into the range; `escrow` and `floorLiquidity` are 0 until the sale.
   `maxBase` and `LotTooLarge` bound `baseOf(liquidity)`, which is now everything the series holds.
2. **The split.** A sale of a series with `liquidity` shares splits it:
   - `floorLiquidity = floor(liquidity × floorBps / (10_000 + floorBps))` leaves the range;
   - `liquidity − floorLiquidity` stays, and `base0 = baseOf(liquidity − floorLiquidity)`;
   - `e = baseOf(floorLiquidity)` is the floor.

   So the floor is `floorBps` of the base left in the range, up to rounding: at most one liquidity unit,
   in the range's favour. `base0 + e <= baseOf(liquidity)`, and the difference is at most one wei.
3. **Sale (`bid`).**
   - The auction bounds are
     `auctionBounds(notionalQuote + strikeQuote(e), capQuote(base0 + e), reserveBps, AUCTION_START_MULTIPLE)`,
     on the split of rule 2 (§6.6). `base0`, `notionalQuote`, the minimum lot (`LotTooSmall`) and the
     `Sold` event are the range the sale leaves.
   - Inside one unlock the hook removes `floorLiquidity` from the position (skipped when it is 0) and
     then the bidder pays the premium. The removal must return exactly `e` base, no quote and no fees;
     otherwise the call reverts with `UnexpectedDelta` before any token is moved, and with it the
     right. The hook mints `e` base claims and sets `escrow = e`. The premium is pulled last, so the
     quote token is not called between `_goLive` and the removal.
   - The stale rule already guarantees an all-base removal: a bid needs an untouched range and the
     price at least 50 ticks below the strike. The check restates it and cannot be reached by a public
     call (the harness reaches it).
   - `liquidity` is not reduced. It stays the denominator of every pro-rata payout (I25).
4. **`quote()`.**
   - `Open` and `Auction`: the split of rule 2. `baseNow = base0 + e`, `claimNow = 0`,
     `strikeForAll = strikeQuote(baseNow)`, and in `Auction` the price of rule 3.
   - `Live`: `claimNow` comes from the range-only `x`. Then `baseNow = x + e` and
     `strikeForAll = strikeQuote(baseNow)`.
   - A `KnockedOut` series still reports zeros. The lens quotes the latched exercise.
5. **Live exercise (phase `Live`).**
   - Remove the range and compute the claim from the range `x, y` only (§6.4).
   - Then `x += e`: burn the escrow claims inside the same unlock and set `escrow = 0`.
   - `baseBought = min(baseToBuy, x)`, `lpBase = x − baseBought + feeBase`.
   - Everything else as §5.2. The status becomes `Exercised`.
6. **Latched exercise (status `KnockedOut`).**
   - *Gate:* the caller holds the right, `e != 0`, `!claimPaid` and `now < expiry`. Otherwise revert
     `WrongPhase(phase)`. With `floorBps = 0` a knocked-out right therefore still reverts
     `WrongPhase(KnockedOut)`, exactly as in revision 2.
   - *No release:* the watch entry was already freed by the latch.
   - *Effects:* burn the right; `claimAmount = claimFunded`; `baseBought = min(baseToBuy, e)`;
     `strikePaid = strikeQuote(baseBought)`.
   - *Guards:* the same four as a live exercise, in the same order: `ClaimBelowMin`, `StrikeAboveMax`,
     `BaseBelowMin`, `NothingToExercise`.
   - *Bookkeeping:*
     - `claimPaid = true`, store `baseBought` and `strikePaid`;
     - `lpBase += e − baseBought` and `unpaidBase += e − baseBought`;
     - `lpQuote += strikePaid` and `unpaidQuote += strikePaid − claimAmount`;
     - `escrow = 0`.
   - *Settlement:* burn `e` base claims and mint `e − baseBought`. Burn `claimAmount` quote claims and
     mint `strikePaid`. Then the shared tail of §7.6 runs: take, optional `onExercise`, pull.
   - *Events:* `Exercised(id, holder, baseBought, strikePaid, claimAmount, sqrtPriceX96 now)` and
     `FloorSettled(id, baseBought, e − baseBought)`.
   - *Unchanged:* status stays `KnockedOut`; `closedAt` and `closeSqrtPriceX96` stay as the latch
     wrote them.
7. **`claim()`.**
   - Pays `claimFunded` as before.
   - If `e != 0`, it releases the floor to the LPs: `lpBase += e`, `unpaidBase += e`, `escrow = 0`,
     and emits `FloorSettled(id, 0, e)`.
8. **`redeem()`.** Checks run in this order:
   - the status gate;
   - if `e != 0` (only possible while `KnockedOut`): revert `FloorPending()` before `expiry`; at or
     after `expiry`, release the floor exactly as `claim()` does;
   - `NoShares`.

   So every LP's pro-rata share is taken from the same final pot.
9. **`close` (`Void` → `Unsold`, `Lapsed` → `Expired`).** `lpBase = x + feeBase + e` and `escrow = 0`.
   Only `x + feeBase` is minted, because the floor is already claims. `Closed.lpBase` includes `e`. No
   `FloorSettled` is emitted. On an unsold series `e = 0`: nothing ever left the range, and `x` is the
   principal of the whole deposit, including whatever a swap that entered the range bought from it.
10. **The latch (§5.3)** is unchanged apart from the removed record update. `afterSwap`, the watch slot,
    the stale check and the right's transfer rule do not touch the escrow. A knocked-out right with
    its claim unpaid stays transferable, so the floor moves with it.

### 0.3 State machine additions

| # | From → To | Caller | Preconditions | Effects |
| --- | --- | --- | --- | --- |
| T9b | KnockedOut (stays) | holder: `exercise` / `exerciseWithMinBase` | `escrow != 0`, claim unpaid, `now < expiry`; guards of rule 6 | Rule 6; burn the right; `Exercised`, `FloorSettled` |
| T12 | KnockedOut (stays) | holder: `claim` | As revision 2 | As revision 2, plus rule 7 |
| T13 | any closed status (stays) | LP: `redeem` | As revision 2; `FloorPending` while `escrow != 0` and `now < expiry` | Rule 8, then as revision 2 |

In the phase table of §4.1, `KnockedOut` gains "exercise for the floor (holder, before `expiry`,
while the floor is pending)", and `redeem` there waits for `expiry` while the floor is pending.

### 0.4 Invariants restated and added

These rows replace the rows of the same number in §9. F1–F8 are new (F6 and F8 as of revision 4).

| # | Invariant |
| --- | --- |
| I3 | Custody. For base: `PoolManager.balanceOf(hook, base) >= Σ over series (escrow + unpaidBase)`. For quote: as in revision 2. Equality holds, with a zero ERC-20 balance, when nobody donated. |
| I9 | Conservation, exact. Quote: `y + feeQuote + strikePaid == claimFunded + lpQuote` after every closure step: live exercise, latch, latched exercise, `claim`, release at `redeem`. Base: `x + feeBase + escrowAtSale == baseBought + lpBase + escrow`, where `x` is the principal of the position as the closure removes it (after the sale, `liquidity − floorLiquidity`) and `escrowAtSale` is the escrow the sale fixed (0 for an unsold close). `escrow` is 0 before the sale, and afterwards 0 except on a live series and on a knocked-out series whose floor is pending. |
| I10 | Strike. `strikePaid == strikeQuote(baseBought)`. Live: `baseBought = min(baseToBuy, x + escrow)`, and the claim comes from the range only. Latched: `baseBought = min(baseToBuy, escrowAtSale)` and `claimAmount = claimFunded`. The holder's balances change by exactly `+baseBought` base and `claimAmount − strikePaid` quote (without a callback). |
| I11 | Pays once. A right pays by one live exercise, one latched exercise or one `claim`, and then no longer exists. A knocked-out right can be exercised only for a pending floor, before expiry, while its claim is unpaid. After a floor exercise or a `claim`, `exercise` and `claim` revert `NotHolder`. |
| I12 | Hard lapse. At `now >= expiry` the latched exercise also reverts `WrongPhase(KnockedOut)`, the first `redeem` releases the floor to the LPs, and the holder receives nothing from it. `claim` still pays `claimFunded` (I13). At `expiry − 1` the latched exercise still works. |
| I18 | Receipt. `receipt` is on the lens. For `floorBps = 0` the revision 2 amount identities against a shadow position still hold. With a floor, `lpVsPlain` values the floor bought after a knock-out at `closeSqrtPriceX96`, the knock-out price. Its reference is an LP that holds the post-sale range and keeps the floor's base outside the pool, not an LP that left the whole deposit in the range. It is not comparable with revision 2 figures. The curator record rebuilt from events equals the sum of the lens receipts, with a floor exercise after a knock-out counted once. |
| I22 | Liveness, as revision 2, with one exception. On a knocked-out series whose floor is pending, `redeem` waits until `expiry`, at most `MAX_TERM` after `auctionStart`, and the LP's base, quote and fees wait with it (`claimPremium` is not held back). A swap that reaches a cap tick never reverts because of the hook, at any `floorBps` up to 10,000 (tested with the widest range and a minimum lot). |
| I25 | Write-once fields, as revision 2, with one allowed change. `liquidity` is still fixed from `auctionStart`: the sale moves `floorLiquidity` out of the position without reducing it. On a `KnockedOut` series the closure fields may change exactly once, when `escrow` goes from pending to 0 (rule 6, 7 or 8). Then `lpBase + baseBought == lpBase_latch + escrow_latch` and `lpQuote == lpQuote_latch + strikePaid`. `claimFunded`, `feeBase`, `feeQuote`, `closeSqrtPriceX96` and `closedAt` are unchanged. |
| I26 | Push-proof exercise. With a floor, the full-purchase call needs `maxStrike >= strikeQuote(base0 + escrowAtSale)`; `notionalQuote` alone is too small. With that bound it cannot fail because of an earlier swap, since `strikeQuote` is monotone and `x <= base0`. The stateful run checks only `maxStrike = type(uint256).max` (F4). The tighter bound follows from monotonicity and is not separately tested. |
| F1 | Floor custody. The hook's base claims equal `Σ (escrow + unpaidBase)` plus donations, and each `escrow` equals a ghost ledger: the base the sale's removal returns by independent v4 math, zeroed where the floor settles. |
| F2 | Floor conservation. After the sale `escrow` stays fixed until settlement. For every closed series `x + feeBase + escrowAtSale == baseBought + lpBase + escrow`. `escrow == 0` after an exercise or a `close`. |
| F3 | Delivery bound. `baseBought <= x + escrowAtSale`, and `baseBought <= escrowAtSale` after a latch. `strikePaid == strikeQuote(baseBought)`. |
| F4 | The headline. Before `expiry`, after any swap sequence including a latch inside a third party's swap, the holder's `exerciseWithMinBase(id, max, escrowAtSale, minClaim, maxStrike)` succeeds. On a `Live` series it buys at least `escrowAtSale`. On a knocked-out series with the floor pending it delivers exactly `escrowAtSale` at `strikeQuote(escrowAtSale)`, plus `claimFunded`. Without a floor, or at or after `expiry`, the latched exercise reverts `WrongPhase(KnockedOut)`. |
| F5 | While the floor is pending before `expiry`, every LP's `redeem` reverts `FloorPending`. |
| F6 | Exact amounts. A deposit pays exactly `rangeIn` and a withdrawal returns exactly `rangeOut`, at any `floorBps`. A sale raises the hook's base claims by exactly `baseOf(floorLiquidity)` and lowers the position's liquidity by exactly `floorLiquidity = floor(liquidity · floorBps / (10,000 + floorBps))`, leaving `liquidity` unchanged. Checked inside the handler's deposit, withdraw and bid actions. |
| F7 | When `liquidity == 0`, or no LP has shares left, `escrow == 0`. |
| F8 | Sale-time floor. In status `PreSale` and `Unsold`, `escrow == 0` and `floorLiquidity == 0`. In every sold status `floorLiquidity == floor(liquidity · floorBps / (10,000 + floorBps))`. The pool position holds `liquidity − floorLiquidity` until the closure and nothing after it. A `bid` that reverts for any reason (an unpaid premium included) leaves the position whole. |

Where they are tested:

- `RangeCallInvariants.invariant_V1_I3_I6_I16_I24_I25` checks F1–F5, F7 and F8 after every call, through
  `RangeCallInvariantsFloor{2500,10000}Base{0,1}Test`. The handler checks F6.
- `RangeCallInvariantsFloor.test_V3_floorWalk_everySettlementPath` walks every settlement path.
- `RangeCallFloor.t.sol` holds the rule-by-rule unit tests, including
  `test_F_sale_movesTheFloorOutOfTheRange`, `test_F_sale_unpaidPremium_leavesTheFloorInTheRange`,
  `test_F_sale_rangeEnteredFirst_noFloorIsTakenOut`, `test_F_sale_removalThatIsNotAllBase_revertsWhole`,
  `test_F_unsold_everyTokenComesBackFromTheRange`, `test_F_void_theWholeDepositTraded`,
  `test_F4_latchInAThirdPartySwap_thenTheFloorAtTheStrike`,
  `test_F5_I13_latchExpiryRedeem_releasesTheFloor_claimStillPays`,
  `test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin` and
  `test_F_maxFloor_minLot_widestRange_latchNeverRevertsTheSwap`.
- `RangeCallExerciseLens.t.sol` (`RangeCallExerciseLensFloor*`) checks the lens quote against
  settlement.

### 0.5 Known limits added

These continue the list of §1.4.

12. From the sale on the floor earns no swap fees. After a knock-out its value to the holder grows
    without limit as the price rises, while the auction's start price is capped at
    `capQuote(base0 + escrow)`.
13. After a knock-out with the floor pending, every LP `redeem` waits until expiry. That is the whole
    payout, not only the floor. A holder who sits on the right, or a right sent to an unusable
    address, keeps LP funds in the hook for up to `MAX_TERM`.
14. `lpVsPlain` with a floor is a reporting estimate (I18), not a ledger value.
15. Floor rounding: `floorLiquidity` is rounded down, so the floor is at most one liquidity unit below
    `floorBps` of the range, and the split can leave one base wei in the pool as dust.
18. Before the sale the whole deposit is on offer to swaps. A swap that enters the range before the right
    is sold trades against all of it, including the share a sale would have set aside, and ends the
    auction (D9). An LP whose series goes void after a rally has sold more base than under revision 3,
    at the range's prices.
19. The sale changes the pool: `floorLiquidity` leaves the range in the buyer's transaction, so the depth
    of the range falls by that share (20% at `floorBps = 2500`) at the moment of the sale. The price is
    at least 50 ticks below the range then, so no swap in progress is affected.
16. A live exercise at `floorBps = 0` reads and clears slot s13, which revision 2 did not do.
17. Tools that read receipts need a hook with `seriesSlots`. Hooks deployed under revision 2 do not
    have it.

### 0.6 Earlier text this revision supersedes

| Where | Superseded text | Revision 3 |
| --- | --- | --- |
| §1.1, D14 | Receipts and the curator record in the hook | Receipt on the lens; record rebuilt from events (§0.1) |
| §3.1, §3.2, §3.4 | No `floorBps`, no `escrow`; the `records` mapping | §0.1 |
| §4.3 T1, T6–T11 | "record …" effects | No record writes |
| §5.1 | Nine constructor arguments | Ten (§0.1) |
| §5.2 `deposit`, `withdraw`, `exercise`, `claim`, `redeem`, `close` | Range-only amounts; a knocked-out right cannot be exercised | Rules 1, 2, 5–9 |
| §5.5 | `receipt`, `record`, `lpVsPlain` on the hook | §0.1 |
| §6.6 | `N`, `C` from `base0` | Rule 3 |
| §6.7 | `Record` struct | Removed; `Receipt.escrow` added |
| §9 | I3, I9, I10, I11, I12, I18, I22, I25, I26 | §0.4 |

---

### 0.7 Revision 4: the floor leaves the range at the sale

Owner decision, 2026-12-04. Under revision 3 every deposit pulled the floor on top of the range amount
and the hook held it outside the pool from the first deposit. Under revision 4 the LP deposits the
whole amount into the range and the sale takes the floor out of it. An LP who places 10 tokens at
`floorBps = 2500` has 10 tokens in the range until the right is sold; the buyer's transaction moves 2 of
them out as the floor and leaves 8.

What changed:

| Item | Revision 3 | Revision 4 |
| --- | --- | --- |
| Deposit | Pays `rangeIn + ceil(rangeIn × floorBps / 10,000)`; the floor is minted as claims | Pays `rangeIn`; all of it is liquidity |
| Withdraw | Returns the range amount plus a pro-rata share of the escrow | Returns the range amount |
| Sale | Moves no base | Removes `floorLiquidity` from the position and escrows its base, in the same unlock as the premium |
| `escrow` before the sale | The floor of the deposits so far | 0 |
| `maxBase` | Bounds the range part; the floor comes on top | Bounds the whole deposit |
| Minimum lot | On the range part of the deposit | On the range the sale would leave |
| `liquidity` | Equals the position's liquidity until closure | The LP shares; the position holds `liquidity − floorLiquidity` after the sale |
| Unsold or void series | The floor comes back unused | Nothing was set aside; the whole deposit was in the range |
| New storage | — | `floorLiquidity` (s13, packed with `escrow`) |

What did not change: everything after the sale. A series sold under revision 4 with total liquidity `L`
is, from the sale on, in the state a revision 3 series reaches with range liquidity
`L − floorLiquidity` and the same floor, up to the rounding of rule 2. The exercise, the knock-out, the
floor exercise, `claim`, `redeem` and `close` rules are the same text.

What this does not show: the floor figures in `RESULT.md`, in `README.md` and under `research/` were
measured on revision 3 hooks. They describe series after the sale, so the mechanism they measure is
unchanged, but none of them has been re-run on this revision, and the scripts that produced them size
their deposits for a floor pulled on top. Before the sale an untouched range earns nothing under either
revision, so the effect of revision 4 is on unsold and void series (limit 18) and on what the LP sees,
not on a fee measurement.

## 1. Scope and non-goals

### 1.1 What the proof of concept is

- **One hook deployment serves exactly one pool** and one direction (which currency is the base). The
  hook's constructor creates the pool. This removes every per-pool mapping and lets `afterSwap` trust the
  pool it is called for.
- Source files, all under `src/rangecall/`:

  | File | Content |
  | --- | --- |
  | `RangeCallHook.sol` | The hook: series, LP shares, the escrowed floor, auction, exercise, latch, and the raw series slots (`seriesSlots`). It stores no receipt. Extends `src/common/BaseHook.sol`. |
  | `RangeCallRight.sol` | Abstract ERC-6909 token of supply one per id, with the transfer rule of section 5.4. |
  | `RangeCallMath.sol` | Pure library with every formula of section 6. |
  | `IRangeCall.sol` | The hook's external interface: functions, structs, events, errors. |
  | `IRangeCallCallback.sol` | The `onExercise` callback. |
  | `RangeCallExerciseLens.sol` | Contract `RangeCallExerciseLens` (`prepareExercise`, `prepareExerciseWithMinBase`, `receipt(hook, id)`) and the internal library `RangeCallReceipts`, whose `read` decodes `seriesSlots` into a `Receipt` (§5.5, §6.7). |

- The complete life of a series: open, deposit and withdrawal (the range amount only), auction, sale
  (which moves the floor out of the range into escrow), premium, exercise (cash-only, partial or full purchase, with or without a
  callback), knock-out inside a third party's swap, after a knock-out either the purchase of the floor
  (before expiry) or its forfeit to the LPs through `claim`, lapse, release of a pending floor to the LPs
  at the first `redeem` from expiry on, redemption, and the receipt read through the lens. The curator
  record is not stored; it can be rebuilt from events (§6.7).
- Both token orders (base is `currency0`; base is `currency1`), tested against the real PoolManager.

Every contract and file name under `src/rangecall` and `test/rangecall` starts with `RangeCall`, so
artifact names stay unique when the whole repository is built with the default profile.
The deployed runtime size of `RangeCallHook` must stay under 24,576 bytes without via-IR; report
`forge build --sizes` in `PROGRESS.md`.

### 1.2 Decisions fixed by the design vote

The implementation must honour these. What this specification adds on top of the vote is listed in §1.5.

| # | Decision | Where |
| --- | --- | --- |
| D1 | Permissions `beforeInitialize` and `afterSwap` only (`0x2040`); static fee; no return-delta permission; no owner, pause or upgrade; no oracle | §2 |
| D2 | One hook per pool, one interface | §1.1, §5 |
| D3 | At most two live series | §8 (`MAX_ACTIVE_SERIES`) |
| D4 | Holder-only exercise, before expiry, at any pool price; after a knock-out only while the floor is pending (§5.2); tokens delivered before payment inside a callback | §5.2 `exercise`, §7.6 |
| D5 | Cash-only exercise allowed (`baseToBuy = 0`) guarded by `minClaim`; documented as not push-proof near expiry | §5.2, §1.4 |
| D6 | Partial purchase allowed (`0 <= baseBought <= x + escrow`; `<= escrow` after a knock-out) | §5.2 |
| D7 | A bid requires the pool tick to be at least 50 ticks outside the range on the near side (a filter, not a guarantee) | §5.2 `bid`, §1.4 item 3, Q14 |
| D8 | Auction start price `max(reserve, min(cap, 4 x reserve))`, with reserve and cap taken on the range lot plus the floor the sale moves into escrow; reserve is a curator input of at least 10 bp; auction at most two hours; per-series size cap | §6.6, §8 |
| D9 | Stale auction: a bid requires no `entered` flag, unchanged fee growth inside the range, and the tick outside the range; otherwise the series can only become `Unsold` and LPs can leave at once | §4, §5.2 |
| D10 | The latch runs inside the swap that leaves the tick at or beyond the cap tick, removes the position and mints exactly the returned amounts | §5.3, §7.8 |
| D11 | The knocked-out amount is at most `sqrt(K1*K2) - K1` per base token and never lapses | §6.5 |
| D12 | Hard lapse: nothing settles at a price someone else can choose at expiry | §4 |
| D13 | LP shares are a non-transferable mapping with one settlement | §3, §5.2 `redeem` |
| D14 | Receipt per series: `premium - claimFunded - baseBought x (closing price - K1)`, computed by `RangeCallExerciseLens.receipt`; the record per curator is not stored and is rebuilt from events | §6.7 |
| D15 | The curator opens series only inside hard limits, takes no fee, never touches funds | §5.2 `openSeries`, §8 |
| D16 | Default series in tests: K1 2 % above the price, K2 = 1.05 x K1 (one test at 1.10), 7 days | §10.1 |

### 1.3 Non-goals

- The curated ladder vault and any automatic rolling of series.
- Rights below the price, puts, or any second direction per deployment.
- Several pools per hook, dynamic fees, fee overrides, custom swap accounting.
- Any settlement at expiry, except that a floor still pending on a knocked-out series goes to the LPs at
  the first `redeem` from `expiry` on (§5.2 `redeem`); any automatic or third-party exercise, keepers,
  operators acting for the holder.
- A reference buyer product. Tests use a mock buyer that exercises with zero balance through the callback.
- Native currency, fee-on-transfer tokens, rebasing tokens, tokens with transfer hooks.
- Tokens that can refuse or pause a transfer (block lists, allow lists, pausable tokens). `redeem` pays
  both currencies and the premium in one call to the caller; redemption per currency or to another
  address is not built (§1.4 item 9, Q16).
- Any defence that needs a price from outside the pool. The hook has no oracle, so it cannot tell that
  its pool lags another market (§1.4 item 7).
- Any way to recover tokens or PoolManager claims that somebody sends to the hook (§3.5).
- Deployment scripts, CREATE2 salt mining, router or front-end integration, gas tuning beyond the one-slot
  swap path of section 3.3.
- Any statement about returns. The prototype proves mechanics, not economics.

### 1.4 Known limits

These must be stated in plain words in `RESULT.md` and wherever RangeCall is described. A request to
mirror them in the repository README belongs in `NOTES.md`.

1. A party who controls transaction order can move the pool price just before an exercise. A cash-only
   exercise then pays less or reverts on `minClaim`; a partial purchase loses the claim on the part it
   does not buy; an exercise whose `minClaim` or `maxStrike` was copied from `quote()` reverts after a
   trade of a few wei in either direction; an exercise that sells the base into this pool inside the
   callback takes the pushed price. Exactly one call is immune: the full purchase
   `exercise(id, type(uint128).max, 0, maxStrike, data)` with `maxStrike >= strikeQuote(base0 + escrow)`
   (`notionalQuote` when `floorBps = 0`), paid from the holder's own balance or by a sale outside this
   pool. With a floor, `maxStrike = notionalQuote` is not a safe bound: the call reverts with
   `StrikeAboveMax` whenever `strikeQuote(x + escrow) > notionalQuote`, for example while the range is untouched. It pays K1 per token whatever the pool price is; a push only changes how much
   is bought now and how much is paid as a claim (§5.2, I26). Near expiry a holder should use that call.
2. A defect in the latch would make every swap that reaches a live cap tick revert until that series
   expires.
3. The 50-tick bid distance is checked only at the instant of the bid. A bidder can wait until the
   auction price has fallen to the reserve while the price sits within 50 ticks of the strike (everyone
   else gets `TooCloseToStrike`), sell base to dip the pool below the distance, bid, and buy the base
   back, all in one transaction. The cost is two swap fees on the amount needed for the dip; test U9
   performs the sequence and prints the cost next to the premium. The rule filters drift; it does not
   resist manipulation (Q14).
4. Anyone can void an auction by trading into the range. LPs then hold an ordinary range order and can
   leave at once.
5. A right that is neither exercised nor knocked out pays nothing, even if it is in the money at expiry.
6. Receipts are marked at the pool price at closure, which a trader can move.
7. The stale-auction check only sees trading in this pool. When other markets move and this pool has not
   followed yet, the first trader to notice can bid at the decayed auction price, move the pool into the
   range and exercise, all in one transaction (test U10). Every check of the bid passes because the
   range was not entered before the bid. LPs cannot withdraw during the auction. Nothing in the hook
   can see the other market (Q15).
8. Room under `maxBase` can be held at no cost. A depositor can fill a series to its cap, which makes
   every other `deposit` revert with `LotTooLarge`, and withdraw just before the withdrawal cut-off
   (`WITHDRAW_CUTOFF` before `auctionStart`); honest LPs then have only the cut-off window to deposit.
   The same depositor can make one chosen deposit revert by filling the room in front of it. The cost
   is gas; no funds are at risk, and a deposit that is still there at the cut-off is sold like any other.
9. `redeem` pays base, quote and unclaimed premium in one call. If either token refuses a transfer to an
   LP, that LP's `redeem` reverts every time and its share in the other token stays in the hook
   (`claimPremium` still works). Tokens that can refuse a transfer are out of scope (§1.3).
10. Tokens or PoolManager claims sent to the hook outside the functions of §5.2 cannot be recovered.
11. Not audited. No real funds.

### 1.5 Details this specification adds to the voted design

None of these was voted. Each is a choice made to keep the prototype small or exact; the ones a human
may want to revisit are repeated in section 11.

1. The constructor creates the pool; the curator, `minLotQuote` and `floorBps` are constructor immutables.
2. Series that are open or in auction count against the limit of two (Q2).
3. Entry into the range at any time before the sale voids the series, not only after deposits stop (Q5).
4. `MAX_LEAD`, `MAX_RESERVE_BPS`, and the term measured from `auctionStart` (Q11).
5. `baseToBuy` is a maximum: the hook buys `min(baseToBuy, x + escrow)` on a live series and
   `min(baseToBuy, escrow)` after a knock-out. `type(uint128).max` therefore means "all that is left" and
   asking for more than is left never reverts. An exercise that would move nothing
   reverts.
6. The amount set aside at a knock-out is `min(capQuote(base0), max(0, y - notionalQuote))` with a
   saturating subtraction; rounding dust goes to the LPs.
7. The hook tracks the single owner of each right, so a lapsed right can be burned by `close`. Only the
   owner exercises or claims (Q4).
8. A lot below `minLotQuote`, an empty one included, is void as soon as the auction starts and can be
   closed at once, so its LPs are not locked for the auction window.
9. Deposits and withdrawals revert if the pool reports fees or any quote amount, as a check of the
   "nothing has traded" premise. This check replaces a separate tick check in `deposit`.
10. Withdrawals stop `WITHDRAW_CUTOFF` before `auctionStart`; deposits stay open until `auctionStart`
    (Q17).
11. `minLotQuote` has a floor, `MIN_LOT_QUOTE_FLOOR`. With it the knock-out amount of every sold lot is
    non-negative before the `max` and its cap is non-zero.
12. The hook never reads its own token balance, claim balance or PoolManager delta, so donations change
    nothing (§3.5).

Scope narrowed after review, instead of adding mechanism: tokens that can refuse a transfer (§1.3,
known limit 9); defence against a pool that lags other markets (known limit 7); a sticky bid distance
(known limit 3); filling a deposit up to the remaining room (known limit 8). Each has an open question
in section 11.

---

## 2. Hook permissions

`RangeCallHook.getHookPermissions()` returns `beforeInitialize = true`, `afterSwap = true`, everything
else `false`. The address must therefore end in
`Hooks.BEFORE_INITIALIZE_FLAG | Hooks.AFTER_SWAP_FLAG = (1 << 13) | (1 << 6) = 0x2040`
(`libraries/Hooks.sol` L29, L39). `BaseHook`'s constructor checks this with
`Hooks.validateHookPermissions` (`libraries/Hooks.sol` L83–103).

| Callback | Why it earns its place |
| --- | --- |
| `beforeInitialize` | Binds the hook to the single pool its constructor created. The constructor calls `PoolManager.initialize` itself; the PoolManager skips `beforeInitialize` when the caller is the hook (`libraries/Hooks.sol` L171–175, L178–182), so the hook's implementation simply reverts with `PoolBound()` for everyone else (the caller of `initialize` sees it wrapped, §5.3). Without this flag anyone could attach further pools to the hook, `afterSwap` would fire for them, and the hook would have to identify the pool on every swap. The check costs nothing on the swap path. |
| `afterSwap` | The only point where the hook can see that a swap has finished at or beyond a boundary and still act inside the same transaction. It does two things: it latches a live series whose range the swap has completely filled (so the holder's capped amount cannot be undone by a later reversal), and it flags a series that is not yet sold when its range is entered (so an auction price that became stale through trading in this pool cannot be taken; a price that is stale against other markets is not detected, §1.4 item 7). It returns `(IHooks.afterSwap.selector, 0)`. |

Callbacks that are deliberately absent:

- `beforeSwap`: nothing has to happen before a swap and the fee is static.
- Add/remove-liquidity callbacks: the pool stays open to ordinary LPs. The hook's own liquidity changes are
  self-calls, for which the PoolManager skips callbacks anyway (`libraries/Hooks.sol` L200, L217).
- All four return-delta permissions: a swapper's amounts are exactly the pool's amounts. With
  `AFTER_SWAP_RETURNS_DELTA_FLAG` unset the PoolManager ignores the `int128` the hook returns
  (`libraries/Hooks.sol` L159–163, L298–303), so the pool behaves as a plain static-fee pool for routers.

There is no owner and no setter. The only role is the immutable `curator`, whose only power is
`openSeries` inside the limits of section 8.

---

## 3. Storage layout

State variables are `internal` (not `private`) so a test harness that inherits the hook can reach them.
The exceptions are `public`: the immutables `baseIsCurrency0`, `curator`, `minLotQuote`, `floorBps` and
BaseHook's `poolManager`; RangeCallRight's `isOperator` and `allowance` mappings; and the constants
`HOOK_FLAGS`, `MAX_ACTIVE_SERIES`, `WITHDRAW_CUTOFF` and `MIN_LOT_QUOTE_FLOOR`. The lens calls `baseIsCurrency0()`.

### 3.1 Immutables (set in the constructor)

| Name | Type | Meaning |
| --- | --- | --- |
| `poolManager` | `IPoolManager` | From `BaseHook`. |
| `currency0`, `currency1` | `Currency` | Pool currencies, `currency0 < currency1`, neither native. |
| `fee` | `uint24` | Static LP fee, `0 < fee < 1_000_000`, not `LPFeeLibrary.DYNAMIC_FEE_FLAG`. |
| `tickSpacing` | `int24` | Pool tick spacing. |
| `poolId` | `PoolId` | `PoolKey(currency0, currency1, fee, tickSpacing, this).toId()`. |
| `stateSlot` | `bytes32` | `keccak256(abi.encode(poolId, POOLS_SLOT))`: the PoolManager storage slot of `pools[poolId]`, read through `extsload`. |
| `baseIsCurrency0` | `bool` | Direction of every series of this deployment. `public`. |
| `curator` | `address` | May call `openSeries`. Non-zero. `public`. |
| `minLotQuote` | `uint256` | Minimum `strikeQuote(base0)` for a sale, in quote wei. At least `MIN_LOT_QUOTE_FLOOR` (§8). `public`. |
| `floorBps` | `uint16` | Floor the sale moves out of the range, in basis points of the base it leaves there. At most 10,000 (§8). `public`. |

### 3.2 Per-series storage

`mapping(uint256 id => Series) internal series;` Ids start at 1 and increase by 1 (`uint32 nextId`).
The position salt in the pool is `bytes32(id)`; the ERC-6909 id of the right is `id`.

```solidity
enum Status { None, PreSale, Live, Exercised, KnockedOut, Expired, Unsold }

struct Series {
    // configuration, written once by openSeries
    address curator;        // 160 ┐
    int24   tickLower;      //  24 │ pool ticks, tickLower < tickUpper
    int24   tickUpper;      //  24 │
    uint40  auctionStart;   //  40 ┘ slot A
    uint40  auctionEnd;     //  40 ┐
    uint40  expiry;         //  40 │
    uint16  reserveBps;     //  16 │
    Status  status;         //   8 │
    bool    claimPaid;      //   8 │
    uint128 maxBase;        // 128 ┘ slot B
    // position
    uint128 liquidity;      // total LP shares. The pool position's liquidity equals it until the sale
                            // and `liquidity - floorLiquidity` from the sale to the closure.
                            // Fixed from auctionStart; kept after closure as the pro-rata denominator.
    uint128 base0;          // range base backing the right, baseOf(liquidity - floorLiquidity) (the
                            // floor is in escrow), fixed at bid; 0 before
    // sale and closure (quote unless named base)
    uint256 notionalQuote;  // strikeQuote(base0), fixed at bid
    uint256 premium;        // paid by the bidder
    uint256 claimFunded;    // paid to the holder at exercise, or set aside at knock-out
    uint256 baseBought;     // base the holder bought at K1
    uint256 strikePaid;     // quote the holder paid for baseBought
    uint128 lpBase;         // LP base pot at closure, fees included; on a KnockedOut series it grows
                            // once more when a pending floor settles
    uint128 unpaidBase;     // unredeemed base in this series, packed with lpBase
    uint256 lpQuote;        // LP pot at closure, quote, fees included, premium excluded
    uint128 feeBase;        // fees inside lpBase, one component of v4 feesAccrued
    uint128 feeQuote;       // fees inside lpQuote, packed with feeBase
    uint256 unpaidQuote;    // quote claims the hook still holds for this series
    uint160 closeSqrtPriceX96; // pool price at closure
    uint40  closedAt;
    uint128 escrow;         // slot s13: floor base still owed to the holder, held as the hook's
                            // ERC-6909 base claims; 0 before the sale and once settled
    uint128 floorLiquidity; // slot s13: liquidity the sale moved out of the range; 0 before the sale
}
```

The field set and the packing are both normative; the struct takes 14 slots, s0 to s13. `openSeries`
writes slots A and B (s0, s1) with raw `sstore` at fixed bit offsets, and `seriesSlots(id)` returns the
raw slots s0–s13, which `RangeCallReceipts.read` decodes with fixed offsets: s0 `curator | tickLower |
tickUpper | auctionStart`, s1 `auctionEnd | expiry | reserveBps | status | claimPaid | maxBase`, s2
`liquidity | base0`, s3–s7 `notionalQuote`, `premium`, `claimFunded`, `baseBought`, `strikePaid`, s8
`lpBase | unpaidBase`, s9 `lpQuote`, s10 `feeBase | feeQuote`, s11 `unpaidQuote`, s12
`closeSqrtPriceX96 | closedAt`, s13 `escrow | floorLiquidity`.

```solidity
struct LpPosition { uint128 shares; bool premiumClaimed; }
mapping(uint256 id => mapping(address lp => LpPosition)) internal lpPositions;
```

Shares are liquidity units. There is no function that moves shares between addresses.

**Write-once rule (invariant I25).**

| Fields | Written by | Afterwards |
| --- | --- | --- |
| `liquidity` | `deposit`, `withdraw` (phase `Open` only) | Never changes from `auctionStart` on. Closure and `redeem` do not zero or decrement it: it stays the denominator of every pro-rata payout. |
| `base0`, `notionalQuote`, `premium` | `bid`, once | Never change. |
| `claimFunded`, `baseBought`, `strikePaid`, `lpBase`, `lpQuote`, `feeBase`, `feeQuote`, `closeSqrtPriceX96`, `closedAt` | the closure (exercise, latch or `close`), once | Never change, with one exception: on a `KnockedOut` series whose floor is pending, the settlement of the floor changes them once. A floor exercise writes `baseBought` and `strikePaid` and adds `e - baseBought` to `lpBase` and `strikePaid` to `lpQuote`; `claim` or the first `redeem` from `expiry` on adds `e` to `lpBase`. `claimFunded`, `feeBase`, `feeQuote`, `closeSqrtPriceX96` and `closedAt` never change. `redeem` does not decrement `lpBase` or `lpQuote`. |
| `escrow` | `bid`, once, to the base the removal of `floorLiquidity` returned; set to 0 by a live exercise, by `close`, and on a `KnockedOut` series by the floor exercise, `claim` or the first `redeem` from `expiry` on | 0 before the sale. Fixed from the sale until it is set to 0; 0 afterwards. The latch leaves it unchanged. |
| `floorLiquidity` | `bid`, once | 0 before the sale and on an unsold series. Never changes after the sale. |

After closure the only values that change are `claimPaid`, `unpaidBase`, `unpaidQuote`, the one-time
floor settlement of a `KnockedOut` series described above (which also sets `escrow` to 0 and, for a floor
exercise, `claimPaid`), and, per LP, `shares` (set to zero by `redeem`) and `premiumClaimed`.

**Per-series ledger (invariant I24).** `unpaidBase` and `unpaidQuote` belong to one series. They increase
when that series receives claims (`bid`, its closure) and, on a `KnockedOut` series, when its pending
floor settles: the floor's claims were already held, so `unpaidBase` rises without new claims, by
`e - baseBought` at a floor exercise and by `e` at `claim` or at the release in `redeem`. A floor exercise
also adds `strikePaid` to `unpaidQuote` and pays `claimAmount` out of it. Otherwise they decrease only by
a payout to one of that series' LPs or to its holder. The floor has its own per-series ledger, `escrow`:
it is set once, at the sale, and goes to 0 when the floor settles (live exercise, floor
exercise, `claim`, release in `redeem`, `close`). A step that acts on one series (a payout, a closure,
one latch of the two that a swap may trigger) never reads or writes the `unpaid` fields or the `escrow`
of another series.

The v4 PoolManager adds the removal principal and accrued fees as a checked, signed 128-bit delta per currency.
The hook rejects a negative removal delta. In either token order, a successful removal therefore returns at
most `type(int128).max` total base. A void or lapsed close allocates that total plus `escrow` to LPs, and a
cap crossing allocates that total to LPs while the floor stays pending. A live exercise allocates the total
plus `escrow` minus the base it delivers directly to the holder. An empty close allocates zero (plus
`escrow`, which is 0 when the series holds no liquidity). Each series closes once, with zero unpaid base
beforehand, so both base fields start at the same amount; a later floor settlement on a `KnockedOut` series
adds the same amount to both, before any LP can redeem. Only LP redemption debits unpaid base. It subtracts
the actual payout with checked arithmetic and the remainder fits its original 128 bits. The pot and the
remaining unpaid balance share one storage word. The receipt (`RangeCallExerciseLens.receipt`, through
`RangeCallReceipts.read`) exposes the pot as a `uint256`. The quote ledger also receives the premium and may receive
strike payments, and retains its 256-bit width.

### 3.3 The watch slot (the only storage `afterSwap` reads on an ordinary swap)

```solidity
struct Watch {                 // 208 bits, one slot; declared only to document the packing
    uint32 id0; int24 tick0; uint40 expiry0; uint8 mode0;
    uint32 id1; int24 tick1; uint40 expiry1; uint8 mode1;
}
uint256 internal watch;        // entry 0 in bits 0-103, entry 1 in bits 104-207;
                               // per entry: id 0-31, tick 32-55, expiry 56-95, mode 96-103
```

The hook stores the word as a `uint256` and reads and writes it with shifts.

| `mode` | Meaning | `tick` holds | Action in `afterSwap` when the tick condition is met |
| --- | --- | --- | --- |
| 0 `Empty` | Free entry | — | none |
| 1 `PreSale` | Series open or in auction, range never entered | strike tick | set mode to `Entered`, emit `RangeEntered` |
| 2 `Entered` | Series not sold and its range was entered; it can never be sold | strike tick | none |
| 3 `Live` | Series sold | cap tick | if `block.timestamp < expiry`: latch (§5.3) and clear the entry; otherwise none |

An entry is taken by `openSeries` and released when the series leaves `PreSale`/`Live` (exercise,
knock-out, `close`). Two entries bound the number of series that are open or live at once
(`MAX_ACTIVE_SERIES`). The `entered` flag of decision D9 is exactly `mode == Entered`; it is not stored
anywhere else.

Tick condition, with `tick` the pool tick after the swap:

| | base is `currency0` | base is `currency1` |
| --- | --- | --- |
| condition | `tick >= entry.tick` | `tick < entry.tick` |

### 3.4 Other storage

| Name | Type | Meaning |
| --- | --- | --- |
| `holderOf` | `mapping(uint256 id => address)` | In `RangeCallRight`: the single owner of right `id`, zero when it does not exist. |
| `isOperator`, `allowance` | ERC-6909 mappings | In `RangeCallRight`. |
| `locked` (reentrancy flag) | `uint256`, one slot | One lock shared by every state-changing entry point of §5.2. |

There is no curator record in storage (§6.7).

### 3.5 Custody rule

The hook never moves ERC-20 tokens to itself. Every amount it owes is an ERC-6909 claim on the
PoolManager, counted per series in `unpaidBase` / `unpaidQuote`; the base claims also hold each series'
pending floor, counted in `escrow` and not in `unpaidBase` until it settles. Therefore

```
PoolManager.balanceOf(hook, quote.toId())  >=  sum over series of unpaidQuote
PoolManager.balanceOf(hook, base.toId())   >=  sum over series of (escrow + unpaidBase)
```

with equality as long as nobody has sent claims to the hook (invariant I3).

Anyone can raise the left side or give the hook an ERC-20 balance without calling the hook: an ERC-6909
transfer of claims, `PoolManager.mint(hook, id, n)` from any unlocked caller (the holder inside
`onExercise` included), or a plain ERC-20 transfer (F19). Therefore:

- The hook never calls `PoolManager.balanceOf(address(this), ...)`, never reads its own ERC-20 balance
  and never reads its own PoolManager delta, neither to compute an amount nor as a `require`. Amounts
  come only from `callerDelta` / `feesAccrued`, from the return value of `settle()`, and from the
  hook's own counters. I3 is a test invariant, not a runtime check.
- Donated claims and tokens change no payout and cannot block one. They stay in the hook for good;
  there is no sweep function, because there is no owner to sweep to.

---

## 4. State machine

### 4.1 States

`Status` is stored. `Phase` is what `phase(id)` returns; it refines `PreSale` and `Live` by time and by
the stale check, with no storage write.

```solidity
enum Phase { None, Open, Auction, Void, Live, Lapsed, Exercised, KnockedOut, Expired, Unsold }
```

| Phase | Stored status | Condition | What can happen |
| --- | --- | --- | --- |
| `Open` | `PreSale` | not stale, `now < auctionStart` | `deposit`; `withdraw` only while `now < auctionStart - WITHDRAW_CUTOFF` |
| `Auction` | `PreSale` | not stale, `auctionStart <= now < auctionEnd`, `strikeQuote(baseOf(liquidity)) >= minLotQuote` | `bid` |
| `Void` | `PreSale` | stale, or `now >= auctionEnd`, or `now >= auctionStart` with `strikeQuote(baseOf(liquidity)) < minLotQuote` (an empty lot included) | `close` only |
| `Live` | `Live` | `now < expiry` | `exercise`, latch, `claimPremium`, right transfers |
| `Lapsed` | `Live` | `now >= expiry` | `close` only (plus `claimPremium`) |
| `Exercised` | `Exercised` | — | `redeem`, `claimPremium` |
| `KnockedOut` | `KnockedOut` | — | `claim` (holder, any time); exercise for the floor (holder, while `escrow != 0` and `now < expiry`; otherwise `exercise` reverts `WrongPhase(KnockedOut)`; once the claim is paid the right no longer exists and every caller gets `NotHolder`); `redeem` (reverts `FloorPending` while `escrow != 0` and `now < expiry`); `claimPremium`; right transfers until the claim is paid by `claim` or by a floor exercise, both of which burn the right |
| `Expired` | `Expired` | — | `redeem`, `claimPremium` |
| `Unsold` | `Unsold` | — | `redeem` |

**Stale** (decision D9): `stale(id) = watch mode is Entered  OR  (series.liquidity > 0 AND fee growth
inside [tickLower, tickUpper] differs, in either currency, from the value stored in the hook's position)`.
The second term is the value `StateLibrary.getFeeGrowthInside(poolId, tickLower, tickUpper)` (L298–322) and
`StateLibrary.getPositionInfo(poolId, hook, tickLower, tickUpper, bytes32(id))` (L230–242) would return; the hook
makes no StateLibrary call and reads nine of the ten slots those two functions read (all but the position's `liquidity`) in one `extsload(bytes32[])` call, applying the three
branches of `getFeeGrowthInside` in assembly. The position's
stored values are refreshed by every `modifyLiquidity` (`libraries/Position.sol` L99–101), so the comparison means
"no fee accrued in the range since the last deposit or withdrawal". The flag is the primary check; it is
complete because every swap by anyone but the hook reaches `afterSwap` and the price only moves by swaps.
The fee-growth comparison is a second, independent witness.

"Outside the range on the near side" (the range has sold nothing):

| | base is `currency0` | base is `currency1` |
| --- | --- | --- |
| outside, near side | `tick < tickLower` | `tick >= tickUpper` |
| distance in ticks `d` | `tickLower - tick` | `tick - tickUpper` |
| strike tick | `tickLower` | `tickUpper` |
| cap tick | `tickUpper` | `tickLower` |
| entered | `tick >= tickLower` | `tick < tickUpper` |
| completely filled | `tick >= tickUpper` | `tick < tickLower` |

The last two rows follow from how a swap leaves the tick when it stops exactly on an initialized tick
price: moving up it sets `tick = tickNext`, moving down it sets `tick = tickNext - 1`
(`libraries/Pool.sol` L413–432), and from the three branches of position amounts in
`Pool.modifyLiquidity` (L209–236).

### 4.2 Diagram

```
          openSeries              time                 bid
 (none) ─────────────► Open ─────────────► Auction ───────────► Live ──┬─ exercise (holder) ───────────► Exercised
                        │                     │                        ├─ afterSwap at the cap tick ───► KnockedOut
                        │ range entered       │ range entered          └─ time ─► Lapsed ── close ─────► Expired
                        ▼ or traded           ▼ or traded, or auction end
                       Void ◄─────────────────┘   (also: lot below minLotQuote at auctionStart)
                        │ close
                        ▼
                      Unsold
```

A `KnockedOut` series whose floor is pending has one more transition, which leaves its status unchanged:
the holder's floor exercise before `expiry` (T9b). Otherwise the floor settles to the LPs at `claim` or at
the first `redeem` from `expiry` on.

### 4.3 Transitions

| # | From → To | Caller | Preconditions | Effects |
| --- | --- | --- | --- | --- |
| T1 | None → Open | curator: `openSeries` | Limits of §8; a free watch entry | Store configuration (slots A and B); watch entry `PreSale` with the strike tick; `SeriesOpened` |
| T2 | Open → Open | any LP: `deposit` | Phase `Open`; resulting `baseOf(liquidity) <= maxBase`; the PoolManager reports no fees and no quote amount; range base `<= maxBaseIn` | Add liquidity to position `(hook, tickLower, tickUpper, bytes32(id))`; LP pays the range base, all of it into the range; shares and `liquidity` increase; `Deposited` |
| T3 | Open → Open | LP: `withdraw` | Phase `Open`; `now < auctionStart - WITHDRAW_CUTOFF`; the LP's shares `>=` the liquidity withdrawn | Remove liquidity; LP receives the range base; shares and `liquidity` decrease; `Withdrawn` |
| T4 | Open → Auction | time | `now >= auctionStart`, not stale, `strikeQuote(baseOf(liquidity − floorLiquidity)) >= minLotQuote` for the split a sale would make (§0.2 rule 2) | none (no transaction) |
| T5 | Open/Auction → Void | PoolManager: `afterSwap` | Watch mode `PreSale` and the tick condition of §3.3 | Watch mode `Entered`; `RangeEntered` |
| T6 | Auction → Live | anyone: `bid` | Phase `Auction`; mode not `Entered`; fee growth unchanged; distance `d >= 50`; `liquidity > 0`; `strikeQuote(base0) >= minLotQuote` (range only); `to != address(0)`; `price <= maxPrice`, with the price from the floor-inclusive bounds of §6.6 | Fix `base0`, `notionalQuote` (both the range the sale leaves), `premium` and `floorLiquidity`; in one unlock the bidder pays `premium` into the hook's claims and the hook removes `floorLiquidity` from the position, which must return exactly `baseOf(floorLiquidity)` base and nothing else (`UnexpectedDelta`), mints it as base claims and sets `escrow`; mint the right to `to`; watch entry `Live` with the cap tick and `expiry`; `Sold` |
| T7 | Void → Unsold | anyone: `close` | Phase `Void` | Remove the whole position if `liquidity > 0`; everything becomes the LP pots (`lpBase = x + feeBase`; the escrow is 0 on a series that was never sold); release the watch entry; `Closed` |
| T8 | Live → Exercised | holder: `exercise` | Phase `Live`; guards of §5.2 | §5.2 and §7.6: the claim comes from the range only, then the escrow joins the base on offer and `escrow = 0`; burn the right; release the watch entry; `Exercised` |
| T9 | Live → KnockedOut | PoolManager: `afterSwap` | Watch mode `Live`, tick condition met, `now < expiry` | §5.3 and §7.8; `claimFunded` set aside; `escrow` left unchanged, so the floor stays pending; release the watch entry; `KnockedOut` |
| T9b | KnockedOut (stays) | holder: `exercise` / `exerciseWithMinBase` | Caller holds the right (`NotHolder` first); `escrow != 0` and `now < expiry`, otherwise `WrongPhase` (a paid claim means the right is already burned, so the caller gets `NotHolder`; the `claimPaid` test is defensive only); guards in the order `ClaimBelowMin`, `StrikeAboveMax`, `BaseBelowMin`, `NothingToExercise` | Burn the right (no watch entry to release); `claimAmount = claimFunded`; `baseBought = min(baseToBuy, e)`; `lpBase` and `unpaidBase` `+= e - baseBought`; `lpQuote += strikePaid`; `unpaidQuote += strikePaid - claimAmount`; `escrow = 0`; `claimPaid = true`; `FloorSettled(id, baseBought, e - baseBought)`, then `Exercised` |
| T10 | Live → Lapsed | time | `now >= expiry` | none; the right is void: `exercise` reverts, the latch ignores the series, the right is not transferable |
| T11 | Lapsed → Expired | anyone: `close` | Phase `Lapsed` | Remove the whole position; everything becomes the LP pots, the escrow included (`escrow = 0`); burn the right; release the watch entry; `Closed` |
| T12 | KnockedOut (stays) | holder: `claim` | Status `KnockedOut`, caller holds the right (after a floor exercise the right is burned, so `NotHolder`) | Pay `claimFunded` to the caller; `claimPaid = true`; if `escrow != 0`, forfeit the floor to the LPs (`lpBase += e`, `unpaidBase += e`, `escrow = 0`, `FloorSettled(id, 0, e)`); burn the right; `ClaimPaid`. No deadline. |
| T13 | any closed status (stays) | LP: `redeem` | Status in {Exercised, KnockedOut, Expired, Unsold}; if `escrow != 0`, `now >= expiry` (else `FloorPending`); `shares > 0` | If `escrow != 0`, first release the floor to the LPs as T12 does (`FloorSettled(id, 0, e)`); pay the LP's share of both pots and any unclaimed premium, skipping a zero amount; shares to 0; `Redeemed` |
| T14 | Live or later (stays) | LP: `claimPremium` | Status in {Live, Exercised, KnockedOut, Expired}; `shares > 0`; not yet claimed | Pay the LP's share of the premium; `PremiumClaimed` |

Rules that hold across the table:

- A right pays in exactly one of two ways: its holder's own `exercise` of a `Live` series before
  `expiry`, or a knock-out. After a knock-out the holder takes the payout either by `claim`, which
  forfeits a pending floor to the LPs, or, while the floor is pending and before `expiry`, by a floor
  exercise, which pays `claimFunded` and sells up to the floor at K1. Nothing is ever paid to the holder
  by another party or by the clock. A floor the holder has not taken by `expiry` goes to the LPs at the
  first `redeem`.
- A series that is not sold is never latched, whatever the price does.
- A lapsed series is not latched and is not closed by `afterSwap`; it stays in the pool as an ordinary
  position until someone calls `close`.

---

## 5. External functions

### 5.1 Constructor

```solidity
constructor(
    IPoolManager poolManager_, Currency currency0_, Currency currency1_, uint24 fee_, int24 tickSpacing_,
    uint160 sqrtPriceX96_, bool baseIsCurrency0_, address curator_, uint256 minLotQuote_, uint16 floorBps_
)
```

Reverts with `UnsupportedCurrency()` if `currency0_` is the zero address, `InvalidFee()` if the fee is
zero, dynamic or at least `1_000_000`, `ZeroAddress()` if `curator_` is zero, `InvalidMinLot()` if
`minLotQuote_ < MIN_LOT_QUOTE_FLOOR` (§8), `InvalidFloor()` if `floorBps_ > 10_000`. `floorBps_` is
stored as `uint16 public immutable floorBps`. It then calls `poolManager.initialize(key, sqrtPriceX96_)`, which applies the
PoolManager's own checks on currency order, tick spacing and price. No event of its own (the PoolManager
emits `Initialize`).

Nobody can initialize a pool for the hook's address before the hook exists: `initialize` would call
`beforeInitialize` on an address without code, get empty return data, and revert with
`InvalidHookResponse` (`libraries/Hooks.sol` L131–155).

### 5.2 `IRangeCall` — state-changing functions

All of them take the reentrancy lock. Every function that moves tokens opens `poolManager.unlock`, which
itself reverts with `AlreadyUnlocked` when called inside another unlock (`PoolManager.sol` L105), so none
of them can be entered from inside `onExercise`.

```solidity
function openSeries(int24 tickLower, int24 tickUpper, uint40 auctionStart, uint40 auctionEnd,
                    uint40 expiry, uint16 reserveBps, uint128 maxBase) external returns (uint256 id);
function deposit(uint256 id, uint128 liquidity, uint256 maxBaseIn) external returns (uint256 baseIn);
function withdraw(uint256 id, uint128 liquidity) external returns (uint256 baseOut);
function bid(uint256 id, uint256 maxPrice, address to) external returns (uint256 price);
function claimPremium(uint256 id) external returns (uint256 amount);
function exercise(uint256 id, uint128 baseToBuy, uint256 minClaim, uint256 maxStrike, bytes calldata data)
    external returns (uint256 baseBought, uint256 strikePaid, uint256 claimAmount);
function exerciseWithMinBase(uint256 id, uint128 baseToBuy, uint128 minBaseBought,
                             uint256 minClaim, uint256 maxStrike, bytes calldata data)
    external returns (uint256 baseBought, uint256 strikePaid, uint256 claimAmount);
function claim(uint256 id) external returns (uint256 amount);
function close(uint256 id) external;
function redeem(uint256 id) external returns (uint256 baseOut, uint256 quoteOut);
```

**`openSeries`** — curator only.

| Parameter | Meaning |
| --- | --- |
| `tickLower`, `tickUpper` | Pool ticks of the range. For base = `currency0` the range lies above the current tick; for base = `currency1` below it. |
| `auctionStart`, `auctionEnd`, `expiry` | Unix seconds. Deposits are possible before `auctionStart`, withdrawals before `auctionStart - WITHDRAW_CUTOFF`. |
| `reserveBps` | Reserve price of the auction in basis points of `strikeQuote(base0) + strikeQuote(e)`, the range notional plus the floor's strike value, on the split the sale makes (§6.6). |
| `maxBase` | Largest `baseOf(liquidity)` the series accepts. It bounds everything the series holds: the floor comes out of the deposits, not on top of them. |

Reverts: `NotCurator()`; `InvalidTicks()` (not ordered, not multiples of `tickSpacing`, or outside
`TickMath.minUsableTick/maxUsableTick`); `InvalidWidth()` (`tickUpper - tickLower` outside
`[MIN_WIDTH_TICKS, MAX_WIDTH_TICKS]`); `TooCloseToPrice()` (distance `d < MIN_OPEN_DISTANCE_TICKS`, with
`d` as in §4.1); `InvalidSchedule()` (`auctionStart < now`, `auctionStart > now + MAX_LEAD`,
`auctionEnd - auctionStart` outside `[MIN_AUCTION, MAX_AUCTION]`, `expiry <= auctionEnd`, or
`expiry - auctionStart > MAX_TERM`); `InvalidReserve()` (outside `[MIN_RESERVE_BPS, MAX_RESERVE_BPS]`);
`ZeroAmount()` (`maxBase == 0`); `TooManySeries()` (no free watch entry).
Event: `SeriesOpened`. No PoolManager state call.

**`deposit`** — anyone. `liquidity` is in pool liquidity units; `maxBaseIn` bounds what the caller pays.
Let `rangeIn` be the base the pool asks for the liquidity; the caller pays `baseIn = rangeIn`, at any
`floorBps`, and all of it goes into the range.
Reverts, in this order: `ZeroAmount()`; `WrongPhase(phase)` unless `Open`; `LotTooLarge()` if
`series.liquidity + liquidity` exceeds `type(uint128).max` or `baseOf(series.liquidity + liquidity) > maxBase`
(the deposit is all or nothing; it is not reduced to the remaining room, known limit 8);
then, inside the unlock, `UnexpectedDelta()` if the PoolManager reports accrued fees, any amount of the
quote currency, or a base amount that is not negative; `BaseInAboveMax()` if `rangeIn > maxBaseIn`;
`PaymentMismatch()` if `settle()` does not return exactly `rangeIn`.
The hook pulls `rangeIn` in one settlement and mints no claims: nothing is escrowed before the sale. The
return value and `Deposited.baseIn` are `rangeIn`.
There is no separate tick check (there is no `PriceInsideRange` error). Phase `Open` means the range was
never entered (§3.3), so the tick is outside the range on the near side; the `UnexpectedDelta` check is a
defensive restatement of that premise. A public call cannot reach it; test S3 reaches it through the
harness (a series with zero liquidity whose `Entered` mode the harness clears after a swap into the range).
Event: `Deposited`. Sequence §7.2. The caller must have approved the hook for the base token.

**`withdraw`** — an LP of the series, only in phase `Open` and only while
`block.timestamp < auctionStart - WITHDRAW_CUTOFF`.
Reverts: `ZeroAmount()`; `WrongPhase(phase)`; `WithdrawClosed()` from `auctionStart - WITHDRAW_CUTOFF` on;
`InsufficientShares()`; `UnexpectedDelta()` if the PoolManager reports accrued fees, any amount of the
quote currency, or a negative base amount (defensive; no public call can reach it and
no test is required; `PROGRESS.md` lists it as an untested defensive check). Event: `Withdrawn`.
Sequence §7.3.
Inside the unlock it takes `rangeOut` to the LP. There is no escrow to share before the sale. The
return value and `Withdrawn.baseOut` are `rangeOut`.
A deposit is allowed during the cut-off window, so room released before the cut-off can still be filled;
a deposit made during the window is sold in the auction.

**`bid`** — anyone; first taker buys the whole lot. Checks, in this order:

1. `WrongPhase(phase)` unless status is `PreSale` and `auctionStart <= now < auctionEnd`. This step looks
   at status and time only, so a stale series inside the auction window reaches steps 2–3 and returns the
   specific error.
2. `AuctionVoid()` if the watch mode is `Entered`.
3. `RangeTraded()` if fee growth inside the range changed (§4.1).
4. `TooCloseToStrike()` if distance `d < MIN_BID_DISTANCE_TICKS` (this also covers a tick inside the range).
5. `LotTooSmall()` if `strikeQuote(baseOf(liquidity)) < minLotQuote` (an empty lot included). Such a
   series is in phase `Void` from `auctionStart` on, so `close` works at once.
6. `ZeroAddress()` if `to` is zero.
7. `PriceAboveMax()` if the auction price (§6.6) exceeds `maxPrice`.
8. `PaymentMismatch()` if `settle()` does not return exactly the price.

`bid` never changes state and then reverts; a void auction is ended by `close`.
Event: `Sold`. Sequence §7.4. The caller must have approved the hook for the quote token.
A successful bid therefore always starts with `claim == 0` and `x == base0`.

**`claimPremium`** — an LP of a sold series, once.
Reverts: `WrongPhase(phase)` unless status is `Live`, `Exercised`, `KnockedOut` or `Expired`; `NoShares()`;
`AlreadyPaid()`. Pays `floor(premium * shares / liquidity)` to the caller. Event: `PremiumClaimed`.
Sequence §7.5.

**`exercise`** — the holder of right `id`, in phase `Live`, or in phase `KnockedOut` while
`escrow != 0`, the claim is unpaid and `now < expiry` (the floor exercise, below).

| Parameter | Meaning |
| --- | --- |
| `baseToBuy` | Most base to buy at K1. The hook buys `min(baseToBuy, x + escrow)` on a live series (the range plus the floor) and `min(baseToBuy, escrow)` on a knocked-out series. `0` is a cash-only exercise; `type(uint128).max` (or any value `>= x + escrow`, or `>= escrow` after a knock-out) buys everything left. Asking for more than is left never reverts. |
| `minClaim` | The call reverts if the cash claim is below this. |
| `maxStrike` | The call reverts if the strike payment is above this. |
| `data` | If non-empty, the hook calls `IRangeCallCallback(msg.sender).onExercise` after delivering the tokens and before collecting the payment. |

Reverts: `NotHolder()`; `WrongPhase(phase)` (includes `Lapsed`, and a knocked-out series without a pending
floor or at or after `expiry`; once the claim is paid the right is burned and the revert is `NotHolder`); `ClaimBelowMin()`; `StrikeAboveMax()`;
`BaseBelowMin()` (only through `exerciseWithMinBase`; the five-argument `exercise` passes
`minBaseBought = 0`, so it never fires there); `NothingToExercise()` if both the base bought and the claim
are zero; `PaymentMismatch()`; any revert of the callback or of the token transfer bubbles up. There is no
`BaseExceedsRemaining` error.
Effects on a live series, in this order (sequence §7.6):

1. Set status `Exercised`, burn the right, release the watch entry.
2. Read the pool price, then remove the whole position. Let `x, y` be the principal base and quote and
   `feeBase, feeQuote` the fees (§6.2).
3. `sold = base0 - x`; `claimAmount = min(capQuote(base0), max(0, y - strikeQuote(sold)))`, from the range
   alone. Then the floor joins the base on offer: burn the `escrow` base claims inside the unlock, set
   `escrow = 0`, and from here on `x` includes it (`x += escrow`).
4. `baseBought = min(baseToBuy, x)`; `strikePaid = strikeQuote(baseBought)`. Then the guards:
   `ClaimBelowMin` if `claimAmount < minClaim`, `StrikeAboveMax` if `strikePaid > maxStrike`,
   `BaseBelowMin` if `baseBought < minBaseBought`, `NothingToExercise` if
   `baseBought == 0 && claimAmount == 0`.
5. LP pots: `lpBase = x - baseBought + feeBase`, `lpQuote = y - claimAmount + strikePaid + feeQuote`.
   `unpaidBase += lpBase`, `unpaidQuote += lpQuote`. Write the closure fields of the series. Mint both
   pots as claims.
6. Send `baseBought` base to the caller. If `claimAmount > strikePaid`, send the difference in quote to
   the caller and `owed = 0`; otherwise `owed = strikePaid - claimAmount`.
7. If `data` is non-empty, call `onExercise(id, baseBought, owed, claimAmount, data)` on the caller.
8. If `owed > 0`, pull exactly `owed` quote from the caller into the PoolManager and settle it.

The series state is final before step 7. The holder needs no working capital: the base is in its hands
before it has to pay, and the PoolManager is unlocked during the callback, so the callback may swap.
`minClaim` applies in every mode. If a payment is owed, the caller must have approved the hook for the
quote token by the time step 8 runs.
Event: `Exercised`, with `sqrtPriceX96` the pool price at the exercise.

**The floor exercise** (status `KnockedOut`, T9b). Step 1 only burns the right: the status stays
`KnockedOut`, and there is no watch entry to release because the latch freed it. Inside the unlock,
with `e = escrow`: read the pool price; remove nothing; burn the `e` base claims and set `escrow = 0`;
`claimAmount = claimFunded`; `baseBought = min(baseToBuy, e)`, `strikePaid = strikeQuote(baseBought)`;
the guards of step 4 in the same order; `claimPaid = true`, store `baseBought` and `strikePaid`;
`lpBase += e - baseBought`, `unpaidBase += e - baseBought`, `lpQuote += strikePaid`,
`unpaidQuote += strikePaid - claimAmount`; mint `e - baseBought` base claims, burn `claimAmount` quote
claims and mint `strikePaid` quote claims (each skipped if 0); emit `FloorSettled(id, baseBought,
e - baseBought)`. Steps 6–8 then run as above. `closedAt` and `closeSqrtPriceX96` keep the values the latch
wrote. `FloorSettled` is emitted inside the unlock, so it comes before `Exercised`.

**The push-proof call** (known limit 1, invariant I26): `exercise(id, type(uint128).max, 0, maxStrike,
data)` with `maxStrike >= strikeQuote(base0 + escrow)`, where `escrow` is the floor escrowed at the sale
(it does not change while the series is `Live`; with `floorBps = 0` the bound is `notionalQuote`), and
the strike paid from the holder's own balance or from a sale outside this pool. Its guards cannot fail
because of a trade made before it: `minClaim = 0` always passes, and
`strikePaid = strikeQuote(x + escrow) <= strikeQuote(base0 + escrow)` because `x <= base0` and
`strikeQuote` is monotone. With a floor, `maxStrike = notionalQuote` is not a safe bound: the full purchase
reverts with `StrikeAboveMax` whenever `strikeQuote(x + escrow) > notionalQuote`, for example while the range is untouched. Whatever the pool price, the holder buys every
remaining token, range and floor, at K1 and receives the claim for the rest; a push only changes the
split between the two. Every other parameter
set is not push-proof: a cash-only or partial exercise, a `minClaim` or `maxStrike` copied from `quote()`
(a trade of one wei in either direction changes `x` and the claim), and an exercise that sells the base
into this pool inside `onExercise`.

**`exerciseWithMinBase`** accepts the same maximum purchase size, cash limits and callback as
`exercise`, plus the least number of raw base units the holder accepts. At step 4, after checking
the cash claim and gross strike, the hook reverts with `BaseBelowMin()` if the base it would buy,
`min(baseToBuy, x + escrow)` on a live series or `min(baseToBuy, escrow)` on a knocked-out series with
the floor pending, is below `minBaseBought`. A rejection rolls back the burn and range removal before
the holder's callback or token delivery. A holder who requires the full requested amount sets
`minBaseBought = baseToBuy`. The original five-argument selector uses a zero minimum and keeps
the fill-up-to behavior in I26.

**`claim`** — the holder of a knocked-out right. No deadline.
Reverts: `NotHolder()` (also after a floor exercise, which burned the right); `WrongPhase(phase)` unless
status is `KnockedOut`.
Pays `claimFunded` quote to the caller, sets `claimPaid`, burns the right. If `escrow != 0` it forfeits the
floor to the LPs: `lpBase += escrow`, `unpaidBase += escrow`, `escrow = 0`, and emits
`FloorSettled(id, 0, escrow)` before `ClaimPaid`. Event: `ClaimPaid`. Sequence §7.5.

**`close`** — anyone.
Reverts: `WrongPhase(phase)` unless the phase is `Void` (T7) or `Lapsed` (T11).
Removes the whole position (skipped when `liquidity == 0`), mints exactly the returned amounts as claims,
records the pool price, and for T11 burns the right. The LP base pot is `lpBase = x + feeBase + escrow`:
the escrow is already held as claims and is not minted again; `escrow` becomes 0. `Closed.lpBase` includes
the escrow. No `FloorSettled` is emitted. Event: `Closed`. Sequence §7.7.

**`redeem`** — an LP of a closed series, once.
Reverts: `WrongPhase(phase)` unless status is `Exercised`, `KnockedOut`, `Expired` or `Unsold`;
`FloorPending()` if `escrow != 0` (only possible on a `KnockedOut` series) and `now < expiry`;
`NoShares()`. If `escrow != 0` at or after `expiry`, it first releases the floor to the LPs as `claim`
does (`lpBase += e`, `unpaidBase += e`, `escrow = 0`, `FloorSettled(id, 0, e)`), so every LP is paid from
the same final pot.
Pays `floor(lpBase * shares / liquidity)` base and `floor(lpQuote * shares / liquidity)` quote, plus
`floor(premium * shares / liquidity)` quote if the LP has not claimed its premium. Sets shares to zero.
A zero amount is not transferred (§7.5), so an LP whose base share is zero (for example after a
knock-out without base fees, when there was no floor or the holder bought all of it) needs no transfer of
the base token. Both tokens must otherwise be
transferable to the LP (known limit 9). Event: `Redeemed`. Sequence §7.5.

### 5.3 Hook callbacks

**`beforeInitialize(address, PoolKey, uint160)`** — `onlyPoolManager`, then always reverts with
`PoolBound()`.

How these errors reach a caller (fact F18): an error raised inside `beforeInitialize` or `afterSwap`
does not reach the caller of `PoolManager.initialize` or `PoolManager.swap` as the hook's own error. The
PoolManager wraps it into `CustomRevert.WrappedError(address(hook), selector, reason,
abi.encodeWithSelector(Hooks.HookCallFailed.selector))`, with `selector` `IHooks.beforeInitialize.selector` or
`IHooks.afterSwap.selector` and `reason` the hook's revert data. Errors raised in `unlockCallback` (for
example `ClaimBelowMin`, `UnexpectedDelta` in `deposit`, `PaymentMismatch`) and errors of the external
functions of §5.2 surface bare. Exact expectations for test A2:

| Call | Revert data |
| --- | --- |
| `manager.initialize(otherKey, price)` with this hook | `abi.encodeWithSelector(CustomRevert.WrappedError.selector, address(hook), IHooks.beforeInitialize.selector, abi.encodeWithSelector(PoolBound.selector), abi.encodeWithSelector(Hooks.HookCallFailed.selector))` |
| `hook.beforeInitialize(...)` called directly by a stranger | `NotPoolManager()`, bare |
| `hook.beforeInitialize(...)` called directly with `vm.prank(address(manager))` | `PoolBound()`, bare |
| `hook.afterSwap(...)` or `hook.unlockCallback(...)` by a stranger | `NotPoolManager()`, bare |

**`afterSwap(address, PoolKey, SwapParams, BalanceDelta, bytes)`** — `onlyPoolManager`; not behind the
reentrancy lock (it must run when the holder swaps inside `onExercise`). It never reads or asserts the
hook's PoolManager delta: inside an exercise the hook legitimately carries `-owed` in quote (§7.6).

1. Return immediately on a sale of base (`params.zeroForOne == baseIsCurrency0`). Opening requires
   a strike above the current base price and bidding requires spot below the strike. A falling base
   price cannot newly enter an unsold range or knock out a live series. Its last upward crossing, if
   any, was recorded in the swap that reached it.
2. Load `watch` (one storage read). If both modes are `Empty`, return.
3. Read the pool price and tick from `slot0` with one `extsload` of `stateSlot`, the slot that
   `StateLibrary.getSlot0(poolManager, poolId)` reads (L40–63).
4. For each of the two entries apply the table of §3.3.
5. Store `watch` if it changed. Return `(IHooks.afterSwap.selector, 0)`.

The **latch** for series `id` (transition T9):

1. `(callerDelta, feesAccrued) = poolManager.modifyLiquidity(key, {tickLower, tickUpper, -liquidity,
   bytes32(id)}, "")`.
2. Both amounts of `callerDelta` are non-negative; otherwise revert `UnexpectedDelta()` (a defensive
   guard for the cast to unsigned: a removal never returns a negative amount, F6, so no test can reach
   it). Mint exactly `callerDelta.amount0()` and `callerDelta.amount1()` as claims to the hook, base
   first, then quote (skip a zero amount). No amount is recomputed and nothing is cast below 128 bits.
3. With `x, y, feeBase, feeQuote` from §6.2 (here `x == 0`, so `sold == base0`):
   `claimFunded = min(capQuote(base0), y > notionalQuote ? y - notionalQuote : 0)`, using the stored
   `notionalQuote` and a saturating subtraction (no checked subtraction that could revert),
   `lpQuote = y + feeQuote - claimFunded`, `lpBase = x + feeBase`,
   `unpaidQuote += y + feeQuote`, `unpaidBase += x + feeBase`.
   No arithmetic step of the latch can revert for a lot that `bid` accepted (test M6).
4. Status `KnockedOut`, record the pool price and time, emit `KnockedOut`. `escrow` is left unchanged,
   so the floor stays pending for the holder (floor exercise until `expiry`, or forfeit by `claim`).

The latch makes no token transfer and no external call other than the PoolManager calls of steps 1 and 2
(one `modifyLiquidity` and up to two `mint`, base then quote), after the `extsload` of `slot0` that
`afterSwap` made. If it cannot complete, the swap reverts as a whole (`libraries/Hooks.sol` L137).

**`unlockCallback(bytes)`** — `onlyPoolManager`. The PoolManager only calls it on the address that called
`unlock` (`PoolManager.sol` L110), so it can only run for an unlock the hook opened.

### 5.4 The right (`RangeCallRight`, ERC-6909)

`balanceOf(owner, id)` is 1 if `holderOf[id] == owner`, otherwise 0. `transfer`, `transferFrom`,
`approve`, `setOperator`, `allowance`, `isOperator`, `supportsInterface` follow ERC-6909, with the
`Transfer`, `Approval` and `OperatorSet` events.

- `transfer` and `transferFrom` revert with `InvalidRightAmount()` unless `amount == 1`, with
  `ZeroAddress()` for a zero receiver, with `NotHolder()` if the sender does not own the right, and with
  `RightNotTransferable()` unless the series is in phase `Live`, or is `KnockedOut` with the claim unpaid.
- An operator or a spender with allowance may move the right. Only the owner may call `exercise` or
  `claim`.
- The right is minted in `bid` and burned in `exercise`, `claim` and the lapse `close`.

### 5.5 Views

```solidity
function phase(uint256 id) external view returns (Phase);
function quote(uint256 id) external view
    returns (uint256 price, uint256 claimNow, uint256 baseNow, uint256 strikeForAll, bool untouched);
function seriesSlots(uint256 id) external view returns (bytes32[14] memory); // raw slots s0-s13 (§3.2)
function sharesOf(uint256 id, address lp) external view returns (uint128 shares, bool premiumClaimed);
function poolKey() external view returns (PoolKey memory);
function activeSeries() external view returns (uint256 id0, uint256 id1); // 0 for a free entry
// getters of the public immutables, on RangeCallHook (not in IRangeCall):
// baseIsCurrency0(), curator(), minLotQuote(), floorBps(); also poolManager() from BaseHook and the public constants
```

The hook has no `receipt`, `record` or `lpVsPlain` view. `RangeCallExerciseLens` holds the receipt and
prepares exercises:

```solidity
function receipt(IRangeCall hook, uint256 id) public view returns (IRangeCall.Receipt memory);
function prepareExercise(RangeCallHook hook, uint256 id, uint128 baseToBuy, uint16 toleranceBps,
                         bytes calldata callbackData)
    external view returns (ExerciseQuote memory q, bytes memory callData);
function prepareExerciseWithMinBase(RangeCallHook hook, uint256 id, uint128 baseToBuy, uint128 minBaseBought,
                                    uint16 toleranceBps, bytes calldata callbackData)
    external view returns (ExerciseQuote memory q, bytes memory callData);
```

`receipt` decodes `hook.seriesSlots(id)` with `RangeCallReceipts.read` and computes `lpVsPlain` (§6.7).
`prepareExercise` quotes an exercise in this block and returns the call data the holder sends to the hook
itself. On a `Live` series it uses `quote()`. On a `KnockedOut` series with the floor pending it uses
`claimNow = claimFunded`, `baseNow = escrow` and `strikeForAll = strikeQuote(escrow)`. `minClaim` is the
claim lowered by `toleranceBps`, rounded up, and `maxStrike` the strike raised by it, rounded down. It
reverts `InvalidTolerance()` if `toleranceBps > 10_000`, `WrongPhase(phase)` in any other phase (and on a
knocked-out series without a pending floor, with its claim paid, or at or after `expiry`), and
`NothingToExercise()` if both the base and the claim are zero. `prepareExerciseWithMinBase` also reverts
`BaseBelowMin()` if the quoted base is below `minBaseBought`.

`quote`: `price` is the auction price now (§6.6, floor included), and 0 unless `phase(id) == Auction` (so a
`Void` series inside its auction window, stale or below `minLotQuote`, reports no price); `claimNow` is
what an exercise in this block would find, computed with §6.2–6.4 from the pool price and the range alone
(0 for a series without a position); `baseNow = x + escrow`, the range left plus the floor;
`strikeForAll = strikeQuote(baseNow)`; `untouched = !stale(id)`. In `Open` and `Auction` nothing is
escrowed yet, and the amounts are the split a sale in this block would make (§0.2 rule 2):
`baseNow = base0 + e` and `claimNow = 0`.
The three amounts are reported only in a phase where a bid or an exercise can succeed: `Live` (what an
exercise finds), and `Open` and `Auction` (the lot a sale would fix now, with `claimNow == 0` for an
untouched range). In `None`, `Void`, `Lapsed` and every closed phase all four amounts are 0; in particular
a `Live` series at or after `expiry` reports zeros, because the exercise reverts with `WrongPhase(Lapsed)`
(fix round 1, finding money-2). A `KnockedOut` series reports zeros also while its floor is pending; the
lens quotes that case.
These values hold only at the current pool state. An exercise that copies `claimNow` into `minClaim` or
`strikeForAll` into `maxStrike` reverts after any trade of one wei in the unfavourable direction; the
push-proof call of §5.2 uses `minClaim = 0` and `maxStrike = strikeQuote(base0 + escrow)` instead
(`notionalQuote` when `floorBps = 0`).
`Receipt` is defined in §6.7. There is no `Record` type.

### 5.6 Callback interface

```solidity
interface IRangeCallCallback {
    function onExercise(uint256 id, uint256 baseBought, uint256 quoteOwed, uint256 claimAmount,
                        bytes calldata data) external;
}
```

Called on the exercising holder, inside the hook's unlock. On return the holder must own `quoteOwed`
quote tokens and have approved the hook for them, and any PoolManager deltas it opened itself must be
settled; otherwise the whole exercise reverts.

### 5.7 Events

| Event | Fields |
| --- | --- |
| `SeriesOpened` | `id` (indexed), `curator` (indexed), `tickLower`, `tickUpper`, `auctionStart`, `auctionEnd`, `expiry`, `reserveBps`, `maxBase` |
| `Deposited` | `id` (indexed), `lp` (indexed), `liquidity`, `baseIn` (the range base) |
| `Withdrawn` | `id` (indexed), `lp` (indexed), `liquidity`, `baseOut` (the range base) |
| `RangeEntered` | `id` (indexed), `tick` |
| `Sold` | `id` (indexed), `bidder` (indexed), `to` (indexed), `premium`, `base0`, `notionalQuote` |
| `PremiumClaimed` | `id` (indexed), `lp` (indexed), `amount` |
| `Exercised` | `id` (indexed), `holder` (indexed), `baseBought`, `strikePaid`, `claimAmount`, `sqrtPriceX96` |
| `KnockedOut` | `id` (indexed), `claimFunded`, `sqrtPriceX96` |
| `ClaimPaid` | `id` (indexed), `holder` (indexed), `amount` |
| `Closed` | `id` (indexed), `status` (`Unsold` or `Expired`), `lpBase` (escrow included), `lpQuote`, `sqrtPriceX96` |
| `FloorSettled` | `id` (indexed), `baseBought`, `toLps`. A floor exercise emits `(baseBought, e - baseBought)`; `claim`, and `redeem` from `expiry` on, emit `(0, e)` |
| `Redeemed` | `id` (indexed), `lp` (indexed), `baseOut`, `quoteOut` |

### 5.8 Errors

`NotCurator`, `InvalidTicks`, `InvalidWidth`, `TooCloseToPrice`, `InvalidSchedule`, `InvalidReserve`,
`TooManySeries`, `WrongPhase(Phase current)`, `LotTooLarge`, `BaseInAboveMax`, `WithdrawClosed`,
`InsufficientShares`, `AuctionVoid`, `RangeTraded`, `TooCloseToStrike`, `LotTooSmall`, `PriceAboveMax`,
`NotHolder`, `ClaimBelowMin`, `StrikeAboveMax`, `BaseBelowMin`, `NothingToExercise`, `NoShares`,
`AlreadyPaid`, `PaymentMismatch`, `UnexpectedDelta`, `PoolBound`, `UnsupportedCurrency`, `InvalidFee`,
`InvalidMinLot`, `ZeroAddress`, `ZeroAmount`, `InvalidRightAmount`, `RightNotTransferable`, `Reentrancy`,
`InvalidFloor`, `FloorPending`; plus `NotPoolManager` and `HookNotImplemented` from `BaseHook`, and
`InvalidTolerance` on `RangeCallExerciseLens`. (`PriceInsideRange` and
`BaseExceedsRemaining` of revision 1 are removed, §12.)

---

## 6. Formulas

All arithmetic is integer. `Q96 = 2^96`. `mulDiv` and `mulDivUp` are `FullMath.mulDiv` and
`FullMath.mulDivRoundingUp` (floor and ceiling of `a*b/d` with a 512-bit product). `A0` and `A1` are
`SqrtPriceMath.getAmount0Delta(a, b, L, false)` and `SqrtPriceMath.getAmount1Delta(a, b, L, false)`
(L188–211, L234–254): the rounded-down amounts the pool returns when liquidity `L` is removed between two
sqrt prices.

```
A0(a, b, L) = floor( floor( L * Q96 * (b - a) / b ) / a )        a < b
A1(a, b, L) = floor( L * (b - a) / Q96 )
```

For a series: `sL = TickMath.getSqrtPriceAtTick(tickLower)`, `sU = TickMath.getSqrtPriceAtTick(tickUpper)`,
`sP` and `tick` are the pool's `slot0` values, `L` is `series.liquidity`. The functions of
`RangeCallMath` take sqrt prices, not ticks, so the test vector of §6.10 can be fed to them directly.

### 6.1 The two token orders

| Quantity | base is `currency0` | base is `currency1` |
| --- | --- | --- |
| Pool price `P = currency1 / currency0` | quote per base | base per quote; the price of this document is `1 / P` |
| Price rises when | `tick` rises (`zeroForOne = false` swaps) | `tick` falls (`zeroForOne = true` swaps) |
| `K1` | `sL^2 / Q96^2` | `Q96^2 / sU^2` |
| `K2` | `sU^2 / Q96^2` | `Q96^2 / sL^2` |
| `sqrt(K1*K2) - K1` | `sL * (sU - sL) / Q96^2` | `Q96^2 * (sU - sL) / (sL * sU^2)` |
| `baseOf(L)` | `A0(sL, sU, L)` | `A1(sL, sU, L)` |

### 6.2 What a removal returns

`PoolManager.modifyLiquidity` returns `callerDelta` (principal plus fees) and `feesAccrued`
(`PoolManager.sol` L159–171). The hook takes `principal = callerDelta - feesAccrued` and never recomputes
it. The principal for removing `L` is (`libraries/Pool.sol` L209–236):

| Pool tick | `principal.amount0` | `principal.amount1` |
| --- | --- | --- |
| `tick < tickLower` | `A0(sL, sU, L)` | 0 |
| `tickLower <= tick < tickUpper` | `A0(sP, sU, L)` | `A1(sL, sP, L)` |
| `tick >= tickUpper` | 0 | `A1(sL, sU, L)` |

| Symbol | base is `currency0` | base is `currency1` |
| --- | --- | --- |
| `x` (base left in the range) | `principal.amount0` | `principal.amount1` |
| `y` (quote the range has collected) | `principal.amount1` | `principal.amount0` |
| `feeBase` | `feesAccrued.amount0` | `feesAccrued.amount1` |
| `feeQuote` | `feesAccrued.amount1` | `feesAccrued.amount0` |

`base0 = baseOf(L)` is fixed at `bid`. `sold = base0 - x`; `0 <= x <= base0` always.
The views use the same table with `SqrtPriceMath` directly, so `quote()` equals what an exercise in the
same block obtains.

### 6.3 Strike payment — `strikeQuote(n) = ceil(K1 * n)`, rounded up twice, in the LPs' favour

```
base is currency0:   strikeQuote(n) = mulDivUp( mulDivUp(n, sL, Q96), sL, Q96 )
base is currency1:   strikeQuote(n) = mulDivUp( mulDivUp(n, Q96, sU), Q96, sU )
```

`strikeQuote(0) = 0`. `notionalQuote = strikeQuote(base0)`.

### 6.4 Cash claim

```
claim = min( capQuote(base0), max(0, y - strikeQuote(sold)) )        (saturating subtraction)
```

In real numbers, with `s = sqrt(price)`: `claim = L * (s - sqrt(K1))^2 / s`; it is zero at K1, increases
with the price, and reaches `base0 * (sqrt(K1*K2) - K1)` at K2.

In integers the claim is `y - strikeQuote(sold)` with `sold = base0 - x` the difference of two amounts the
pool floors independently, so `sold` is exact only to within one base wei. When `sold` steps up by one
wei, `strikeQuote(sold)` rises by about `u` while `y` grows smoothly, so the integer claim can fall by up
to `u + 2` wei between two nearby higher prices, and can exceed its real-number value by up to about `u`.
The claim is therefore monotone only up to `u + 2` (test M3), and the LPs' guarantee is the inequality
of I8 (`claimFunded <= max(0, y - strikeQuote(sold))`, `claimFunded <= capQuote(base0)`), not "the claim
is never above its real value".

### 6.5 Cap — `capQuote(b) = floor(b * (sqrt(K1*K2) - K1))`, rounded down

```
base is currency0:   capQuote(b) = mulDiv( mulDiv(b, sL, Q96), sU - sL, Q96 )
base is currency1:   capQuote(b) = mulDiv( mulDiv( mulDiv(b, Q96, sU), Q96, sL ), sU - sL, sU )
```

At a knock-out `x = 0`, `sold = base0` and `y` is the full-range amount, so
`claimFunded = min(capQuote(base0), max(0, y - notionalQuote))`, computed with the stored `notionalQuote`
and a saturating subtraction. The uncapped term differs from `capQuote(base0)` by rounding of about `u`
in either direction (in the vector of §6.10 it is 96 wei above); the `min` gives any excess to the LPs.
For a dust lot the uncapped term is negative (for example `L = 42` in the default range gives
`base0 = 1`, full-range `y = 1`, `strikeQuote(1) = 3`); the `max(0, ·)` keeps the latch from reverting,
and the floor `MIN_LOT_QUOTE_FLOOR` on `minLotQuote` (§8) keeps such lots from being sold at all. With
`strikeQuote(base0) >= MIN_LOT_QUOTE_FLOOR`, `y - notionalQuote >= 0` and `capQuote(base0) > 0` for
every allowed width and tick (an exact-integer search over the whole usable tick range, both orders,
found no exception; test M6 fuzzes it).

### 6.6 Auction price

```
fl    = floor(liquidity * floorBps / (10_000 + floorBps)) (liquidity the sale moves out of the range)
base0 = baseOf(liquidity - fl),   e = baseOf(fl)         (the range the sale leaves, and the floor)
N     = strikeQuote(base0) + strikeQuote(e)              (notionalQuote plus the floor's strike value)
R     = mulDivUp(N, reserveBps, 10_000)                  (reserve)
C     = capQuote(base0 + e)                              (cap)
S     = max(R, min(C, AUCTION_START_MULTIPLE * R))       (start price)
price(t) = S - floor( (S - R) * (t - auctionStart) / (auctionEnd - auctionStart) )
           for auctionStart <= t < auctionEnd
```

`base0` here is the range lot the sale leaves and `e` the floor it moves out; during the auction neither
exists in storage yet (the escrow is 0 until the sale), and the sale stores exactly these values. The
stored `notionalQuote`, the `Sold` event and the minimum lot (`LotTooSmall`) stay range-only. With
`floorBps = 0`, `fl` and `e` are 0 and `N`, `C` are the range-only `strikeQuote(base0)` and
`capQuote(base0)`.

The price never falls below `R` and never rises. The liquidity is frozen during the auction (`deposit`
and `withdraw` need phase `Open`), and with it the split, so `N`, `R`, `C`, `S` are constants of the
auction.
With `reserveBps <= MAX_RESERVE_BPS` and a width of at least `MIN_WIDTH_TICKS`, `R < C` and the outer
`max` never binds; it is kept as a guard. With a floor the same reasoning applies to the floor-inclusive
`N` and `C`, which both scale with `base0 + escrow` up to rounding (test
`test_F_auctionStart_capIncludesTheFloor_atMaxReserve` checks that at the largest reserve the start price
is `capQuote(base0 + escrow)`).

### 6.7 LP pots, shares, receipt, record

```
at exercise:   lpBase  = x + escrow - baseBought + feeBase    (x is the range principal; escrow = 0 after)
               lpQuote = y - claimFunded + strikePaid + feeQuote
at knock-out:  lpBase  = x + feeBase            (x = 0; escrow e stays pending)
               lpQuote = y - claimFunded + feeQuote
  then once, if e != 0:
    floor exercise:                 lpBase += e - baseBought,  lpQuote += strikePaid
                                    (unpaidBase += e - baseBought, unpaidQuote += strikePaid - claimFunded)
    claim, or redeem from expiry:   lpBase += e                (unpaidBase += e)
at close:      lpBase  = x + feeBase + escrow   (escrow = 0 after; only x + feeBase is minted)
               lpQuote = y + feeQuote            (claimFunded = baseBought = strikePaid = 0)

LP payout:     floor(lpBase * shares / liquidity),  floor(lpQuote * shares / liquidity),
               floor(premium * shares / liquidity)                    (all rounded down; dust stays)
```

`redeem` computes the payout only after a pending floor has settled: it reverts `FloorPending` before
`expiry` while `escrow != 0`, and from `expiry` on it releases the floor first. `claimPremium` is not held
back by the floor.

Value of `n` base at a sqrt price, rounded down, used only for reporting:

```
base is currency0:   valueQuote(sP, n) = mulDiv( mulDiv(n, sP, Q96), sP, Q96 )
base is currency1:   valueQuote(sP, n) = mulDiv( mulDiv(n, Q96, sP), Q96, sP )
```

Receipt — computed off the hook by `RangeCallExerciseLens.receipt(hook, id)`, through the library
`RangeCallReceipts.read`, which decodes `hook.seriesSlots(id)`. The hook stores no receipt. It is the
LPs' result against the same range without the right, both closed at the same instant:

```
lpVsPlain = int(premium) - int(claimFunded)
          - ( int(valueQuote(closeSqrtPriceX96, baseBought)) - int(strikePaid) )
```

It is 0 for an unsold series and `+premium` for a lapsed one. It is an accounting comparison at a price
that can be moved, before costs; it is not a measure of skill. With a floor it is only an estimate: the
floor is base a plain range never held, and floor base bought in a floor exercise after a knock-out is
valued at `closeSqrtPriceX96`, the knock-out price, not at the price of the exercise, so "closed at the
same instant" does not hold for it (§0.4 I18).

```solidity
struct Receipt {
    Status status; address curator; int24 tickLower; int24 tickUpper; uint40 expiry;
    uint128 liquidity; uint256 base0; uint256 notionalQuote; uint256 premium;
    uint256 claimFunded; bool claimPaid; uint256 baseBought; uint256 strikePaid;
    uint256 lpBase; uint256 lpQuote; uint256 feeBase; uint256 feeQuote;
    uint160 closeSqrtPriceX96; uint40 closedAt; int256 lpVsPlain; uint256 escrow;
}
```

`claimFunded` is what was funded for the holder; `claimPaid` says whether it has been withdrawn (true at
once for an exercise, a floor exercise included). `escrow` is the pending floor (slot s13).

There is no `Record` type, no curator record in storage, and no `record` or `lpVsPlain` view on the hook;
neither `bid` nor any closure writes a record. A per-curator record can be rebuilt from the events
`SeriesOpened`, `Sold`, `Exercised`, `KnockedOut` and `Closed` plus the series slots; the test fixture's
`_tally` does this, counting a floor exercise after a knock-out once (§0.1).

### 6.8 Rounding summary

| Quantity | Direction | Favours |
| --- | --- | --- |
| Range base paid at `deposit` | up (pool) | pool |
| Liquidity the sale moves out, `floorLiquidity = floor(liquidity * floorBps / (10_000 + floorBps))` | down | the range (the holder's floor is at most one liquidity unit short) |
| Floor base at the sale, `e = baseOf(floorLiquidity)`, as the removal returns it | down (pool) | pool |
| Principal and fees at removal, `base0`, `x`, `y` | down (pool) | pool |
| `strikeQuote` | up, twice | LPs |
| `capQuote` | down | LPs |
| `claim`, `claimFunded` | `y` down, `strikeQuote(sold)` up, but `sold` exact only to one base wei (§6.4) | LPs within `u`; the bound that holds exactly is I8 |
| Auction reserve `R` | up | LPs |
| Auction price | up (the decrement is rounded down) | LPs |
| LP payouts | down | nobody; dust stays in the hook |
| `valueQuote` | down | reporting only |

### 6.9 Identities that must hold exactly

```
quote:   y + feeQuote + strikePaid == claimFunded + lpQuote
base:    x + feeBase + escrowAtSale == baseBought + lpBase + escrow
strike:  strikePaid == strikeQuote(baseBought),   baseBought <= x + escrowAtSale
         (baseBought <= escrowAtSale for a floor exercise after a knock-out)
claim:   claimFunded <= max(0, y - strikeQuote(sold)),   claimFunded <= capQuote(base0)
LP:      lpQuote - feeQuote >= min(y, strikeQuote(sold)) + strikePaid
```

`x` is the range principal at closure. `escrowAtSale` is the escrow fixed at the sale (for an unsold
series, the escrow at `close`); `escrow` is the current value, non-zero only on a knocked-out series whose
floor is pending. With `floorBps = 0` both are 0.

### 6.10 Test vector (computed independently with exact integers from §6.2–6.7)

K1 = 102, K2 = 107.1, pool price 104, one base token, `L = 419067863433527719303`.

The vector has no floor. M1 checks it on `RangeCallMath` alone, with the range-only `N` and `C`. Its
auction rows and `lpVsPlain` rows match the hook only at `floorBps = 0`; with a floor the hook's `R` and
`S` come from the floor-inclusive bounds of §6.6.

| | base is `currency0` | base is `currency1` |
| --- | --- | --- |
| `sL` | `800165218570165943895202726488` | `7655698972289254318415999004` |
| `sU` | `819925359932179137502353493393` | `7844757044805548469560811044` |
| `sP` | `807971893372668502157933535636` | `7768960513198735597672437842` |

Both orders give the same amounts:

| Quantity | Value (wei) |
| --- | --- |
| `base0` | `999999999999999999` |
| `x` at price 104 | `599083336680689605` |
| `y` at price 104 | `41292470078630112523` |
| `sold` | `400916663319310394` |
| `notionalQuote = strikeQuote(base0)` | `101999999999999999906` |
| `capQuote(base0)` | `2518897812787903506` |
| `claim` at price 104 | `398970420060452333` |
| `strikeQuote(x)` | `61106500341430339717` |
| `valueQuote(sP, x)` | `62304667014791718917` |
| full-range `y` | `104518897812787903508` |
| `claimFunded` at knock-out | `2518897812787903506` (the uncapped term is `...903602`) |
| auction with `reserveBps = 20`: `R`, `S`, price at half time | `204000000000000000`, `816000000000000000`, `510000000000000000` |
| `lpVsPlain`, premium `5e17`, full purchase at 104 | `-1097137093421831533` |
| `lpVsPlain`, premium `5e17`, knock-out | `-2018897812787903506` |

### 6.11 Payoff shape (informative)

With the pool price equal to the price at which the holder can trade, a full exercise is worth
`W(p) = claim(p) + x(p) * (p - K1)`. `W` is zero at K1, concave, and equals the cap at K2, so on
`[K1, K2]` it is at least `(p - K1) / (sqrt(K2/K1) + 1)` per base token. This holds only for timely
exercise at an executable price and before costs; the prototype tests it on the math library only (M5).
That is the range part, and the whole value when `floorBps = 0`. A full live exercise also buys the
escrow at K1, so with a floor it is worth `claim(p) + (x(p) + escrow) * (p - K1)`. After a knock-out with
the floor pending, the floor exercise is worth `claimFunded + escrow * (p - K1)` until expiry.

---

## 7. PoolManager call sequences

### 7.1 Facts the design relies on, with their source

| # | Fact | Source |
| --- | --- | --- |
| F1 | `unlock` reverts with `AlreadyUnlocked` if already unlocked, calls `unlockCallback` on its caller, then reverts with `CurrencyNotSettled` unless every delta of every address is zero. | `PoolManager.sol` L104–114 |
| F2 | `initialize` needs no unlock. It skips `beforeInitialize` when the caller is the hook. | `PoolManager.sol` L117–142; `libraries/Hooks.sol` L171–182 |
| F3 | `modifyLiquidity`, `swap`, `take`, `settle`, `mint`, `burn` require the unlocked state; `sync` does not. | `PoolManager.sol` L96–99, L145–149, L187–191, L279, L291, L300, L322, L332 |
| F4 | `modifyLiquidity` uses `msg.sender` as position owner and the caller's `salt`, returns `callerDelta = principal + fees` and `feesAccrued`, and accounts `callerDelta` to `msg.sender`. | `PoolManager.sol` L159–171, L183 |
| F5 | For a hook modifying its own liquidity, no liquidity callback runs and the delta is returned unchanged. | `libraries/Hooks.sol` L195–206 (`noSelfCall`), L217 |
| F6 | Principal amounts by tick branch; positive liquidity rounds the amount owed up, negative liquidity rounds the amount returned down. | `libraries/Pool.sol` L206–237; `libraries/SqrtPriceMath.sol` L188–211, L234–254, L261–288 |
| F7 | Fees owed are `floor(growth * liquidity / 2^128)` and the position's stored fee growth is refreshed on every update. | `libraries/Position.sol` L76–102; `libraries/Pool.sol` L183–193 |
| F8 | `swap` writes the pool state, then calls `afterSwap`, then accounts the swapper's delta. A hook's own swap skips `afterSwap`. | `PoolManager.sol` L206–226; `libraries/Hooks.sol` L285–315 (L293) |
| F9 | A swap that stops exactly on an initialized tick price crosses it and leaves `tick = tickNext` moving up, `tickNext - 1` moving down. | `libraries/Pool.sol` L413–432, L439 |
| F10 | A failing hook call reverts the whole PoolManager call. | `libraries/Hooks.sol` L131–137 |
| F11 | Without `AFTER_SWAP_RETURNS_DELTA_FLAG` the `int128` returned by `afterSwap` is ignored; the return data must still start with the selector. | `libraries/Hooks.sol` L151–154, L159–163, L298–303 |
| F12 | `take` debits the caller's delta and transfers ERC-20 out. `mint` debits the caller's delta and credits ERC-6909 claims. `burn` credits the caller's delta and burns claims; no allowance is needed when `from` is the caller. | `PoolManager.sol` L291–297, L322–329, L332–336; `ERC6909Claims.sol` L13–22 |
| F13 | `sync(currency)` snapshots the PoolManager's balance; `settle()` credits `balance now - snapshot` to its caller and returns it. | `PoolManager.sol` L279–288, L300–302, L349–365 |
| F14 | Slot0, fee growth inside a range and a position's stored fee growth can be read through `extsload`. | `libraries/StateLibrary.sol` L40–63, L230–242, L298–322 |
| F15 | A tick that is not a multiple of the tick spacing cannot be initialized. | `libraries/TickBitmap.sol` L47–63 |
| F16 | Fee growth can be increased by donations to in-range liquidity; the tokens are real and are paid by the donor. | `libraries/Pool.sol` L466–480; `interfaces/IPoolManager.sol` L130–132 |
| F17 | The unlock pattern (unlock, act, settle or take, return) and the order `sync` → transfer → `settle`. | `src/test/PoolSwapTest.sol` L35–46, L48–116; `test/utils/CurrencySettler.sol` L19–35, L43–45 |
| F18 | A revert inside a hook callback reaches the caller wrapped as `WrappedError(hook, callback selector, reason, HookCallFailed selector)`. `unlockCallback` is called directly by `unlock`, so its reverts bubble up unwrapped. | `libraries/Hooks.sol` L131–137, L74; `libraries/CustomRevert.sol` L11, L83–118; `PoolManager.sol` L110 |
| F19 | Anyone can raise the hook's claim balance without calling the hook: `ERC6909.transfer` to the hook, or `mint(hook, id, n)` from any unlocked caller. Anyone can send it ERC-20 tokens. | `ERC6909.sol` L25–33; `PoolManager.sol` L322–329 |
| F20 | Inside an unlock a caller's delta may be non-zero between calls; only the end of `unlock` requires every delta to be zero. A swap made in `onExercise` therefore calls `afterSwap` while the hook carries `-owed` in quote. | `PoolManager.sol` L110–112, L221, L300–302, L364 |

F2, F8, F9, F10 and the sequences 7.6 and 7.8 were also observed in a throwaway test against the real
PoolManager while writing this document: the constructor creating the pool and the gate rejecting a
second one; the latch in both token orders, stopping exactly on the cap tick price; a swap stopping one
unit short of it, which does not latch; an exact-output crossing; a crossing swap given too little gas,
which reverts as a whole; and, for base = `currency0`, pots minted before payment with a callback that
swaps inside the hook's unlock, and a callback that does not pay. That test is not part of the
repository. In it a crossing swap cost about 266k gas with one latch and about 128k without; treat these
as indicative only.

### 7.2 `deposit`

Inside `unlock` → `unlockCallback`:

1. `modifyLiquidity(key, {tickLower, tickUpper, +liquidity, bytes32(id)}, "")`. In phase `Open` the tick
   is outside the range on the near side, so the principal is `-(ceil amount of base)` and nothing in
   quote; fees are zero because the series is not stale. Check exactly that: `feesAccrued == 0`, quote
   amount of `callerDelta == 0`, base amount `< 0`, otherwise `UnexpectedDelta()`. `baseIn = rangeIn` is
   minus the base amount; then `BaseInAboveMax()` if `baseIn > maxBaseIn`. Hook delta: `-rangeIn` in base.
2. `sync(base)`.
3. `base.safeTransferFrom(lp, poolManager, baseIn)`.
4. `settle()`; it must return `baseIn`. Hook delta: 0. The call returns `baseIn`. No claims are minted.

### 7.3 `withdraw`

Before `unlock`: shares and `series.liquidity` fall.

1. `modifyLiquidity(key, {tickLower, tickUpper, -liquidity, bytes32(id)}, "")`. Check `feesAccrued == 0`,
   quote amount of `callerDelta == 0`, base amount `>= 0`, otherwise `UnexpectedDelta()`. Hook delta:
   `+rangeOut`.
2. `take(base, lp, rangeOut)`. Hook delta: 0. The call returns `baseOut = rangeOut`.

### 7.4 `bid`

First, if `floorLiquidity != 0` (it is 0 when `floorBps = 0`, and the sale then makes no liquidity
call):

1. `modifyLiquidity(key, {tickLower, tickUpper, -floorLiquidity, bytes32(id)}, "")`. Check
   `feesAccrued == 0`, quote amount of `callerDelta == 0`, base amount `>= 0` and equal to
   `baseOf(floorLiquidity)`, otherwise `UnexpectedDelta()`. Hook delta: `+e` in base.
2. `mint(hook, base.toId(), e)` (skip if 0); `escrow = e`. Hook delta: 0.

Then, in the same unlock, the premium:

3. `sync(quote)`.
4. `quote.safeTransferFrom(bidder, poolManager, price)`.
5. `settle()`; it must return `price`. Hook delta: `+price` in quote.
6. `mint(hook, quote.toId(), price)`. Hook delta: 0. `unpaidQuote += price`.

A revert in any step undoes the whole `bid`: no premium is taken, no right is minted and the position is
whole. The base never leaves the PoolManager: it moves from the pool's position to the hook's claims.

### 7.5 Payouts: `claimPremium`, `claim`, `redeem`

For each currency with a non-zero amount:

1. `burn(hook, currency.toId(), amount)`. Hook delta: `+amount`.
2. `take(currency, recipient, amount)`. Hook delta: 0.

`unpaidBase` / `unpaidQuote` of the series decrease by the amounts paid. A zero amount makes no call at
all, so no transfer of that token is attempted. Amounts come from the series' fields and the LP's
shares (§6.7), never from a balance (§3.5).

Before paying, `claim` forfeits a pending floor to the LPs, and `redeem` reverts `FloorPending()` while the
floor is pending before `expiry` and otherwise releases it first: `lpBase += e`, `unpaidBase += e`,
`escrow = 0`, `FloorSettled(id, 0, e)`. The release makes no PoolManager call, because the floor is
already held as claims. On a `KnockedOut` series `lpBase` and `unpaidBase` are therefore fixed only after
the floor has settled.

### 7.6 `exercise`

Step 1 of §5.2 is written before `unlock`. On a live series it sets `Exercised`, burns the right and
releases the watch entry. On a `KnockedOut` series it admits only a pending floor (`escrow != 0` and
`now < expiry`, otherwise `WrongPhase(phase)`; the `claimPaid` test there is unreachable because the right is burned first) and only burns the right; the status stays
`KnockedOut` and there is no watch entry left to release. Inside `unlockCallback`, on a live series
(`x` is the range principal):

| Step | Call | Hook delta, base | Hook delta, quote |
| --- | --- | --- | --- |
| 1 | read `slot0` (`extsload`) | 0 | 0 |
| 2 | `modifyLiquidity(key, {tickLower, tickUpper, -L, bytes32(id)}, "")` | `x + feeBase` | `y + feeQuote` |
| 2b | compute the claim from the range `x, y`; `burn(hook, base.toId(), escrow)` (skip if 0) and `escrow = 0`; then the guards | `x + escrow + feeBase` | `y + feeQuote` |
| 3 | `mint(hook, base.toId(), lpBase)` (skip if 0), `lpBase = x + escrow - baseBought + feeBase` | `baseBought` | `y + feeQuote` |
| 4 | `mint(hook, quote.toId(), lpQuote)` (skip if 0) | `baseBought` | `claimAmount - strikePaid` |
| 5 | `take(base, holder, baseBought)` (skip if 0) | 0 | `claimAmount - strikePaid` |
| 6a | if `claimAmount > strikePaid`: `take(quote, holder, claimAmount - strikePaid)` | 0 | 0 |
| 6b | otherwise `owed = strikePaid - claimAmount`, no call | 0 | `-owed` |
| 7 | if `data.length > 0`: `holder.onExercise(id, baseBought, owed, claimAmount, data)` | 0 | `-owed` |
| 8 | if `owed > 0`: `sync(quote)`; `quote.safeTransferFrom(holder, poolManager, owed)`; `settle()` must return `owed` | 0 | 0 |

On a `KnockedOut` series with the floor pending (T9b), with `e = escrow`, steps 2–4 are replaced; step 1
and steps 5–8 run as in the table:

| Step | Call | Hook delta, base | Hook delta, quote |
| --- | --- | --- | --- |
| 2′ | no `modifyLiquidity`; `burn(hook, base.toId(), e)`, `escrow = 0` | `e` | 0 |
| 3′ | guards (`ClaimBelowMin`, `StrikeAboveMax`, `BaseBelowMin`, `NothingToExercise`) with `claimAmount = claimFunded`, `baseBought = min(baseToBuy, e)`; bookkeeping of §5.2 | `e` | 0 |
| 4′ | `mint(hook, base.toId(), e - baseBought)`; `burn(hook, quote.toId(), claimAmount)`; `mint(hook, quote.toId(), strikePaid)` (each skipped if 0); emit `FloorSettled(id, baseBought, e - baseBought)` | `baseBought` | `claimAmount - strikePaid` |

Inside step 7 the PoolManager is unlocked. The holder may call `swap`, `sync`, `settle`, `take` on it
directly with its own deltas. Such a swap reaches the hook's `afterSwap` (the swapper is not the hook),
which may latch the *other* active series; the latch is delta-neutral (§7.8), so it composes with the
open `-owed`. The exercised series is already final and no longer in the watch slot. A nested `unlock`
is impossible (F1). Between the hook's `sync` and `settle` in step 8 nothing else runs.

### 7.7 `close`

1. `modifyLiquidity(key, {tickLower, tickUpper, -L, bytes32(id)}, "")`. Hook delta: `callerDelta`.
2. `mint(hook, base.toId(), x + feeBase)`, then `mint(hook, quote.toId(), y + feeQuote)` (skip zeros);
   together these are exactly `callerDelta`. Base is minted first, which is `currency1` when the base is
   `currency1`. Hook delta: 0.
3. read `slot0`, after the removal, for `closeSqrtPriceX96`.

Then `lpBase = x + feeBase + escrow` (the escrow is already claims and is not minted), `escrow = 0`,
`unpaidBase = lpBase`, and `unpaidQuote` increases by `y + feeQuote`. `Closed.lpBase` includes the escrow;
no `FloorSettled` is emitted.

When `liquidity == 0` there is no unlock and no PoolManager state call: `close` reads `slot0` and writes
the closure directly.

### 7.8 The latch, inside another party's swap

```
swapper → router → PoolManager.unlock → router.unlockCallback → PoolManager.swap
    Pool.swap writes slot0, liquidity, fee growth                         (PoolManager.sol L206–217)
    Hooks.afterSwap → RangeCallHook.afterSwap                             (PoolManager.sol L221)
        extsload slot0
        PoolManager.modifyLiquidity(key, {tickLower, tickUpper, -L, bytes32(id)}, "")
            no liquidity callbacks (self-call); delta accounted to the hook    (hook delta = +callerDelta)
        PoolManager.mint(hook, base.toId(), x + feeBase)                  (skip if 0)
        PoolManager.mint(hook, quote.toId(), y + feeQuote)                (skip if 0)   (hook delta = 0)
        return (afterSwap.selector, 0)
    swapper's delta accounted                                             (PoolManager.sol L226)
router settles and takes; unlock ends with every delta zero               (PoolManager.sol L112)
```

At a knock-out the position is entirely quote (F6, third or first row of §6.2), so one `mint` carries the
principal and both may carry fees. The swapper's `BalanceDelta` is unchanged by the latch (F11). The
swapper pays the gas.

The latch does not touch `escrow`. The floor stays outside the pool as the hook's base claims: the holder
can buy it until `expiry` (floor exercise) or forfeit it by `claim`, and otherwise it goes to the LPs at
the first `redeem` from `expiry` on. The swapper's delta is the same as with `floorBps = 0` (test
`test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin`).

### 7.9 Operations without a PoolManager state call

`openSeries`, `afterSwap` when it only sets the `Entered` mode, the right's transfers, and all views use
`extsload` at most.

---

## 8. Hard limits and constants

All are compile-time constants except the constructor immutables `minLotQuote` and `floorBps` and the
per-series `openSeries` inputs `reserveBps` and `maxBase`. None can be changed after deployment (or, for
the per-series inputs, after `openSeries`).

| Name | Value | Reason |
| --- | --- | --- |
| `HOOK_FLAGS` | `0x2040` | `beforeInitialize` and `afterSwap`; nothing else (D1). |
| `MAX_ACTIVE_SERIES` | 2 | At most two live series (D3). The prototype counts series that are open or in auction against the same two entries, so `afterSwap` reads one slot and a crossing swap pays for at most two latches. |
| `MIN_OPEN_DISTANCE_TICKS` | 100 | A series is opened at least about 1 % out of the money, so it starts with no claim and is unlikely to be entered before it is sold. |
| `MIN_BID_DISTANCE_TICKS` | 50 | A bid needs the price about 0.5 % outside the range, so drift towards the strike cannot be bought at a decayed auction price (D7). A filter, not a guarantee. |
| `MIN_WIDTH_TICKS` | 480 | K2/K1 of at least about 1.049. Narrower ranges knock out too often and leave a cap too small to auction. |
| `MAX_WIDTH_TICKS` | 960 | K2/K1 of at most about 1.101. Wider ranges were outside what the design studied. |
| `MAX_TERM` | 7 days | `expiry - auctionStart`. LPs cannot leave a live series; a week bounds the lock. |
| `MIN_AUCTION` | 10 minutes | Long enough for the price to fall in visible steps. |
| `MAX_AUCTION` | 2 hours | Bounds how stale an auction price can become and how long LPs wait for an unsold lot (D8). |
| `MAX_LEAD` | 1 day | `auctionStart - now` at `openSeries`. Bounds how long an unsold series can occupy one of the two entries (1 day + 2 hours). |
| `WITHDRAW_CUTOFF` | 30 minutes | `withdraw` reverts with `WithdrawClosed` from `auctionStart - WITHDRAW_CUTOFF` on; `deposit` stays open until `auctionStart`. A depositor cannot empty the lot in the last block before the auction, and room it releases before the cut-off can be refilled (known limit 8, Q17). A series opened less than 30 minutes before its `auctionStart` has no withdrawal window. |
| `MIN_LOT_QUOTE_FLOOR` | `1e6` quote wei | Lower bound for the constructor's `minLotQuote`. With `strikeQuote(base0) >= 1e6` the knock-out term `y - notionalQuote` is non-negative and `capQuote(base0) > 0` for every allowed width and tick (§6.5, M6). One whole token of a 6-decimal quote token. |
| `MIN_RESERVE_BPS` | 10 | The curator cannot set a zero reserve (D8). |
| `MAX_RESERVE_BPS` | 200 | Keeps the reserve below the cap for every allowed width (the cap is at least about 2.43 % of the notional at 480 ticks), so the auction never starts below its reserve. |
| `AUCTION_START_MULTIPLE` | 4 | Start price `S = max(R, min(C, 4R))` (D8), with `R = ceil((notionalQuote + strikeQuote(escrow)) * reserveBps / 10_000)` and `C = capQuote(base0 + escrow)` (§6.6). |
| `BPS` | 10,000 | Basis-point denominator. |
| `minLotQuote` (immutable) | constructor, `>= MIN_LOT_QUOTE_FLOOR` | A lot too small to be worth an exercise transaction must not be sold; such a lot is `Void` from `auctionStart`. The lot is the range the sale would leave, `strikeQuote(baseOf(liquidity − floorLiquidity))`; the floor is excluded in `phase` and in `bid`'s `LotTooSmall` (test `test_F_minimumLot_isTheRangeTheSaleLeaves`). Depends on the quote token's decimals, hence per deployment. |
| `floorBps` (immutable) | constructor, `0..10,000`; above 10,000 reverts `InvalidFloor()` | Floor escrowed outside the pool from the sale on: the sale moves `floor(liquidity * floorBps / (10_000 + floorBps))` of the liquidity out of the range, so the floor is `floorBps` of the base left there. 10,000 (half of the deposit) is accepted and tested. |
| `reserveBps` (per series) | `openSeries` input in `[MIN_RESERVE_BPS, MAX_RESERVE_BPS]`, else `InvalidReserve()` | Auction reserve in basis points of the floor-inclusive `N` of §6.6 (D8). Stored in slot s1. |
| `maxBase` (per series) | `openSeries` input, non-zero | Per-series size cap (D8). It bounds `baseOf(liquidity)` (`LotTooLarge`), which is everything the series holds: the floor comes out of that at the sale. `maxBaseIn` bounds what a deposit pays, the range amount (`BaseInAboveMax`). |

Token and pool restrictions: static fee greater than zero; no native currency; standard ERC-20 only
(`settle()` must return exactly the amount requested, which rejects fee-on-transfer tokens).

---

## 9. Invariants

Each is checked by at least one test of section 10. The floor invariants F1–F8 are stated in §0.4 and are
checked by the floor tests listed in §10.3 (V1 on the floor instances, V3, FL1).

| # | Invariant |
| --- | --- |
| I1 | The hook address ends in `0x2040`; `getHookPermissions` sets only `beforeInitialize` and `afterSwap`; no return-delta permission. |
| I2 | Exactly one pool uses the hook. `initialize` of any other key with this hook, by anyone, reverts. `beforeInitialize`, `afterSwap` and `unlockCallback` revert for any caller other than the PoolManager. |
| I3 | Custody. After every call: `PoolManager.balanceOf(hook, quote) >= Σ over series unpaidQuote` and `PoolManager.balanceOf(hook, base) >= Σ over series (escrow + unpaidBase)`, with equality and a zero ERC-20 balance of the hook in any run in which nobody sent claims or tokens to the hook (F19). A test invariant only: the hook never reads these balances (§3.5). Donations change no payout and block none. |
| I4 | `afterSwap` leaves the hook's PoolManager delta in each currency exactly as it found it: zero for a third party's swap, `-owed` in quote for a swap made inside `onExercise` (F20). The delta is zero in both currencies when each external entry point of §5.2 returns and after any third party's swap. |
| I5 | Swap neutrality. A swap that triggers the latch or the `Entered` flag returns the same `BalanceDelta` as the same swap from the same state with the hook's reaction switched off. |
| I6 | Latch completeness. After any successful swap, no series is in phase `Live` with the pool tick at or beyond its cap tick. |
| I7 | Latch exactness. At a knock-out the claims minted equal `callerDelta`; `x == 0`; `y` equals the full-range amount of §6.2; `claimFunded == min(capQuote(base0), max(0, y - notionalQuote))` (saturating); no step of the latch reverts for a lot with `notionalQuote >= minLotQuote`. |
| I8 | Solvency. `claimFunded <= max(0, y - strikeQuote(sold))` and `claimFunded <= capQuote(base0)`; `lpQuote - feeQuote >= min(y, strikeQuote(sold)) + strikePaid`. |
| I9 | Conservation, exact. Quote: `y + feeQuote + strikePaid == claimFunded + lpQuote` after every closure step (live exercise, latch, floor exercise, `claim`, release at `redeem`). Base: `x + feeBase + escrowAtSale == baseBought + lpBase + escrow` (§6.9). |
| I10 | Strike. `strikePaid == strikeQuote(baseBought)`. Live: `baseBought = min(baseToBuy, x + escrow)`, the claim from the range only. After a knock-out: `baseBought = min(baseToBuy, escrowAtSale)` and `claimAmount = claimFunded`. The holder's balances change by exactly `+baseBought` base and `claimAmount - strikePaid` quote (without a callback). |
| I11 | Pays once. A right pays by one live exercise, one floor exercise or one `claim`, and then no longer exists. A knocked-out right can be exercised only for a pending floor, before `expiry`; otherwise its holder's `exercise` reverts `WrongPhase(KnockedOut)`. After a floor exercise or a `claim`, `exercise` and `claim` revert `NotHolder`. |
| I12 | Hard lapse. At `now >= expiry`: `exercise` reverts (`WrongPhase(Lapsed)` on a live series, `WrongPhase(KnockedOut)` for the floor exercise), the latch does not fire, a `Live` right cannot be transferred, `close` gives the whole position and the escrow to the LPs, the first `redeem` of a knocked-out series releases a pending floor to the LPs, and the holder receives nothing except the claim (I13). A knocked-out right with its claim unpaid stays transferable after `expiry`. At `now == expiry - 1` exercise still works. |
| I13 | A knock-out claim never lapses: unless the holder took it with a floor exercise, `claim` pays `claimFunded` at any later time, also after `expiry` and after every LP has redeemed (while the floor is pending, LPs can redeem only from `expiry` on). `claim` also forfeits a pending floor to the LPs. |
| I14 | Stale auction. Every successful `bid` has mode `PreSale`, unchanged fee growth, distance of at least 50 ticks, `claimNow == 0` and `baseNow == base0 + escrow` (`base0` when `floorBps = 0`; the `quote()` check of U7 runs only at `floorBps = 0`). A series whose range was entered before a bid can only become `Unsold`, and `close` works at once. |
| I15 | Auction price. `S == max(R, min(C, 4R))` with `R` and `C` the floor-inclusive values of §6.6; `R <= price(t) <= S`; `price` is non-increasing in `t`; the bidder pays exactly `price(block.timestamp)`. |
| I16 | Bounds. Every opened series satisfies §8; at most two series are in status `PreSale` or `Live`; `baseOf(liquidity) <= maxBase`. |
| I17 | LP accounting. Each LP receives `floor(pot * shares / liquidity)` of each pot and of the premium, once, in every order of `claimPremium` and `redeem`; the dust left per pot is less than the number of LPs, in wei. |
| I18 | Receipt. `receipt` is on the lens. For `floorBps = 0` and a shadow position with the same ticks and liquidity removed at the same pool state: `lpBase == shadowBase - baseBought` and `lpQuote == shadowQuote - claimFunded + strikePaid`; `lpVsPlain` equals §6.7. With a floor, `lpVsPlain` is the estimate described in §6.7 and is not comparable with revision 2 figures. The curator record rebuilt from events (the fixture's `_tally`) equals the sums of the lens receipts, with a floor exercise after a knock-out counted once. |
| I19 | No working capital. A holder contract with zero balance of both tokens can exercise through `onExercise` whenever the base it receives can be sold inside the callback for at least `owed`. If the callback leaves the payment unpaid, the whole call reverts and the series is unchanged. |
| I20 | Push neutrality. With the series as the only liquidity in its range, a holder who first swaps to move the price inside the range and then exercises ends with the same base (within 2 wei) and with at most `2u + 4` quote wei more than a holder who exercises at once with the purchase leg. The tolerance covers the double-ceiling `strikeQuote` applied to two different splits of `base0` into `sold` and `x`; for pushes whose swap fee exceeds it the push is strictly worse. Verified only at `floorBps = 0` (`RangeCallPush.t.sol`); with a floor the full purchase is `x + escrow` at `strikeQuote(x + escrow)`. |
| I21 | The right. Supply is 1 exactly while the series is `Live`, `Lapsed`, or `KnockedOut` with the claim unpaid, and 0 otherwise; transfers follow §5.4. |
| I22 | Liveness. LPs can always leave a series that is `Open` before `auctionStart - WITHDRAW_CUTOFF`, `Void` (through `close`) or closed. A lot below `minLotQuote` is `Void` at `auctionStart`, so LPs are locked at most from the cut-off to `auctionStart` plus the auction window, and then only if their lot is for sale. With enough gas a swap that reaches a cap tick never reverts because of the hook (exact input, exact output, stopping exactly on the tick, two series in one swap, fees pending, both token orders). With too little gas for the latch the swap reverts as a whole and leaves no partial state. One exception: on a knocked-out series whose floor is pending, `redeem` reverts `FloorPending` until `expiry`, at most `MAX_TERM` after `auctionStart`, and the LP's base, quote and fees wait with it (`claimPremium` is not held back). A swap that reaches a cap tick never reverts because of the hook at any `floorBps` up to 10,000. |
| I23 | No privilege. The curator can only call `openSeries`; no function changes a limit, moves another party's funds, pauses or upgrades. |
| I24 | Per-series solvency. For every series id after every call, with a ghost ledger kept by the test handler (amounts the handler saw enter the hook for that series minus amounts it saw paid out for it): `unpaidBase(id)` and `unpaidQuote(id)` equal the ledger, and `0 <= unpaidQuote(id) - owedQuote(id) <= 2 * n` and `0 <= unpaidBase(id) - owedBase(id) <= n`, where `n` is the number of LPs the series ever had (the gap is rounding dust, less than one wei per LP per pot), `owedQuote = Σ_{LPs with shares > 0} floor(lpQuote * shares / liquidity) + Σ_{LPs with shares > 0 and premium unclaimed} floor(premium * shares / liquidity) + (KnockedOut and not claimPaid ? claimFunded : 0)` (before closure `lpQuote` is 0), and `owedBase = Σ_{LPs with shares > 0} floor(lpBase * shares / liquidity)`. Floor deposits enter the hook but are booked in `escrow`, not in `unpaidBase`; the handler keeps a separate ghost escrow (F1), and the base ghost ledger gains the floor only when it settles (`e - baseBought` at a floor exercise, `e` at a release). A step on one series never changes another series' `unpaid` fields (§3.2). |
| I25 | Write-once fields. The fields of the write-once table of §3.2 never change after they are fixed, with the one allowed change stated there: on a `KnockedOut` series the closure fields change exactly once, when `escrow` goes from pending to 0, and then `lpBase + baseBought == lpBase_latch + escrow_latch` and `lpQuote == lpQuote_latch + strikePaid`. In particular `liquidity` is unchanged by closure and by every `redeem`. |
| I26 | Push-proof exercise. While a series is `Live`, the call `exercise(id, type(uint128).max, 0, maxStrike, data)` with `maxStrike >= strikeQuote(base0 + escrow)` (`notionalQuote` when `floorBps = 0`) by its holder, with the strike available outside this pool, does not revert because of any swap made before it in the same block (`NothingToExercise` excepted when both the base on offer and the claim are zero); it buys `x + escrow` at `strikeQuote(x + escrow)` and pays the claim. With a floor, `maxStrike = notionalQuote` is not a safe bound: it reverts `StrikeAboveMax` whenever `strikeQuote(x + escrow) > notionalQuote` (no test asserts this revert). With a floor the stateful run checks only `maxStrike = type(uint256).max` (F4); the bound `strikeQuote(base0 + escrow)` follows from monotonicity and is not separately tested. |

---

## 10. Test plan

### 10.1 Fixture and defaults

`test/rangecall/RangeCallFixture.sol` extends `test/common/HookTest.sol`: `_deployCore()`, then
`_deployHook("RangeCallHookHarness.sol:RangeCallHookHarness", abi.encode(...), 0x2040, slot)` with the ten
constructor arguments, the last being `floorBps()`, a virtual fixture function that returns 0 and that
the floor suites override; then builds `key`.
An abstract `_baseIsCurrency0()` selects the order; **every suite below is instantiated twice**, once per
order, unless marked "math".

| Default | Value |
| --- | --- |
| Fee / tick spacing | 500 / 10 |
| Initial price | `SQRT_PRICE_1_1` (tick 0) |
| Series, base = `currency0` | strike tick +200 (K1 about 2.02 % above the price), cap tick +690 (K2/K1 = 1.0502) |
| Series, base = `currency1` | `tickUpper = -200` (strike), `tickLower = -690` (cap) |
| Wide series (one test and one scenario row) | width 950 ticks (K2/K1 = 1.0997) |
| Schedule | `auctionStart = now + 1 hours`, `auctionEnd = auctionStart + 1 hours`, `expiry = auctionStart + 7 days` |
| `reserveBps` | 20; the scripted bid is placed at half time, so the premium is about 0.5 % of the notional |
| Deposit | liquidity for 1,000 base tokens; `maxBase` 25,000 tokens; `minLotQuote` 1,000 tokens |
| Background liquidity | Option A: one wide position `[-6000, 6000]` with liquidity `20 x` the default series' liquidity. Option B (for I20): two positions that do not overlap the series range, `[-6000, 200]` and `[690, 6000]` for base = `currency0` (`[-6000, -690]` and `[-200, 6000]` mirrored), each with liquidity `20 x` the default series' liquidity. With option A, selling the default lot's base (about 600 tokens at tick +400) into the pool moves the price by about 0.15 %, so the sale clears the strike plus the fee. |
| Tokens | The fixture's two 18-decimal mocks; test N1 additionally deploys a 6-decimal quote token. |
| `floorBps` | 0 (fixture default). `RangeCallFloor`, `RangeCallFloorSmoke`, `RangeCallExerciseLensFloor*` and `RangeCallCapacityFloor` use 2500; the floor invariant run uses 2500 and 10,000; `test_F_maxFloor_minLot_widestRange_latchNeverRevertsTheSwap` and `test_F_constructor_invalidFloor` deploy 10,000. |

Helpers move the price to a tick with `swapRouter.swap` and `sqrtPriceLimitX96 =
TickMath.getSqrtPriceAtTick(target)` (direction by token order). A harness
`RangeCallHookHarness is RangeCallHook` (test only) can clear a watch mode, disarm the latch, and expose
`unpaidBase`, `unpaidQuote` and the write-once fields of §3.2 for I24 and I25; `harnessSeries` returns the
whole `Series`, `escrow` included. It also keeps verbatim copies of the hook's former `receipt(uint256)`
and `lpVsPlain(uint256)` views as the reference the lens is tested against.
Mocks: `RangeCallMockBuyer` (holds the right, exercises through `onExercise`, optionally swaps inside
the callback or sells to `RangeCallMockVenue` at a fixed price, optionally refuses to pay),
`RangeCallProbeRouter` (reads the hook's delta with `TransientStateLibrary.currencyDelta` right after
`PoolManager.swap` returns, inside its own unlock). Liquidity for a base amount is computed with
`LiquidityAmounts` from `v4-core/test/utils/`.

### 10.2 Rules for every test

1. Expected amounts are recomputed in the test with `FullMath`, `SqrtPriceMath` and `TickMath` from
   v4-core, not by calling `RangeCallMath`. Where §6 gives a formula the assertion is `assertEq`.
2. No vacuous pass. A test first asserts that the situation it is about really occurred (the phase, the
   tick, a non-zero fee, a non-zero amount), then asserts the result. A test that expects a revert names
   the error with its full revert data. An error raised inside `beforeInitialize` or `afterSwap` and
   reached through the PoolManager is expected as the `WrappedError` of F18 (§5.3 gives the encoding),
   nested inside whatever the router does with it; errors of §5.2 functions and of `unlockCallback` are
   expected bare.
3. Invariant handlers do not rely on `fail_on_revert`. A call that must succeed is wrapped in `try` and a
   failure sets a ghost flag that an invariant asserts to be false. Each handler action counts its
   successes, and a deterministic test drives the handler through a full life cycle and asserts every
   counter is non-zero.
4. Nothing depends on `foundry.toml` beyond the `rangecall` profile.

### 10.3 Tests

| Id | File | Test | Invariants |
| --- | --- | --- | --- |
| M1 | `RangeCallMath.t.sol` (math) | The test vector of §6.10, both orders, `assertEq` on every row | I8, I15 |
| M2 | (math) | Fuzz: `strikeQuote` is monotone, `strikeQuote(a) + strikeQuote(b) >= strikeQuote(a + b)`, and is never below the same product rounded down twice | I8, I10 |
| M3 | (math) | Fuzz over `L` and two prices `p1 < p2` (in the document's price) in the range: `claim(p2) + u + 2 >= claim(p1)` (monotone up to the rounding of §6.4), `claim == 0` at the strike, `claim <= capQuote(base0)`; the identities of §6.9 hold | I8, I9 |
| M4 | (math) | Fuzz: auction price bounds and monotonicity; start price formula | I15 |
| M5 | (math) | Fuzz inside the range, in `int256`: `lhs = int(claim) + int(valueQuote(sP, x)) - int(strikeQuote(x))`, `D = int(valueQuote(sP, base0)) - int(strikeQuote(base0))`, `rhs = D > 0 ? int(mulDiv(uint(D), sL, sL + sU)) : 0`; assert `lhs + int(2u + 4) >= rhs` (in both orders `1 / (sqrt(K2/K1) + 1) = sL / (sL + sU)`). The fuzz must include `sP = sL` and `sP = sU - 1`. An exact-integer search found the bound tight to within about 1.1 `u` for dust lots, so `u + 2` is not enough | §6.11 |
| M6 | (math) | Fuzz over both orders, tick ranges across the whole usable tick range with widths in `[MIN_WIDTH_TICKS, MAX_WIDTH_TICKS]`, and `L` with `strikeQuote(baseOf(L)) >= MIN_LOT_QUOTE_FLOOR`: the latch arithmetic of §5.3 step 3 does not revert, `y_full >= notionalQuote` and `capQuote(base0) > 0`. Also the dust case of §6.5 (`L = 42`, default range): the saturating form returns 0 | I7 |
| A1 | `RangeCallSeries.t.sol` (there is no `RangeCallAccess.t.sol`) | Flags, permissions, pool created by the constructor at the given price (`test_I1_permissions_andPoolCreatedByConstructor`) | I1 |
| A2 | | `initialize` of another key with this hook reverts with exactly the wrapped revert data of the table in §5.3; direct calls to `beforeInitialize`, `afterSwap`, `unlockCallback` revert as that table says; every unimplemented callback reverts with `HookNotImplemented` (`test_I2_otherPools_cannotUseTheHook`, `test_unimplementedCallbacks_revert`) | I2 |
| A3 | | Constructor rejects a native currency, a dynamic, zero or `1,000,000` fee, a zero curator, `minLotQuote = MIN_LOT_QUOTE_FLOOR - 1` (`InvalidMinLot`) and `floorBps = 10,001` (`InvalidFloor`), and accepts `MIN_LOT_QUOTE_FLOOR` and `floorBps = 10,000` (`test_constructor_checks`; also `RangeCallFloor.test_F_constructor_invalidFloor`). The test etches the creation code at a flag-matching address and calls it, so the error selector is visible | I16 |
| A4 | | Only the curator can open; the curator cannot deposit for, withdraw for, close early or redirect anything; the ABI has no setter (`test_openSeries_onlyCurator`, `test_I23_curator_hasNoOtherPower`; also `RangeCallInvariants.test_I23_noPrivilege`) | I23 |
| S1 | | `openSeries` succeeds at each limit and reverts one step outside each limit, with the named error | I16 |
| S2 | | Third `openSeries` reverts with `TooManySeries`; succeeds again after one series closes | I16 |
| S3 | `RangeCallDeposit.t.sol` | `deposit` pays exactly the pool's rounded-up base (at any `floorBps`: a hook with a floor asks for nothing on top, FL1); shares; `maxBaseIn`; `LotTooLarge` (a deposit one liquidity unit over the room reverts, one exactly at it succeeds); `UnexpectedDelta` through the harness: a series with zero liquidity, a swap into the middle of the range, the harness clears `Entered`, `deposit` reverts | I3, I16 |
| S4 | | `withdraw` in `Open` returns exactly the pool's rounded-down base (at any `floorBps`: there is no escrow to share before the sale, FL1); works at `auctionStart - WITHDRAW_CUTOFF - 1`, reverts with `WithdrawClosed` at `auctionStart - WITHDRAW_CUTOFF`, while `deposit` still works then; reverts in `Auction`; `InsufficientShares` | I3, I22 |
| S5 | | Squatting: LP A deposits up to `maxBase`; LP B's deposit reverts with `LotTooLarge`; A withdraws all one second before the cut-off; B deposits during the cut-off window and its deposit is sold in the auction; A cannot withdraw after the cut-off | I16, I22, §1.4 item 8 |
| U1 | `RangeCallAuction.t.sol` | Price at start, at three interior times and one second before the end equals §6.6; bid pays exactly that; premium is held as claims | I15, I3 |
| U2 | | `PriceAboveMax`, `LotTooSmall`, bids before `auctionStart` and at `auctionEnd` revert. A lot with `strikeQuote(baseOf(liquidity)) == minLotQuote - 1` (and an empty lot) is `Void` at `auctionStart`: `bid` reverts with `LotTooSmall`, `close` succeeds in the same block and LPs redeem their base; a lot exactly at `minLotQuote` is `Auction` | I15, I22 |
| U3 | | `TooCloseToStrike` at distance 49, success at distance 50 (mirrored order uses the mirrored rule) | I14 |
| U4 | | Stale auction: swap into the range during the auction, push back out beyond 50 ticks; `bid` reverts with `AuctionVoid`; `close` succeeds before `auctionEnd`; LPs redeem their base plus fees | I14, I22 |
| U5 | | Same with the range entered during `Open`: `deposit` and `withdraw` revert, `close` and `redeem` work | I14, I22 |
| U6 | | White box: after U4's swaps the harness resets the mode to `PreSale`; `bid` still reverts, with `RangeTraded` | I14 |
| U7 | | Every successful bid: `quote()` reports `claimNow == 0`, `baseNow == base0`, `untouched`. Runs at `floorBps = 0` only; with a floor `baseNow == base0 + escrow` | I14 |
| U8 | | Unsold: no bid; `close` reverts before `auctionEnd` and works at it; a swap far above the cap never latches an unsold series | I14, I6 |
| U9 | | Known limit 3, measured: the price sits 30 ticks short of the strike, a bid reverts with `TooCloseToStrike`; at the reserve time one contract, in one transaction, sells base to move the tick to 50 ticks outside, bids, and buys the base back. The test asserts the bid succeeded and the tick ends within 50 ticks of the strike, and prints the round-trip cost of the two swaps, the premium, and `notionalQuote` | I14, §1.4 item 3 |
| U10 | `RangeCallLifecycle.t.sol` | Known limit 7, measured: the tick is 60 ticks outside at the reserve time; one contract bids, swaps the pool to tick +400 (mirrored: −400) and exercises with the push-proof call in the same transaction. The test asserts all three succeed and prints the holder's net result and `lpVsPlain` (negative) | I14, §1.4 item 7 |
| P1 | `RangeCallPremium.t.sol` | Three LPs with unequal shares, every order of `claimPremium` and `redeem` (all permutations): identical payouts, each paid once, dust under 3 wei per pot; `liquidity` unchanged after every `redeem` | I17, I3, I24, I25 |
| P2 | `RangeCallReceipt.t.sol` | Donations (`test_I3_donationsChangeNoPayout`, `test_I3_donationsChangeNoKnockOutPayout`): before the closure and again before the payouts, a stranger sends quote and base claims to the hook with `ERC6909.transfer`, mints claims to it inside its own unlock, and sends ERC-20 to it. Every payout (premium, exercise, claim, redeem) equals the payout of the same run without donations (snapshot and replay) and none reverts; afterwards `balanceOf(hook)` exceeds the sum of `unpaid` by exactly the donated amounts | I3 |
| P3 | | Knock-out with no base fees and no floor (`lpBase == 0`; `test_I17_knockOutWithoutBaseFees_redeemMakesNoBaseTransfer`): `redeem` makes no base transfer (no base `Transfer` event in the recorded logs) and pays the quote share | I17 |
| E1 | `RangeCallExercise.t.sol` | Cash-only in the range: holder receives exactly `claim`; LPs get the rest; conservation | I8, I9, I10 |
| E2 | | Partial purchase (a third of `x`) and full purchase (`type(uint128).max`): exact strike, exact balances | I9, I10 |
| E3 | | Purchase below K1 (pool under the strike): delivers the base for `strikeQuote(n)`, claim zero | I10 |
| E4 | | Guards: `ClaimBelowMin`, `StrikeAboveMax`, `NothingToExercise`, `NotHolder`; `baseToBuy = x + 1` buys exactly `x`. The guard order is `ClaimBelowMin`, `StrikeAboveMax`, `BaseBelowMin`, `NothingToExercise` on the live and the floor path; `BaseBelowMin` (from `exerciseWithMinBase`) is tested in the floor, lens and capacity suites (for example `test_F_latchedGuards_offByOne`), not in this file | I10, I11 |
| E5 | | `quote()` immediately before equals the amounts of the exercise | I10 |
| E6 | | Zero-capital exercise: the mock buyer starts with no tokens, receives the base, sells it to the mock venue inside `onExercise`, pays the strike, ends with a profit; the hook holds no ERC-20 | I19, I3 |
| E7 | | Same, selling into the pool itself inside the callback (the callback's swap reaches `afterSwap`), background option A. The test first asserts `owed > 0` and that the callback's sale proceeds exceed `owed`. Inside the callback the buyer reads `currencyDelta(hook, quote)` before and after its swap: both equal `-owed` (unchanged, not zero); after `exercise` returns it is zero | I19, I4 |
| E8 | | The callback's swap crosses the cap tick of a second live series: that series is latched inside the exercise; the hook's quote delta is `-owed` before and after the nested swap | I6, I4 |
| E9 | | A callback that does not pay: the call reverts, the right, the position and all balances are unchanged | I19 |
| E10 | `RangeCallPush.t.sol` (`testFuzz_I20_*`, `test_I20_*`; `floorBps = 0` only) | Push neutrality (fuzz on the size of the push, any size from 1 wei, background option B): exercise now against push-then-exercise, for the full purchase and for cash-only against buying the same amount at K1; base within 2 wei, quote within `2u + 4` as I20 states | I20 |
| E11 | `RangeCallExercise.t.sol` | Pushing the pool under the strike before a cash-only exercise with `minClaim` makes it revert and leaves the right live; the same holder then exercises with the push-proof call `exercise(id, type(uint128).max, 0, notionalQuote, "")` paid from its own balance, buying all `base0`. Runs at `floorBps = 0`; with a floor the call needs `maxStrike >= strikeQuote(base0 + escrow)` | I26, §1.4 item 1 |
| E12 | | With the price at tick +400 the holder reads `quote()`. Then a stranger swaps a small amount (two runs: base sold into the pool, base bought from it; size: the swap to tick 399 or 401 with a price limit, and separately the smallest amount the test shows changes `baseNow`). In the one-tick run, after the base sale, the call with `maxStrike = strikeForAll` reverts with `StrikeAboveMax` and the call with `minClaim = claimNow` reverts with `ClaimBelowMin` (asserted, so the test is not vacuous); in every run the push-proof call succeeds and buys exactly the new `x` | I26, §1.4 item 1 |
| L1 | `RangeCallLatch.t.sol` | A stranger's exact-input swap past the cap tick: status `KnockedOut`, amounts of I7, position liquidity zero, claims equal `callerDelta` | I6, I7, I3 |
| L2 | | The swap stops exactly on the cap tick price: latched. One unit short of it: not latched, phase still `Live` | I6 |
| L3 | | Exact-output swap crossing the cap | I6, I22 |
| L4 | | Fees pending in both currencies at the knock-out (swaps in both directions inside the range first): fees go to the LP pots, the holder gets the claim only | I7, I9 |
| L5 | | Two live series, one swap crosses both cap ticks: both latched; gas printed | I6, I22 |
| L6 | `RangeCallExpiry.t.sol` (`test_I13_crossingAndReversal_claimUnchanged`) | Crossing and reversal: the price returns below the strike after the knock-out; `claimFunded` is unchanged and `claim` pays it | I13, I7 |
| L7 | `RangeCallInvariants.t.sol` (`test_I4_probeRouter_hookDeltaZeroRightAfterALatchingSwap`) and `RangeCallLatch.t.sol` (`test_I5_crossingSwap_sameDeltaAsWithLatchDisarmed`) | The probe router reads a zero hook delta after the crossing swap; the swap's `BalanceDelta` equals the same swap with the latch disarmed (snapshot and replay) | I4, I5 |
| L8 | `RangeCallLatch.t.sol` (`test_gas_crossingSwap_withLatch_vsNoHook`) and `RangeCallInvariants.t.sol` (`test_I22_tooLittleGasForTheLatch_revertsAsAWhole`) | Gas: the cost of a crossing swap with and without the latch is printed; the same swap given gas between the two reverts as a whole, and the series is still `Live` at the old tick | I22 |
| L9 | `RangeCallLatch.t.sol` | A lapsed series is not latched; a later `close` returns the position to the LPs | I12 |
| L10 | `RangeCallExpiry.t.sol` (`test_I11_exerciseAfterKnockOut_revertsAndTheClaimPaysOnce`) and `RangeCallRight.t.sol` (`test_knockedOutRight_transferBeforeClaim_notAfter`) | At `floorBps = 0` a knocked-out right cannot be exercised; `claim` twice reverts; the right can be transferred before the claim and not after. With a pending floor the right can be exercised for the floor before `expiry` (FL1, including `test_F_latchedExercise_floorZero_wrongPhase`) | I11, I21 |
| X1 | `RangeCallExpiry.t.sol` | Boundary: exercise at `expiry - 1` works; at `expiry` and `expiry + 1` it reverts; `close` reverts at `expiry - 1` and works at `expiry` | I12 |
| X2 | | In the money at expiry and not exercised: the holder gets nothing, the LPs get the whole position; `lpVsPlain == premium` | I12, I18 |
| X3 | | `claim` works long after expiry and after every LP has redeemed | I13 |
| R1 | `RangeCallReceipt.t.sol` | Shadow position with the same ticks and liquidity, for exercise (cash-only, partial, full), knock-out, lapse, unsold: the two amount identities of I18 and `lpVsPlain`, read from the harness's copy of the former hook view; the lens receipt (through `seriesSlots`) is checked against that copy (`test_lensReceipt_equalsHarnessReceipt_beforeAndAfterExercise`) | I18 |
| R2 | | The curator record, rebuilt from the logs by the fixture's `_tally` after one series of each outcome, equals the sums of the receipts, including a negative `cumVsPlain` (`test_I24_I25_I18_recordAndLedgers_overEveryOutcome`); the single count of a floor exercise after a knock-out is `RangeCallFloor.test_F_record_latchedFloorExercise_countsTheSeriesOnce` | I18 |
| G1 | `RangeCallRight.t.sol` | Supply, transfer, operator and allowance rules; dead-right transfers revert; only the owner exercises | I21, I11 |
| N1 | `RangeCallDecimals.t.sol` | Full life cycle (sale, full purchase, redemption) with a 6-decimal quote token; all formulas `assertEq` | I8–I10 |
| W1 | `RangeCallWide.t.sol` | The wide series (K2/K1 = 1.0997): sale, knock-out, cap formula | I7, I16 |
| C1 | `RangeCallLifecycle.t.sol` | One test through `IRangeCall` only: open, two deposits, bid, premium claim, swaps, exercise through the callback, redeem; a second series knocked out and claimed; a third lapsed | all |
| V1 | `RangeCallInvariants.t.sol` | Stateful run with a handler (two LPs, a bidder, a holder, a swapper, a donor, the curator; actions: open, deposit, withdraw, warp, bid, warpAndBid, swap up and down, exercise in the three modes, exerciseAfterKnockOut (the floor exercise), claim, close, redeem, redeemAfterExpiry (the floor release), claimPremium, donate claims or ERC-20 to the hook). It is instantiated as `RangeCallStatefulBase{0,1}Test` and, with a floor, as `RangeCallInvariantsFloor{2500,10000}Base{0,1}Test`. The handler checks that deposits and withdrawals move the range amount only and that the winning bid moves exactly the floor out of the position (F6), and after every call V1 also checks F1–F5, F7 and F8. The handler keeps a per-series ghost ledger of what enters and leaves the hook for each id (bid premium from the bidder's balance change; closure amounts from the `Exercised`, `KnockedOut` and `Closed` events and the series fields; payouts from the recipients' balance changes) and a ghost sum of donations. After every call: I3 (with the donations as the slack), I6, I16, I24 for every id, I25 for every id, and the ghost flag of rule 3 | I3, I4, I6, I16, I22, I24, I25, F1–F8 |
| V2 | | The deterministic handler walk of rule 3 | non-vacuity of V1 |
| V3 | `RangeCallInvariantsFloor.t.sol` | `test_V3_floorWalk_everySettlementPath`: a deterministic walk through every floor settlement path | F1–F8 |
| FL1 | `RangeCallFloor.t.sol` (`floorBps = 2500`) | Rule-by-rule floor tests: deposit and withdraw move the range amount only and escrow nothing (every order of three LPs, `maxBaseIn` and the allowance one wei short); the sale moves the floor out of the range (exact liquidity and base, shares unchanged, the base never leaves the PoolManager), an unpaid premium or an entered range leaves the position whole, a removal that is not all base reverts the sale; floor-inclusive auction price and cap, minimum lot on the range the sale leaves, unsold and void series return the whole deposit, live exercise of range plus floor, floor exercise after a latch inside a third party's swap (F4), partial floor exercise, `claim` forfeiting the floor, `FloorPending` then release at expiry with the claim still paid (F5), lapse, unsold and void returning the floor, a knock-out swap delta equal to a `floorBps = 0` twin, floor exercise at and after expiry and at `floorBps = 0` reverting `WrongPhase`, `NotHolder` after the floor exercise, guards off by one, reentrancy on the floor path, `InvalidFloor`, and the largest floor with a minimum lot and the widest range | F1–F7, I11, I12, I13, I19, I21, I22 |
| FL2 | `RangeCallFloorSmoke.t.sol` | Smoke tests: the sale moved the floor out of the range and holds it as claims, live exercise of range plus floor, floor exercise (full and partial) after a latch, `claim` forfeiting the floor, `redeem` pending then released, lapse returning the floor | §0.2 rules 1, 5–9 |
| FL3 | `RangeCallExerciseLens.t.sol` (`RangeCallExerciseLensFloor*`) | The lens on a hook with a floor: the receipt reports the escrow, the live quote covers range and floor, the quote of a floor exercise after a knock-out matches settlement, `BaseBelowMin` at the exact floor, the five-argument ABI on the floor path, stale protections, and rejection at expiry and after the claim | I18; §0.2 rules 4, 6 |
| FL4 | `RangeCallCapacityFloor.t.sol` | The capacity planner script (`script/RangeCallCapacity.s.sol`) on a hook with a floor: every base figure counts the floor, before the sale as the split it would make and after it as the escrow, with the same figures either side of the sale; checked against real exercises | — |
| Z1 | `RangeCallScenario.t.sol` (`floorBps = 0`) | The comparison table of §10.4 | I9, I18 |

### 10.4 The scenario test

`RangeCallScenario.t.sol` runs each path below on a fresh fixture with `floorBps = 0` (background option
A, a single LP),
with a **shadow position** of the same ticks and liquidity owned by a separate address, and prints one table
row per path with `console2.log`. Amounts are printed in quote units with six decimals; base amounts are
valued with `valueQuote` at the final pool price of the path.

Ticks are given for base = `currency0` (strike +200, cap +690); the mirrored order uses the negated
ticks.

| Row | Path | Holder's action |
| --- | --- | --- |
| 1 | Never reaches K1: up to tick +150, down to −500, expiry | none; the right lapses |
| 2 | Ends inside the range: up to +400 and stays | exercises with a full purchase 30 minutes before expiry, paying from its own balance |
| 3 | Ends inside the range: up to +400 and stays | none; the right lapses in the money |
| 4 | Reaches K2: up to +700 | none needed; knocked out; claims |
| 5 | Enters the range and falls back: up to +550, down to −100, expiry | none; the right lapses |
| 6 | Enters the range and falls back, as row 5 | cash-only exercise at +550 with `minClaim = claimNow`, before the fall |
| 7 | Reaches K2 then crashes: up to +700, down to −2000, expiry | claims after expiry |
| 8 | Wide series (cap +1150): up to +1160 | knocked out; claims |

Columns printed for every row:

| Column | Definition |
| --- | --- |
| `premium` | What the bidder paid. |
| `LP with right` | Everything the LPs redeem (both pots and the premium), base valued at the final price. |
| `plain, same close` | What the shadow position returns when removed at the same pool state as the series' closure, base valued at the final price. |
| `plain, to expiry` | What the shadow position returns if it is left in the pool until expiry. |
| `LP minus plain` | `LP with right` − `plain, same close`. |
| `receipt` | `lpVsPlain(id)` from the test harness's copy of the former hook view; the deployable source is the lens, `receipt(hook, id).lpVsPlain`, which uses the same formula (§6.7). |
| `holder net` | Quote received + bought base valued at the closing price − strike paid − premium. |
| `fees` | Swap fees inside the LP pots, base valued at the final price. |

The test asserts, for every row: the expected final status; `premium` equals §6.6 at the bid time; the
two amount identities of I18 against the shadow position; `holder net == -lpVsPlain` computed from the
holder's actual balance changes; and that `LP minus plain` equals `receipt` (exactly for rows without a
purchase, within 2 wei of valuation rounding for row 2). Rows 2, 4, 6, 7 and 8 must show a negative
`LP minus plain`; rows 1, 3 and 5 must show `+premium`. The printed table is copied into `RESULT.md`
when the build is done.

---

## 11. Open questions for a human decision

Each has the default the prototype uses.

| # | Question | Default in the prototype |
| --- | --- | --- |
| Q1 | Auction start multiple. The vote passed `min(cap, 4 x reserve)` two to one; the dissent holds that a start tied to a 10 bp reserve can open below value and prefers 8x or a 25 bp minimum reserve. | 4x and 10 bp, as voted. |
| Q2 | Does a series that is open or in auction count against the limit of two? The vote bounded live series only. | Yes. One limit of two covers open, auction and live series, so the swap path reads one slot. A third series must wait for a slot. |
| Q3 | Curator model. One curator fixed at deployment, or anyone with a bond or allow-list? | One immutable curator per hook. The record mapping is keyed by curator so a later change does not alter the data shape. |
| Q4 | Should an ERC-6909 operator of the holder be allowed to exercise for it (a keeper)? | No. Only the owner of the right can exercise or claim; an operator can move the right to itself first. |
| Q5 | Should entry into the range while deposits are still open void the series, or only entry after deposits stop? | Any entry before the sale voids the series for good. Simpler and never unsafe for LPs, at the cost of reopening a series after an early touch. |
| Q6 | Should `afterSwap` also close a lapsed series when the price is beyond its cap? | No. A lapsed series stays in the pool as an ordinary position until someone calls `close`; the swap path stays minimal. |
| Q7 | Knock-out in the block of expiry and the exact boundary. | Latch and exercise need `block.timestamp < expiry`; `close` needs `>= expiry`. |
| Q8 | Values of `minLotQuote`, the per-series cap and the default reserve for a real pair. | Tests use 1,000 quote tokens, 25,000 base tokens and 20 bp; nothing is claimed about these numbers. |
| Q9 | Should exercise proceeds be payable to an address other than the caller? | No. Everything goes to the caller. |
| Q10 | Should the receipt carry a second, harder-to-move mark (for example a time-weighted pool price)? | No. The pool price at closure only; no oracle is allowed in this prototype. |
| Q11 | `MAX_TERM` is measured from `auctionStart`; `MAX_LEAD` and `MAX_RESERVE_BPS` are additions of this specification, not voted. | 7 days from `auctionStart`; 1 day; 200 bp. |
| Q12 | Which width should the documentation recommend to curators? The demonstration uses 1.05; a dissent recommends 1.10 because it knocks out far less often. | Tests default to 1.05 with one test and one scenario row at 1.10; no recommendation is made. |
| Q13 | Is a reference buyer contract (zero-capital exercise that sells elsewhere, with its own exercise policy) part of the deliverable? | No. A test mock only. |
| Q14 | Should the 50-tick bid distance be sticky? The watch entry could hold the strike tick minus 49 (base `currency0`) or plus 50 (base `currency1`) during `PreSale`, so any swap ending closer than 50 ticks sets `Entered` for good and the dip-bid-restore sequence of known limit 3 stops working. The cost: voiding an auction then needs a 50-tick move instead of a 100-tick one (known limit 4). This changes decision D7. | No, D7 as voted: the distance is checked at the bid only. Test U9 measures the cost of the dip so the owner can decide with a number. |
| Q15 | Should a sale become final only if the range is not entered for a short window after the bid (a pending watch mode with the strike tick and a final time; entry in the window voids the sale and refunds the premium)? It would answer known limit 7 within the window; a same-block rule would not, because the second step can come one block later. | No. Not built; known limit 7 and test U10 state and measure the gap. |
| Q16 | Should `redeem` pay each currency separately or to another address, so a token that refuses one transfer does not lock the LP's other token? | No. Such tokens are out of scope (§1.3); zero amounts are skipped; known limit 9. |
| Q17 | Withdrawal cut-off and deposit fill. Is 30 minutes the right `WITHDRAW_CUTOFF`, and should `deposit` fill up to the remaining room (with a minimum) instead of reverting with `LotTooLarge`? | 30 minutes; all-or-nothing deposits; known limit 8. |

---

## 12. Review dispositions

Three reviews of revision 1 (solvency and accounting; v4 mechanics; abuse and griefing) reported 18
findings. Each was checked against the pinned v4-core source before it was decided. "Accepted" changes
the specification as the finding asks; "partly accepted" takes part of the fix and narrows the scope or
records a known limit for the rest; nothing was rejected outright.

| Id | Decision | Reason and change |
| --- | --- | --- |
| abuse-1 | Partly accepted | Correct: free withdrawal until the last block and an all-or-nothing deposit let a depositor hold the room and empty the lot. Taken: (a) `WITHDRAW_CUTOFF` = 30 minutes, deposits stay open until `auctionStart` (§5.2, §8); (c) a lot below `minLotQuote`, an empty one included, is `Void` from `auctionStart`, so `close` works at once (§4.1, §5.2 `bid`). Not taken: (b) filling a deposit up to the remaining room; scope narrowed instead, the residual squat is known limit 8 and Q17. Tests S4, S5, U2. |
| abuse-2 | Partly accepted | Correct that the distance check is reversible inside one transaction. Making it sticky changes the voted decision D7, which only the owner can do, so it is Q14 with the trade-off stated. Taken: known limit 3 describes the dip-bid-restore sequence, and test U9 performs it and prints its cost next to the premium. |
| abuse-3 | Accepted (limit, not mechanism) | Correct: the stale check only sees trading in this pool (§4.1, F8). §2 now says "a price that became stale through trading in this pool"; known limit 7 and §1.3 state that a pool lagging other markets is not detected; test U10 scripts bid, swap and exercise in one transaction and prints the LP shortfall. The pending-finality mitigation is not built (Q15). |
| abuse-4 | Accepted | Correct: exact `baseToBuy` and quote-copied guards revert after a tiny trade. `baseToBuy` is now a maximum (`min(baseToBuy, x)`), `BaseExceedsRemaining` is removed, the push-proof call `exercise(id, max, 0, notionalQuote, data)` is specified in §5.2 with the reason it cannot fail (`strikeQuote(x) <= notionalQuote`), known limit 1 and §5.5 say which calls are not push-proof, invariant I26, tests E11 (uses that call) and E12 (small swaps both ways). |
| abuse-5 | Accepted | Correct: claims can be donated with `ERC6909.transfer` (`ERC6909.sol` L25) or `mint` (`PoolManager.sol` L322–329), and ERC-20 can be sent. I3 is now an inequality with equality only without donations; I4 is restated (see v4-1); §3.5 forbids reading any own balance or delta; V1 gains a donation action; test P2. |
| abuse-6 | Partly accepted | Correct that one refused transfer blocks the whole `redeem`. Taken: zero amounts are skipped (§5.2, §7.5; test P3), so a knock-out with no base fees needs no base transfer. Not taken: per-currency redemption or a recipient argument; tokens that can refuse a transfer are out of scope (§1.3), known limit 9, Q16. |
| v4-1 | Accepted | Correct: inside `onExercise` the hook carries `-owed` in quote when `afterSwap` runs (`PoolManager.sol` L110–112, L221; `libraries/Hooks.sol` L293 skips only the hook's own swaps). I4 now says `afterSwap` leaves the delta unchanged and the delta is zero when each entry point returns (fact F20); §5.3 forbids a delta check in `afterSwap`; E7 and E8 assert "unchanged, equal to `-owed`"; L7 keeps the zero check for a stranger's swap. |
| v4-2 | Accepted | Correct: `Hooks.callHook` wraps a hook revert into `CustomRevert.WrappedError(hook, selector, reason, HookCallFailed)` (`libraries/Hooks.sol` L137, `libraries/CustomRevert.sol` L83–118), while `unlockCallback` reverts bubble up bare (`PoolManager.sol` L110). Fact F18, the exact revert data for A2 in §5.3, `beforeInitialize` made `onlyPoolManager`, and rule 2 of §10.2. |
| v4-3 | Accepted | Correct: for a dust lot `y - strikeQuote(base0)` is negative (reproduced: `L = 42` gives `base0 = 1`, `y = 1`, `strikeQuote(1) = 3`), and a checked subtraction in the latch would revert every swap at the cap. §5.3, §6.5 and I7 now use `max(0, y - notionalQuote)` with the stored `notionalQuote`; the constructor requires `minLotQuote >= MIN_LOT_QUOTE_FLOOR = 1e6` (`InvalidMinLot`); an exact-integer search over the usable tick range, both orders and both width limits, found `y_full >= notionalQuote` and a non-zero cap for every lot at the floor; test M6 fuzzes it. |
| v4-4 | Accepted | Same defect as abuse-5 and solvency-5, same change. |
| v4-5 | Accepted | Correct: `Entered` is set from the same `slot0` tick that `Pool.modifyLiquidity` branches on (`libraries/Pool.sol` L209–236), so `deposit` returns `WrongPhase(Void)` before any tick check. `PriceInsideRange` is removed; the remaining `UnexpectedDelta` check of `deposit` is declared defensive and tested through the harness (S3); the same check in `withdraw` and the latch's sign check are declared defensive and untested, to be listed in `PROGRESS.md`. |
| solvency-1 | Accepted | Correct: I3 was global only. Invariant I24 checks each series against a handler ghost ledger and against the outstanding entitlements with a dust bound; invariant I25 and the write-once table of §3.2 state that `liquidity`, `lpBase`, `lpQuote` and `premium` never change once fixed. V1 and P1 check both. |
| solvency-2 | Accepted | Correct: `sold = base0 - x` is exact only to one base wei, so the integer claim can drop by up to about `u` as the price rises (the reviewer's 111-wei drop at `u = 112` is consistent). §6.4 and §6.8 now say so and name I8 as the exact LP bound; M3 asserts monotonicity up to `u + 2`; M5 is written in `int256` with tolerance `2u + 4` (an exact-integer search found dust lots that need more than `u + 2`, so the reviewer's `u + 2` was raised). |
| solvency-3 | Accepted | Correct: two different splits of `base0`, each through the double-ceiling `strikeQuote`, differ by a few wei either way. I20 now carries a quote tolerance of `2u + 4` (two ceilings plus the pool's floors) and E10 fuzzes pushes from 1 wei with that tolerance. |
| solvency-4 | Accepted | Same defect as v4-1, same change. |
| solvency-5 | Accepted | Same defect as abuse-5 and v4-4, same change. |
| solvency-6 | Accepted | Correct that I19 depends on the sale clearing `owed`. I19 is qualified; §10.1 fixes the background liquidity at 20 times the series' liquidity (options A and B with exact ticks); E7 first asserts the callback's sale proceeds exceed `owed`. |
| solvency-7 | Partly accepted | Same issue as abuse-1 (a). The withdrawal cut-off is added; the remaining squat on the room under `maxBase` is known limit 8 and Q17. |
