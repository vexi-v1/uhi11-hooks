# FloorRange Hook: build specification

Status: implemented. The hook is in `src/floorrange/` and its tests are in `test/floorrange/`.
`PROGRESS.md` in this folder tracks what exists and every deviation from this document; `RESULT.md`
reports the test and scenario results.

FloorRange lets liquidity providers (LPs) pay for a price floor under a Uniswap v4 position out of the
swap fees that position earns. For each term one underwriter escrows the quote token (a stablecoin) and
is paid a share of those fees. Before expiry an LP may hand over the base tokens its share of the
position holds and receive the floor price for each one from the escrow, in one transaction.

How to read this document:

- Sections 1 to 11 are the specification, in the order the build needs them.
- Appendix A is the decision log: every design decision, the alternatives that were rejected and why.
  Sections refer to it as D1, D2, ...
- Appendix B maps every sentence of the public project description to the mechanism and the tests.
- "Review dispositions", at the end, lists every finding of the specification review, the decision and
  the reason. The sections above already include the accepted changes.
- Source references that carry line numbers (for example `src/PoolManager.sol` L104) are relative to
  `lib/v4-periphery/lib/v4-core/` (v4-core at commit `59d3ecf5`). Paths without line numbers
  (`src/floorrange/...`, `src/common/...`, `test/common/...`) are in this repository. Every statement
  about PoolManager behaviour in this document was checked in that source; section 7.4 lists them.

Words used throughout:

| Word | Meaning |
| --- | --- |
| base | The risky token of the pool. The floor is a price for base tokens. |
| quote | The stablecoin of the pool. The escrow and the floor payments are in quote tokens. |
| range | The single tick range `[tickLower, tickUpper]` of a term. |
| floor boundary | The end of the range where the position holds only base: `tickLower` if base is `currency0`, `tickUpper` if base is `currency1`. |
| floor price `K` | The base price, in quote tokens, at the floor boundary. |
| term | One period of cover: a deposit window, an auction window, a live window and a settlement. |
| share | One unit of Uniswap liquidity in the term's position. LP shares are liquidity units, one for one. |
| underwriter | The one address whose `underwrite` call escrowed the whole target of a term and activated it. |
| fee share | The fraction of the range's swap fees paid to the underwriter, in pips (1,000,000 = 100%). |

---

## 1. Scope of the proof of concept and explicit non-goals

### 1.1 In scope

1. One hook deployment serves exactly one pool: two ERC-20 currencies, named base and quote at
   construction, one static fee and one tick spacing (D1). A second pool cannot be initialised with the hook.
2. Terms run one after another. At most one term is in progress at any time. Each term has its own
   hook-owned position (same owner, salt = term id).
3. For each term: LP deposits into one range around the current price, up to a liquidity cap set by the
   curator; a falling-price (rising fee share) auction in which one `underwrite` call escrows the whole
   quote target, equal to the floor price times the most base tokens the range can hold, and activates
   the term at once; per-LP partial exercise against that escrow; release to the underwriter of escrow
   that no remaining share can use; a fee split in both currencies; one permissionless settlement;
   pull-based claims; and an on-chain record of the term.
4. Both token orders: the base token may be `currency0` or `currency1`.
5. A curator address that can open terms inside hard limits and can do nothing else.
6. Tests against the real PoolManager through `test/common/HookTest.sol`, including a scenario test that
   prints a comparison table (section 10.4).

### 1.2 Non-goals

1. More than one pool per deployment, more than one term in progress, overlapping terms, automatic renewal.
2. Native currency, fee-on-transfer tokens, rebasing tokens, tokens with transfer callbacks. Plain ERC-20 only.
3. Dynamic fees, custom swap accounting, any return-delta permission.
4. A price oracle or time-weighted price, margin, liquidation, keepers, automatic exercise.
5. Transferable or tokenised LP shares or underwriting stakes, and any secondary market for them.
6. Partial cover. A term is escrowed in full or it is void.
7. Converting fees, or the base tokens underwriters bought, into the quote token.
8. Protection after expiry, and protection of anything other than the base tokens the range can hold.
9. Capital efficiency. The escrow is idle and about as large as the position: for a range of 840 ticks on
   each side it is about 94% of the value the LPs deposit (section 6.7).
10. An upfront premium or a minimum income for underwriters. Their only income is the fee share.
11. A curator fee, governance, pausing, upgradeability.
12. Gas optimisation, CREATE2 salt mining for a real deployment, a front end, an audit.
13. Whether underwriters would accept this income, and whether LPs would deposit. The prototype shows
    the mechanism and what each side ends with in three price paths. It measures no demand.
14. Several underwriters in one term (narrowed after review, finding abuse-1). One call escrows the whole
    target. Partial fills that wait for someone else to complete the escrow are a put written for free
    from the moment of the fill, which the completing party can activate after the market has fallen.
    Pooling capital from several underwriters is left to a contract outside the hook, which then is the
    one underwriter.
15. Protection of `openTerm` and `deposit` against someone moving the price of a pool that has no
    liquidity in range (narrowed after review, findings abuse-3 and v4-3). Such a move costs only gas
    (F19) and can make either call revert. A curator or LP that needs the two steps to be atomic uses a
    contract account that sets the price and calls the hook in one transaction; the contract is then the
    curator or the LP. Section 4.3 records the limit, and a test shows the grief and the recovery.
16. Protection of the underwriter's fee income against liquidity that is added to the pool outside the
    hook (D14, Q6). The prototype shows the dilution in a test and does not prevent it.

### 1.3 What the prototype must demonstrate

A reader who runs the tests must be able to see, with exact numbers:

- that a term cannot become live unless the whole floor is held as quote tokens by the hook;
- that an LP's exercise is delivery against payment in one call and can never pay less than the floor;
- what the floor costs the LP in fees, and what underwriters end with, when the price ends inside the
  range, ends 25% lower, and falls 25% then recovers.

---

## 2. Hook permissions

### 2.1 Flags

The hook address must end in `0x2040`: `BEFORE_INITIALIZE_FLAG` (`1 << 13`, `src/libraries/Hooks.sol`
L29) and `AFTER_SWAP_FLAG` (`1 << 6`, L39). `getHookPermissions()` returns exactly this and the base
contract checks it in the constructor (`Hooks.validateHookPermissions`, L83-103).

| Permission | Used | Reason |
| --- | --- | --- |
| beforeInitialize | yes | Binds the deployment to one pool. See 2.2. |
| afterInitialize | no | Nothing to do after initialisation. |
| beforeAddLiquidity | no | Other people may add liquidity to the pool (D14). The hook's own calls skip callbacks anyway. |
| afterAddLiquidity | no | |
| beforeRemoveLiquidity | no | |
| afterRemoveLiquidity | no | |
| beforeSwap | no | The fee is static and the hook never changes a swap. |
| afterSwap | yes | Constant-size record of the lowest base price of a live term. See 2.3. |
| beforeDonate | no | Donations are treated as fees of the range. |
| afterDonate | no | |
| beforeSwapReturnDelta | no | Forbidden: no custom swap accounting. |
| afterSwapReturnDelta | no | Forbidden. |
| afterAddLiquidityReturnDelta | no | Forbidden. |
| afterRemoveLiquidityReturnDelta | no | Forbidden. |

The mechanism itself (deposits, the escrow, exercise, settlement) does not run in callbacks. It runs in
the hook's own `unlock` calls, where the hook is the owner of the position. This is deliberate: nothing
that moves funds happens inside another party's swap.

### 2.2 Why `beforeInitialize` earns its place

- The hook's storage is not keyed by pool. If a second pool could be created with this hook, swaps in
  that pool would call `afterSwap` and write this hook's record. `beforeInitialize` reverts with
  `WrongPool` unless the key is the one fixed at construction (`currency0`, `currency1`, `fee`,
  `tickSpacing`), so every later callback is known to come from the one pool and needs no key check.
- It enforces the static fee: the fee in the key must equal the constructor's fee, and the constructor
  rejects any value above 1,000,000 pips, which excludes the dynamic-fee flag `0x800000`
  (`src/libraries/LPFeeLibrary.sol` L15, L25).
- The same key cannot be initialised twice (`Pool.initialize`, `src/libraries/Pool.sol` L100-107), so the
  hook needs no "initialised" flag.

### 2.3 Why `afterSwap` earns its place, and its limits

The record of a term must say whether the floor was reached. Fees and exercises are known from the
hook's own calls, but the price path is not: if the price went through the floor and no LP exercised,
nothing in the hook's own calls would show it. The lowest base price reached during the live term exists
only while swaps happen, so it is recorded there. A reader of the record can then tell "the floor was
never needed" from "the floor was needed and not used", and an underwriter can see how often past terms
were breached.

What `afterSwap` does, in full:

1. If `params.zeroForOne != baseIsCurrency0`, return immediately. The v4 swap direction can only move
   the tick away from the floor or leave it where it is. Activation seeds the record from the current tick.
2. Otherwise read `currentTermId` and the term's hot storage slot (section 3.3).
3. If the term is activated, not settled and `block.timestamp < expiry`: read the pool tick from
   `slot0` (one `extsload` static call) and, if it is further towards the floor than `extremeTick`,
   store it.
4. Return `(IHooks.afterSwap.selector, 0)`.

Limits that the implementation must respect:

- At most two storage reads of the hook, one read of PoolManager storage, at most one storage write.
  No loop, no token transfer, no call into the PoolManager other than the static read.
- It must not be able to revert for any swap. There is no arithmetic that can overflow and no external
  call that can fail. A revert here would block trading (`Hooks.callHook` bubbles a hook revert,
  `src/libraries/Hooks.sol` L137).
- No payout, limit or permission in the hook reads `extremeTick`. It is a record. Anyone willing to pay
  for a swap can move the pool price for a moment, so the record says "a swap ended at this tick", not
  "the market traded here".

### 2.4 Callbacks that were considered and rejected

See D13. In short: removing the range inside `afterSwap` when the price crosses the floor is not needed
(below the range the position already holds only base, `src/libraries/Pool.sol` L209-217) and would run
liquidity changes inside a stranger's swap; blocking other people's liquidity with `beforeAddLiquidity`
would work against the purpose of attracting liquidity; `beforeSwap` has nothing to do in a static-fee
pool.

---

## 3. Storage layout

### 3.1 Immutables and constants

| Name | Type | Meaning |
| --- | --- | --- |
| `poolManager` | `IPoolManager` | From `BaseHook`. |
| `curator` | `address` | The only address that may call `openTerm`. Fixed for the life of the deployment. |
| `currency0`, `currency1` | `Currency` | The two currencies, sorted. |
| `fee` | `uint24` | Static LP fee of the pool, in pips. |
| `tickSpacing` | `int24` | Tick spacing of the pool. |
| `baseIsCurrency0` | `bool` | True if the base token is `currency0`. |
| `poolId` | `PoolId` | Id of the one pool key `(currency0, currency1, fee, tickSpacing, address(this))`. |

Constants are listed in section 8.

### 3.2 Top-level storage

| Variable | Type | Meaning |
| --- | --- | --- |
| `currentTermId` | `uint256` | Id of the latest term. 0 before the first term. Term ids start at 1. |
| `_terms` | `mapping(uint256 termId => Term)` | Internal. Read through `getTerm` and `termRecord` (the automatic getter of a struct this large risks a stack-too-deep error without via-IR). |
| `_lpAccounts` | `mapping(uint256 termId => mapping(address => LpAccount))` | LP ledger. There is no function that moves an entry to another address. |
| `_entered` | `uint256` | Reentrancy lock for all nine state-changing user functions. |
| `baseClaimedEarly` | `mapping(uint256 termId => uint256)` | Cumulative purchased base delivered to the underwriter before settlement. |

The underwriter of a term is stored in the `Term` itself (section 3.3); there is no underwriter ledger.

No array and no list of participants exists. No function loops over participants or terms.

### 3.3 `Term`

Fields are grouped the way they must be packed. The second group is the "hot slot": it must fit in one
storage slot because `afterSwap` reads it (240 bits).

| Group | Field | Type | Written by | Meaning |
| --- | --- | --- | --- | --- |
| config | `tickLower` | `int24` | `openTerm` | Lower tick of the range. |
| config | `tickUpper` | `int24` | `openTerm` | Upper tick of the range. |
| config | `withdrawEnd` | `uint40` | `openTerm` | End (exclusive) of the part of the deposit window in which LPs may withdraw: `depositEnd − (depositEnd − block.timestamp) / 2` at `openTerm`, so the later half of the window (rounded down) is closed to withdrawals (fix round 1, money-1). |
| config | `depositEnd` | `uint40` | `openTerm` | End of the deposit window (exclusive). |
| config | `auctionEnd` | `uint40` | `openTerm` | End of the auction window (exclusive). |
| config | `minSharePips` | `uint24` | `openTerm` | Fee share offered when the auction starts. |
| config | `maxSharePips` | `uint24` | `openTerm` | Fee share the offer approaches at the end of the auction. |
| config | `maxLiquidity` | `uint128` | `openTerm` | Cap on `totalShares`. Fixes the largest possible escrow target before anyone deposits. |
| config | `minLiquidity` | `uint128` | `openTerm` | Least `totalShares` at `depositEnd`; below it the term is Void (section 4.1). At most `maxLiquidity`; 0 means any non-zero total (fix round 1, money-1). |
| hot | `expiry` | `uint40` | `openTerm` | Last moment of cover (exclusive). |
| hot | `activatedAt` | `uint40` | `underwrite` | Timestamp of activation. 0 means not activated. |
| hot | `settled` | `bool` | `settleTerm` | True once settled. |
| hot | `extremeTick` | `int24` | `underwrite`, `afterSwap` | Tick furthest towards the floor seen at activation or at the end of a swap while live. |
| hot | `totalShares` | `uint128` | `deposit`, `withdraw`, `exercise` | Liquidity of the term's position. Not changed by `settleTerm`. |
| price | `floorPriceX96` | `uint256` | `openTerm` | Floor price, quote per base, times 2^96. |
| escrow | `underwriter` | `address` | `underwrite` | The one underwriter. `address(0)` until activation. |
| escrow | `sharePips` | `uint24` | `underwrite` | Fee share offered at the moment of the fill and fixed for the term. |
| escrow | `escrowTotal` | `uint256` | `underwrite` | Quote tokens escrowed: the escrow target at activation, stored then. Never changed afterwards. |
| use | `escrowPaid` | `uint256` | `exercise` | Quote tokens paid from the escrow to exercising LPs. |
| use | `escrowReleased` | `uint256` | `releaseEscrow` | Quote tokens returned to the underwriter before settlement because no remaining share could use them. |
| use | `baseBought` | `uint256` | `exercise` | Base tokens handed over to the underwriter's side. |
| use | `sharesExercised` | `uint128` | `exercise` | Liquidity removed by exercises. |
| fees | `feesEarned0`, `feesEarned1` | `uint256` | fee collection | Fees collected from the position from activation to settlement. |
| fees | `feesPaid0`, `feesPaid1` | `uint256` | fee collection | Part of the above credited to the underwriter. |
| fees | `lpFeeGrowth0X128`, `lpFeeGrowth1X128` | `uint256` | fee collection | LP fees per share, times 2^128, cumulative, wrapping (section 6.6). |
| settlement | `settledShares` | `uint128` | `settleTerm` | `totalShares` at settlement. |
| settlement | `settledAmount0`, `settledAmount1` | `uint256` | `settleTerm` | Principal removed from the pool at settlement. |
| settlement | `underwriterClaimed` | `bool` | `claim` | True once the underwriter has claimed. |

Only the hot slot must be packed. The config group takes two slots: the ticks, times and share bounds
(216 bits), then `maxLiquidity` and `minLiquidity`.

### 3.4 Accounts

```solidity
struct LpAccount {
    uint128 shares;                 // liquidity units owned
    uint256 feeGrowth0LastX128;     // lpFeeGrowth0X128 when fees were last paid to this LP
    uint256 feeGrowth1LastX128;
}
```

There is no underwriter account: the underwriter's fields are in `Term` (section 3.3).

### 3.5 Where the tokens are

The hook holds ERC-20 balances and nothing else (D7). It holds no ERC-6909 claims and leaves no open
delta in the PoolManager. At any time the hook's balance of a token is the sum, over all terms, of:

- quote: escrow not yet paid, released or returned;
- base: base bought by exercises and not yet claimed;
- both: principal removed at settlement and not yet withdrawn, LP fees collected and not yet paid,
  the underwriter's fees collected and not yet claimed;
- rounding dust, which is never paid out.

The LPs' principal before settlement is not in the hook. It is liquidity in the PoolManager, owned by the hook.

---

## 4. State machine

### 4.1 Phases

The phase of a term is a pure function of storage and `block.timestamp`. There is no stored phase and no
manual phase change except activation and settlement.

```
openTerm          depositEnd             auctionEnd                          expiry
   │──── Deposit ─────│────── Auction ──────│                                   │
   │  LPs join/leave  │  one full fill      │                                   │
   │                  │     └─ filled ──────▶ Live ─────────────────────────────│─ Expired ─ settleTerm ─▶ Settled
   │                  │                     └─ nobody filled ─▶ Void            │
   │                  └─ nobody deposited ─▶ Void
```

```
phaseOf(termId):
    if termId == 0 or termId > currentTermId      -> None
    if term.settled                               -> Settled
    if term.activatedAt != 0:
        if block.timestamp < term.expiry          -> Live
        else                                      -> Expired
    if block.timestamp < term.depositEnd          -> Deposit
    if term.totalShares == 0
       or term.totalShares < term.minLiquidity    -> Void
    if block.timestamp < term.auctionEnd          -> Auction
    else                                          -> Void
```

| Phase | Meaning | LPs may | Underwriters may | Anyone may |
| --- | --- | --- | --- | --- |
| None | No such term. | | | |
| Deposit | Deposit window. Liquidity is in the pool, without a floor. | `deposit`; `withdraw` before `withdrawEnd` (the first half of the window) | | |
| Auction | LP set frozen. Waiting for one fill of the whole target. | nothing | `underwrite` (anyone) | |
| Live | The floor is in force. | `exercise` | `claimPurchasedBase` | `releaseEscrow` (pays the underwriter), `settleTerm` if no shares are left |
| Expired | Cover has ended, not yet settled. | nothing | nothing | `settleTerm` |
| Settled | Everything is in the hook, claims are open. | `withdraw` | `claim` | |
| Void | Nobody filled the escrow in time, or fewer than `max(1, minLiquidity)` liquidity units were deposited. There is no underwriter. | `withdraw` | nothing | |

Only the current term can be in Deposit, Auction, Live or Expired. Earlier terms are Settled or Void.

### 4.2 Transitions

| # | From | To | Trigger | Caller | Preconditions | Effects |
| --- | --- | --- | --- | --- | --- | --- |
| T1 | None, Settled or Void (of the current term) | Deposit (new term) | `openTerm` | curator | Pool initialised. Parameters inside the hard limits (section 8). | New term stored. `TermOpened`. |
| T2 | Deposit | Deposit | `deposit` | anyone | Pool price strictly inside the range. `totalShares + liquidity <= maxLiquidity`. Amount caps respected. | Liquidity added to the position, paid by the caller. Shares credited. |
| T3 | Deposit | Deposit | `withdraw` | an LP with shares | `block.timestamp < withdrawEnd`. | All of the LP's liquidity removed and paid out with its fees. |
| T4 | Deposit | Auction | time | none | `block.timestamp >= depositEnd`, `totalShares > 0` and `totalShares >= minLiquidity` | LP set frozen. The escrow target is fixed because `totalShares` can no longer change. |
| T5 | Deposit | Void | time | none | `block.timestamp >= depositEnd` and (`totalShares == 0` or `totalShares < minLiquidity`) | |
| T6 | (removed) | | | | | Partial fills no longer exist (abuse-1). |
| T7 | Auction | Live | `underwrite` or `underwriteWithMinPrice` | anyone | Deadline met. The optional minimum must hold at funding and activation. | The whole target is pulled from the caller, who becomes the underwriter at the share offered now. Fees accrued so far collected for LPs only, `activatedAt` set, `extremeTick` set to the current tick, `TermActivated`. |
| T8 | Auction | Void | time | none | `block.timestamp >= auctionEnd`, not activated | |
| T9 | Live | Live | `exercise` | an LP with shares | `minQuoteOut` met. No price condition. | Liquidity removed. Base, if any, moves to the underwriter's side. The LP is paid from the escrow for it. Fees collected and split. |
| T9a | Live | Live | `releaseEscrow` | anyone | Remaining escrow exceeds `escrowRequired` (section 6.2). | The excess is paid to the underwriter. |
| T9b | Live | Live | `claimPurchasedBase` | term underwriter | Exercises have bought additional base since the last delivery. | Transfer that base to the underwriter, update the term’s cumulative delivery and emit `PurchasedBaseClaimed`. |
| T10 | Live | Live | a swap in the pool | PoolManager (`afterSwap`) | | `extremeTick` updated if the tick moved further towards the floor. |
| T11 | Live | Expired | time | none | `block.timestamp >= expiry` | Exercise is no longer possible. |
| T12 | Expired, or Live with `totalShares == 0` | Settled | `settleTerm` | anyone | | Remaining liquidity removed. Fees collected and split. Settlement amounts stored. `TermSettled`. |
| T13 | Settled | Settled | `withdraw`, `claim` | LP, underwriter | Caller has something to claim. | LP: pro-rata payout in kind. Underwriter: everything left for it, in kind. |
| T14 | Void | Void | `withdraw` | LP | Caller has shares. | Liquidity removed at the current price, paid with all its fees. |

What cannot happen:

- A term cannot become Live with less than the full escrow, and cannot become Live after `auctionEnd`.
- Nobody can join after `depositEnd`. Nobody can leave in the second half of the deposit window
  (from `withdrawEnd`), so whoever leaves frees its room while other LPs can still take it (money-1).
  Nobody can leave during Auction, Live or Expired except by
  exercising while Live (D10). Because `exercise` has no price condition, an exercise when the removed
  liquidity holds no base is in effect a withdrawal, and an LP can create that price itself for the
  cost of round-trip swap fees (Q1).
- The curator cannot change, cancel, pause or extend a term, and has no function that moves tokens.
- Nothing is exercised automatically, by anyone, at any time (D9).

### 4.3 Price manipulation at each state change

The hook has no oracle. Wherever it reads the pool price, the table says what a manipulator can do and
what protects the affected party.

| State change | What it reads from the pool | What a manipulator can do | Protection |
| --- | --- | --- | --- |
| `openTerm` | Current tick, for the range limits. | Open a range around a pushed price. Or make `openTerm` revert with `RangeOutsideLimits` by moving the price first: while the pool has no liquidity in range (before term 1, and after every settled term) this costs only gas (F19). | The range is public before anyone commits. LPs and the underwriter join afterwards, by choice. The limits are a sanity check, not a security boundary. Against the revert grief: none in the hook. A curator that needs it is a contract that sets the price and calls `openTerm` in one transaction (non-goal 15). |
| `deposit` | Current price sets the two amounts. | Sandwich the add: the LP deposits at a pushed price and loses when it reverts. Or make the deposit revert with `PriceOutOfRange` by moving the price out of the range first: free while the pool has no liquidity in range (for example before the first deposit of a term); once there is liquidity it costs round-trip swap fees, which before activation go to the LPs, so a dominant LP gets most of them back. | `amount0Max`, `amount1Max`, and the price must be inside the range. Against the revert grief: none in the hook. An LP that needs it deposits from a contract account that sets the price and deposits in one transaction (non-goal 15). |
| `withdraw` in Deposit or Void, `settleTerm` | Current price sets the mix of tokens removed. | Push the price before the removal. | None needed. The pusher trades against the position along its curve and pays for it; valued at the true price the removed tokens are worth at least as much as before the push. |
| `underwrite` | Nothing. The amount and the share depend on time only. | Nothing at the hook. | The underwriter alone decides whether to fill, with its own view of the market price; the pool price is not evidence of the market price. `deadline` bounds how long a pending fill can wait to be included. |
| activation | Current tick, stored in the record only. | Nothing of value. | |
| `exercise` | Current price sets how much base the removed liquidity holds. | Push the price down before an LP exercises so that the LP sells more base at the floor price. With `Δ` extra base sold this way the underwriter gains about `Δ·(√(K·p) − K)`. Push the price above the range: the exercise still succeeds and pays the quote the liquidity held, which is worth more than the floor (section 6.4). An LP can itself push the price up, exercise and push it back, which is a cheap early exit (Q1). | `minQuoteOut`. The floor itself cannot be undercut: section 6.4. No pool price makes `exercise` revert when `minQuoteOut <= floorPayout(ℓ) − (floorPriceX96 >> 96) − 2`. |
| `releaseEscrow` | Nothing. | Nothing. | |
| `withdraw` in Settled, `claim` | Nothing. | Nothing. | |
| `afterSwap` | Current tick. | Mark the floor as reached by paying for a swap. | Record only. |

Timestamps are block timestamps. A block producer can shift them by a few seconds, which moves the
offered fee share by a few pips and the exercise deadline by a few seconds.

---

## 5. External functions

Conventions:

- Every external or public function, event and error has NatSpec. Every Solidity file starts with
  `// SPDX-License-Identifier: MIT` and `pragma solidity ^0.8.26;`.
- Files: `src/floorrange/FloorRangeHook.sol` (the hook), `src/floorrange/interfaces/IFloorRangeHook.sol`
  (structs, enum, events, errors, function declarations), `src/floorrange/libraries/FloorMath.sol`
  (the pure formulas of section 6).
- The nine state-changing user functions (`openTerm`, `deposit`, `withdraw`, `underwrite`, `exercise`,
  `releaseEscrow`, `claimPurchasedBase`, `settleTerm`, `claim`) share one reentrancy lock and revert with `Reentrancy()` when
  re-entered.
- Reverts are listed in the order they are checked. `WrongPhase(Phase current)` carries the phase the
  term is actually in.
- Storage is updated before any token leaves the hook. ERC-20 moves use solmate `SafeTransferLib`.
- The calls that use the liquidity routine (`deposit`, `withdraw` in Deposit or Void, `underwrite`,
  `exercise`, `settleTerm`) cannot be made while the PoolManager is unlocked
  by someone else, because `unlock` reverts with `AlreadyUnlocked` (`src/PoolManager.sol` L105). They
  cannot be nested inside another contract's unlock callback.

### 5.1 Constructor

```solidity
constructor(IPoolManager poolManager_, Currency base_, Currency quote_, uint24 fee_, int24 tickSpacing_, address curator_)
```

| Reverts | When |
| --- | --- |
| `InvalidCurrencies()` | `base_ == quote_`, or either is the native currency (`address(0)`). |
| `InvalidFee()` | `fee_ > 1_000_000`. This also rejects the dynamic-fee flag. |
| `InvalidCurator()` | `curator_ == address(0)`. |
| `Hooks.HookAddressNotValid(address)` | The deployed address does not encode exactly the flags of section 2.1 (from `BaseHook`). |

Sets the immutables of section 3.1. It makes no external call (the test fixture deploys by etching code
at the flagged address and running the constructor there). Tick spacing bounds are checked by the
PoolManager at initialisation (`src/PoolManager.sol` L119-120).

### 5.2 Callbacks

| Function | Caller | Behaviour |
| --- | --- | --- |
| `getHookPermissions()` | anyone (pure) | Returns `beforeInitialize = true`, `afterSwap = true`, everything else false. |
| `beforeInitialize(address, PoolKey calldata key, uint160)` | PoolManager only (`NotPoolManager()`) | Reverts with `WrongPool()` unless `key.currency0`, `key.currency1`, `key.fee`, `key.tickSpacing` equal the immutables. Returns its selector. No storage write, no event. |
| `afterSwap(address, PoolKey calldata, SwapParams calldata, BalanceDelta, bytes calldata)` | PoolManager only | Section 2.3. Returns `(selector, 0)`. No event. |
| `unlockCallback(bytes calldata data)` | PoolManager only | Runs the one liquidity routine of section 7.1 and returns `abi.encode(callerDelta, feesAccrued)`. It is reached only through the hook's own `unlock` call, because the PoolManager calls back `msg.sender` (`src/PoolManager.sol` L110). |

Every other `IHooks` callback keeps the base behaviour and reverts with `HookNotImplemented()`.

### 5.3 `openTerm`

```solidity
struct TermParams {
    int24 tickLower;
    int24 tickUpper;
    uint40 depositEnd;
    uint40 auctionEnd;
    uint40 expiry;
    uint24 minSharePips;
    uint24 maxSharePips;
    uint128 maxLiquidity;
    uint128 minLiquidity;
}

function openTerm(TermParams calldata p) external returns (uint256 termId);
```

| # | Reverts | When |
| --- | --- | --- |
| 1 | `NotCurator()` | `msg.sender != curator`. |
| 2 | `TermInProgress(uint256 termId)` | A term exists and its phase is not Settled or Void. |
| 3 | `PoolNotInitialized()` | The pool's `sqrtPriceX96` is 0. |
| 4 | `InvalidRange()` | `tickLower >= tickUpper`, a tick is not a multiple of `tickSpacing`, or a tick is outside `[TickMath.minUsableTick(tickSpacing), TickMath.maxUsableTick(tickSpacing)]`. |
| 5 | `RangeOutsideLimits()` | `floorDistance` or `upsideDistance` (section 6.1, measured from the current tick) is outside `[MIN_BOUNDARY_DISTANCE_TICKS, MAX_BOUNDARY_DISTANCE_TICKS]`. |
| 6 | `TimingOutsideLimits()` | `depositEnd − block.timestamp`, `auctionEnd − depositEnd` or `expiry − auctionEnd` is outside its window limits (section 8), or any of them would be negative. |
| 7 | `ShareOutsideLimits()` | `minSharePips > maxSharePips` or `maxSharePips > MAX_FEE_SHARE_PIPS`. |
| 8 | `FloorPriceTooSmall()` | `floorPriceX96 < MIN_FLOOR_PRICE_X96`. |
| 9 | `InvalidLiquidityCap()` | `maxLiquidity == 0` or `minLiquidity > maxLiquidity`. |

Revert 5 reads the live tick. While the pool has no liquidity in range anyone can move that tick for gas
only and make this call revert (section 4.3, non-goal 15). The curator may be a contract that sets the
price and calls `openTerm` in the same transaction; `openTerm` does not use `unlock`, so it can follow a
swap in the same transaction.

Effects: `termId = ++currentTermId`; the config (including `maxLiquidity` and `minLiquidity`), `expiry`,
`floorPriceX96` and `withdrawEnd = depositEnd − (depositEnd − block.timestamp) / 2` are stored; everything
else is zero. Emits `TermOpened(termId, tickLower, tickUpper, floorPriceX96, depositEnd, auctionEnd,
expiry, minSharePips, maxSharePips, maxLiquidity, minLiquidity, withdrawEnd)`.

### 5.4 `deposit`

```solidity
function deposit(uint256 termId, uint128 liquidity, uint256 amount0Max, uint256 amount1Max)
    external returns (uint256 amount0, uint256 amount1);
```

The caller adds `liquidity` units to the term's position at the current pool price and pays both tokens.
It must have approved the hook for both tokens. A caller that already has shares may add more.

| # | Reverts | When |
| --- | --- | --- |
| 1 | `WrongPhase(phase)` | Phase is not Deposit. |
| 2 | `ZeroAmount()` | `liquidity == 0`. |
| 3 | `LiquidityCapExceeded()` | `totalShares + liquidity > maxLiquidity` (computed without overflow: `liquidity > maxLiquidity − totalShares`). |
| 4 | `PriceOutOfRange()` | Not `sL < sqrtPriceX96 < sU`, where `sL` and `sU` are the sqrt prices at `tickLower` and `tickUpper` (notation of section 6). |
| 5 | `SlippageExceeded()` | The principal owed is more than `amount0Max` or `amount1Max`. Checked inside the unlock, before any token is pulled. |
| 6 | PoolManager errors | For example `TickLiquidityOverflow`, or a failed token transfer. |

Revert 4 reads the live price, which anyone can move for gas only while the position is empty (section
4.3, non-goal 15). Shares are credited to `msg.sender`; an LP that needs to set the price and deposit
atomically deposits from its own contract account, which is then the LP.

Effects, in order:

1. Liquidity routine with `liquidityDelta = +liquidity`, payer = caller (section 7.1). The caller pays
   exactly the principal the PoolManager charges (section 6.3). Fees accrued by the position so far
   arrive in the hook.
2. Those fees are credited to the LPs who were in the position before this call (section 6.6, with the
   share count before the increase). When that count is 0 (the first deposit of a term, or a deposit
   after every LP withdrew), the fees are 0 and the accumulator is not touched (section 6.6).
3. The caller's own pending fees are computed and its fee marks are set to the current values.
4. `account.shares += liquidity`, `term.totalShares += liquidity`.
5. Pending fees, if any, are paid to the caller.

Events: `FeesCollected` (if fees were collected), `LpFeesPaid` (if fees were paid),
`Deposited(termId, lp, liquidity, amount0, amount1)`. Returns the principal paid.

### 5.5 `withdraw`

```solidity
function withdraw(uint256 termId)
    external returns (uint256 amount0, uint256 amount1, uint256 fees0, uint256 fees1);
```

Pays out the caller's whole LP position in the term. There is no partial withdrawal.

| # | Reverts | When |
| --- | --- | --- |
| 1 | `WrongPhase(phase)` | Phase is not Deposit, Void or Settled. |
| 2 | `WithdrawalsClosed()` | Phase is Deposit and `block.timestamp >= withdrawEnd` (the second half of the deposit window). |
| 3 | `NothingToClaim()` | The caller has no shares in the term. |

In Deposit or Void:

1. Liquidity routine with `liquidityDelta = −shares`. Principal and accrued fees arrive in the hook.
2. Fees are credited to LPs (share count before the decrease). No part goes to underwriters.
3. The caller's pending fees are computed.
4. `account.shares = 0`, `term.totalShares −= shares`.
5. The hook pays the caller the principal of step 1 and its pending fees.

In Settled:

1. The caller's pending fees are computed.
2. `amountN = mulDiv(settledAmountN, shares, settledShares)`, rounded down.
3. `account.shares = 0`.
4. The hook pays the caller both amounts and its pending fees.

Events: `FeesCollected` (Deposit or Void only, if any), `Withdrawn(termId, lp, liquidity, amount0, amount1)`,
`LpFeesPaid` (if any). Returns principal and fees separately.

### 5.6 `underwrite`

```solidity
function underwrite(uint256 termId, uint256 deadline)
    external returns (uint256 amount, uint24 sharePips);
function underwriteWithMinPrice(uint256 termId, uint256 deadline, uint256 minBasePriceX96)
    external returns (uint256 amount, uint24 sharePips);
```

The caller escrows the whole target of the term in one call and becomes its one underwriter; the term
activates in the same call. There are no partial fills (non-goal 14, D5). The caller must have approved
the hook for the quote token. The target is fixed and public from `depositEnd` (`escrowTarget`), so the
call takes no amount. The escrow cannot be withdrawn except through `releaseEscrow` and `claim`.

| # | Reverts | When |
| --- | --- | --- |
| 1 | `WrongPhase(phase)` | Phase is not Auction. |
| 2 | `DeadlinePassed()` | `block.timestamp > deadline`. |

The original entry accepts any current price. The optional entry lets the underwriter sign a minimum
pool price for the base token, expressed in quote atoms per base atom times 2^96. Use the same units
as `getTerm(termId).floorPriceX96`. For a human price first multiply by 10^(quote decimals − base
decimals), then by 2^96 and round a required minimum upward. A zero minimum skips the check. An
inclusive minimum uses the current square-root price in either token order, rounded down to the
integer Q96 ratio. Read the price before pulling funds and verify a change again before activation.
A miss reverts with `SlippageExceeded()`, including all changes to fees, allowances and escrow.
A writer still has to assess the executable size at that pool price, external prices and future risk.

Effects, in order:

1. `amount = escrowTarget(termId)` (section 6.2, from `totalShares`, which is frozen in Auction and is
   greater than 0). `sharePips = offeredSharePips(termId)` (section 6.5).
2. `term.underwriter = msg.sender`, `term.sharePips = sharePips`, `term.escrowTotal = amount`.
3. Exactly `amount` quote tokens are pulled from the caller into the hook.
4. Liquidity routine with `liquidityDelta = 0`, which collects the fees the position accrued so far
   (the position has liquidity, so this does not revert, F9).
5. Those fees are credited to LPs only (`activatedAt` is still 0 at this point).
6. `activatedAt = block.timestamp`, `extremeTick =` current pool tick read from `slot0` after step 4.
7. `TermActivated(termId, underwriter, amount, sharePips, totalShares, tick)`.

Returns the amount escrowed and the fee share recorded.

### 5.6a `releaseEscrow`

```solidity
function releaseEscrow(uint256 termId) external returns (uint256 released);
```

Pays the underwriter the escrow that no remaining share can use. Anyone may call it; the tokens always go
to `term.underwriter`.

| # | Reverts | When |
| --- | --- | --- |
| 1 | `WrongPhase(phase)` | Phase is not Live. |
| 2 | `NothingToClaim()` | `releasable == 0`. |

Effects, in order:

1. `remaining = escrowTotal − escrowPaid − escrowReleased`;
   `required = escrowRequired(termId)` (section 6.2, from the current `totalShares`);
   `releasable = remaining > required ? remaining − required : 0`.
2. `escrowReleased += releasable`.
3. `releasable` quote tokens are paid to `term.underwriter`.
4. `EscrowReleased(termId, underwriter, releasable)`.

After the call the remaining escrow equals `escrowRequired` exactly. Section 6.2 shows it still covers
every later exercise.

### 5.6b `claimPurchasedBase`

The term's underwriter can call `claimPurchasedBase(termId)` while the floor is live. Each LP
exercise irrevocably assigns its delivered base to the underwriter. The call transfers the outstanding
purchase quantity, `baseBought − baseClaimedEarly[termId]`, to that same underwriter. It advances
`baseClaimedEarly[termId]` to `baseBought` before transferring and emits
`PurchasedBaseClaimed(termId, underwriter, basePaid)`. A non-live term reverts with `WrongPhase`.
An unauthorized caller, or a second call before any further purchase, reverts with `NothingToClaim`.

The cumulative purchase in `termRecord` includes every exercise. Remaining LPs retain their quote
escrow in full. The fee entitlements of both parties stay claimable through their existing paths.
After expiry anyone can settle the term. At final claim the underwriter receives any purchased base
it left in the hook, accrued fees and remaining escrow. The early call requires no interaction with
the pool. An underwriter that wants to sell the received tokens chooses a venue and bears its fees
and execution price.

### 5.7 `exercise`

```solidity
function exercise(uint256 termId, uint128 liquidity, uint256 minQuoteOut)
    external returns (uint256 baseDelivered, uint256 quoteOut);
```

The caller gives up `liquidity` of its shares. The hook removes that liquidity from the pool. All base
tokens it held go to the underwriter's side, and the caller receives the quote tokens it held plus the
floor price for every base token, from the escrow. One call, no approval needed. There is no price
condition: when the removed liquidity holds no base (the price is at or above the top of the range in
base terms), `baseDelivered == 0`, `quoteFromEscrow == 0` and the call succeeds as a plain exit (D8).

| # | Reverts | When |
| --- | --- | --- |
| 1 | `WrongPhase(phase)` | Phase is not Live. |
| 2 | `ZeroAmount()` | `liquidity == 0`. |
| 3 | `InsufficientShares()` | `liquidity > account.shares`. |
| 4 | `SlippageExceeded()` | `quotePrincipal + quoteFromEscrow < minQuoteOut`. |

Effects, in order:

1. Liquidity routine with `liquidityDelta = −liquidity`. Principal and accrued fees arrive in the hook.
   `baseDelivered` and `quotePrincipal` are the principal in the base and quote currency (section 6.3).
2. `quoteFromEscrow = mulDiv(baseDelivered, floorPriceX96, 2^96)`, rounded down.
   `quoteOut = quotePrincipal + quoteFromEscrow`.
3. Fees are split between the underwriter and LPs (section 6.6, share count before the decrease).
4. The caller's pending fees on all its shares are computed.
5. `term.escrowPaid += quoteFromEscrow`, `term.baseBought += baseDelivered`,
   `term.sharesExercised += liquidity`, `account.shares −= liquidity`, `term.totalShares −= liquidity`.
6. The hook pays the caller: in the quote token `quoteOut` plus its pending fees in that currency, in the
   base token its pending fees in that currency. The base tokens delivered stay in the hook for the
   underwriter.

Events: `FeesCollected` (if any), `Exercised(termId, lp, liquidity, baseDelivered, quotePrincipal,
quoteFromEscrow)`, `LpFeesPaid` (if any). `minQuoteOut` does not count fees.

### 5.8 `settleTerm`

```solidity
function settleTerm(uint256 termId) external;
```

| # | Reverts | When |
| --- | --- | --- |
| 1 | `WrongPhase(phase)` | Phase is not Expired, and not (Live with `totalShares == 0`). |

Effects, in order:

1. If `totalShares > 0`: liquidity routine with `liquidityDelta = −totalShares`; fees are split as in
   `exercise`; `settledAmount0`, `settledAmount1` = the principal removed.
2. `settledShares = totalShares`, `settled = true`.

If `totalShares == 0` the PoolManager is not called: touching an empty position reverts
(`src/libraries/Position.sol` L84-86). Events: `FeesCollected` (if any),
`TermSettled(termId, settledShares, settledAmount0, settledAmount1)`.

### 5.9 `claim`

```solidity
function claim(uint256 termId)
    external returns (uint256 escrowReturned, uint256 baseReceived, uint256 fees0, uint256 fees1);
```

| # | Reverts | When |
| --- | --- | --- |
| 1 | `WrongPhase(phase)` | Phase is not Settled. (A void term has no underwriter and nothing to refund.) |
| 2 | `NothingToClaim()` | `msg.sender != term.underwriter`, or `term.underwriterClaimed`. |

Amounts, exact (there is one claimant, so nothing is divided):
`escrowReturned = escrowTotal − escrowPaid − escrowReleased`, `baseReceived = baseBought − baseClaimedEarly[termId]`,
`feesN = feesPaidN`.

Then `underwriterClaimed = true`, and the hook pays the caller: in the quote token `escrowReturned` plus
its fees in that currency, in the base token `baseReceived` plus its fees in that currency. The base
tokens are paid in kind. Nothing is converted.
Emits `UnderwriterClaimed(termId, underwriter, escrowReturned, baseReceived, fees0, fees1)`.

### Optional `settleAndClaim`

`settleAndClaim(uint256 termId)` is available to the term's underwriter. It returns the same four raw amounts as `claim`. If settlement is pending, the term must be expired or live with zero remaining shares. It first performs the ordinary settlement, including the LP fee split, then pays the outstanding underwriter claim in the same transaction. If someone already settled the term, the call pays only the unpaid claim. Prior escrow releases and base collections count toward the writer's final balance. An unauthorized or already-paid caller receives `NothingToClaim`. An eligible writer attempting to settle a live term with remaining shares receives `WrongPhase(Live)`. A failed call reverts the entire operation. Existing permissionless settlement and separate writer claims remain available.

### 5.10 Views

| Function | Returns |
| --- | --- |
| `poolKey()` | The one `PoolKey`. |
| `phaseOf(uint256 termId)` | Section 4.1. |
| `getTerm(uint256 termId)` | The whole `Term` struct, in memory. |
| `termRecord(uint256 termId)` | `TermRecord`: `activatedAt`, `settled`, `underwriter`, `sharePips`, `escrowTotal`, `escrowPaid`, `escrowReleased`, `baseBought`, `sharesExercised`, `feesEarned0`, `feesEarned1`, `feesPaid0`, `feesPaid1`, `extremeTick`, `floorReached`. This is "the record" of a term. |
| `lpAccount(uint256 termId, address lp)` | The `LpAccount`. |
| `escrowTarget(uint256 termId)` | Once activated: the stored `escrowTotal`. Before: section 6.2 from the current `totalShares`, which is fixed from `depositEnd` until activation (in Auction it is the amount `underwrite` pulls). |
| `escrowRequired(uint256 termId)` | Section 6.2 from the current `totalShares`: the escrow the remaining shares can still use. Falls with every exercise. |
| `releasableEscrow(uint256 termId)` | What `releaseEscrow` would pay now; 0 outside Live. |
| `offeredSharePips(uint256 termId)` | The fee share a fill would record now. Reverts with `WrongPhase` outside Auction. |
| `floorPayout(uint256 termId, uint128 liquidity)` | `mulDiv(maxBase(liquidity, round down), floorPriceX96, 2^96)`: what exercising `liquidity` pays when the position holds only base. The LP's bound. |
| `previewExercise(uint256 termId, uint128 liquidity)` | `(baseDelivered, quotePrincipal, quoteFromEscrow)` an exercise would produce at the current pool price. Use it to set `minQuoteOut`. |
| `pendingLpFees(uint256 termId, address lp)` | Fees already collected into the hook and owed to the LP. Fees still inside the pool are not included. |
| `floorReached(uint256 termId)` | Section 6.1. False if the term never activated. |

#### Account-level exercise receipt

`FloorRangeLens.previewExercise(hook, termId, lp, sharesToExercise)` is a read-only quote for a live LP.
It uses the hook's phase and ownership checks and reads the position's latest fee growth directly from
v4. It first rounds the position fees, splits the underwriter's portion, increments LP fee growth, and
computes the LP's whole-account fees against its last mark, in the same order as an exercise. This
includes fees still in the pool and fees credited by earlier collections. Even on a partial exercise,
fees are paid on all shares held just before the call.

| Receipt fields | How the LP uses them |
| --- | --- |
| `baseDelivered` | Base principal handed to the underwriter. |
| `quotePrincipal + quoteFromEscrow` | Quote proceeds before fees. Apply the LP's slippage tolerance to this sum for `exercise(..., minQuoteOut)`. |
| `baseFees`, `quoteFees` | Fees paid into the LP wallet. The wallet gains `baseFees` base and `quotePrincipal + quoteFromEscrow + quoteFees` quote. |

A wallet can query the lens for any FloorRange pool. Its result describes a successful exercise at the
queried block. A subsequent swap, collection or phase transition can change the amounts or eligibility.
For each pool currency, v4 encodes removed principal plus the whole position's uncollected fees as a
signed 128-bit delta. The lens returns v4's `SafeCastOverflow` error when that sum exceeds the maximum;
fees already held by the hook and payments from the hook's escrow are outside that bound.
The lens has no storage or permissions and the hook never calls it.

### 5.11 Events and errors

```solidity
event TermOpened(uint256 indexed termId, int24 tickLower, int24 tickUpper, uint256 floorPriceX96,
                 uint40 depositEnd, uint40 auctionEnd, uint40 expiry, uint24 minSharePips, uint24 maxSharePips,
                 uint128 maxLiquidity, uint128 minLiquidity, uint40 withdrawEnd);
event Deposited(uint256 indexed termId, address indexed lp, uint128 liquidity, uint256 amount0, uint256 amount1);
event Withdrawn(uint256 indexed termId, address indexed lp, uint128 liquidity, uint256 amount0, uint256 amount1);
event LpFeesPaid(uint256 indexed termId, address indexed lp, uint256 fees0, uint256 fees1);
event TermActivated(uint256 indexed termId, address indexed underwriter, uint256 escrowTotal, uint24 sharePips,
                    uint128 liquidity, int24 tick);
event EscrowReleased(uint256 indexed termId, address indexed underwriter, uint256 amount);
event FeesCollected(uint256 indexed termId, uint256 fees0, uint256 fees1, uint256 toUnderwriter0, uint256 toUnderwriter1);
event Exercised(uint256 indexed termId, address indexed lp, uint128 liquidity, uint256 baseDelivered,
                uint256 quotePrincipal, uint256 quoteFromEscrow);
event TermSettled(uint256 indexed termId, uint128 liquidity, uint256 amount0, uint256 amount1);
event PurchasedBaseClaimed(uint256 indexed termId, address indexed underwriter, uint256 basePaid);
event UnderwriterClaimed(uint256 indexed termId, address indexed underwriter, uint256 escrowReturned,
                         uint256 baseReceived, uint256 fees0, uint256 fees1);

error InvalidCurrencies();
error InvalidFee();
error InvalidCurator();
error WrongPool();
error NotCurator();
error TermInProgress(uint256 termId);
error PoolNotInitialized();
error InvalidRange();
error RangeOutsideLimits();
error TimingOutsideLimits();
error ShareOutsideLimits();
error FloorPriceTooSmall();
error InvalidLiquidityCap();
error WrongPhase(Phase current);
error ZeroAmount();
error LiquidityCapExceeded();
error WithdrawalsClosed();
error PriceOutOfRange();
error SlippageExceeded();
error DeadlinePassed();
error InsufficientShares();
error NothingToClaim();
error Reentrancy();
```

`NotPoolManager()` and `HookNotImplemented()` come from `BaseHook`.

### 5.12 Implementation notes

- Imports are limited to `src/common/BaseHook.sol`, v4-core (`IPoolManager`, `IHooks`, `IUnlockCallback`,
  `Hooks`, `StateLibrary`, `TickMath`, `SqrtPriceMath`, `FullMath`, `FixedPoint96`, `FixedPoint128`,
  `SafeCast`, the types) and solmate (`SafeTransferLib`, `ERC20`).
- via-IR is not available. Keep functions short, pass `Term storage` and small memory structs, and move
  the formulas into `FloorMath` so no function runs out of stack.
- `sL` and `sU` are recomputed from the ticks with `TickMath.getSqrtPriceAtTick` where needed. They are
  not stored.
- The data passed to `unlock` carries everything the callback needs (term id, liquidity delta, payer,
  the two caps). The callback reads no transient or temporary storage.
- `liquidity` arguments are `uint128`; the PoolManager casts the delta to `int128` and reverts above
  `type(int128).max` (`src/PoolManager.sol` L164).
- The LP fee accumulator and the mark difference wrap (an `unchecked` block), as the PoolManager's own
  fee growth does (`src/libraries/Position.sol` L91-97); section 6.6.

---

## 6. Exact formulas

Notation: `sL = TickMath.getSqrtPriceAtTick(tickLower)`, `sU = TickMath.getSqrtPriceAtTick(tickUpper)`,
`s` = the pool's `sqrtPriceX96`, `tick` = the pool's `slot0` tick, `Q96 = 2^96`, `Q128 = 2^128`,
`PIPS = 1_000_000`, `mulDiv` = `FullMath.mulDiv` (rounds down), `mulDivUp` = `FullMath.mulDivRoundingUp`.
The pool price is `P = (s / Q96)^2`, in `currency1` per `currency0`.

Rounding rule for the whole hook: every amount the hook pays out is rounded down, every amount it
requires is rounded up, and it keeps the difference.

### 6.1 The two token orders

| Quantity | Base is `currency0` | Base is `currency1` |
| --- | --- | --- |
| Base price in quote tokens | `P` | `1 / P` |
| "The price falls" means | `s` decreases (`zeroForOne` swaps) | `s` increases (`oneForZero` swaps) |
| Floor boundary tick | `tickLower` | `tickUpper` |
| The position holds only base when | `tick < tickLower` | `tick >= tickUpper` |
| Price at or beyond the floor boundary (tests only; no hook check uses it since review) | `s <= sL` | `s >= sU` |
| `floorPriceX96` | `mulDiv(sL, sL, Q96)` | `mulDiv(2^192, Q96, sU) / sU` |
| `maxBase(liquidity, roundUp)` | `SqrtPriceMath.getAmount0Delta(sL, sU, liquidity, roundUp)` | `SqrtPriceMath.getAmount1Delta(sL, sU, liquidity, roundUp)` |
| Base principal of a liquidity change | `amount0` | `amount1` |
| Quote principal of a liquidity change | `amount1` | `amount0` |
| `floorDistance` at open | `tick − tickLower` | `tickUpper − tick` |
| `upsideDistance` at open | `tickUpper − tick` | `tick − tickLower` |
| `afterSwap` stores the new tick when | `tick < extremeTick` | `tick > extremeTick` |
| `floorReached` | activated and `extremeTick < tickLower` | activated and `extremeTick >= tickUpper` |

Both expressions for `floorPriceX96` are the exact floor of the real value: `sL^2 / 2^96` for the first,
and `2^288 / sU^2` for the second (a floor of a floor by an integer is the floor of the quotient). The
intermediate `mulDiv(2^192, Q96, sU)` fits in 256 bits because `sU > TickMath.MIN_SQRT_PRICE > 2^32`
(`src/libraries/TickMath.sol` L31). Rounding the floor price down is in favour of the underwriters by less
than one part in `floorPriceX96`, which `MIN_FLOOR_PRICE_X96` keeps below `2^-32`.

The position holds only base exactly when `floorReached` would be true for the current tick: the
PoolManager computes the principal of a liquidity change from the tick, with the single-currency branch
for `tick < tickLower` and for `tick >= tickUpper` (`src/libraries/Pool.sol` L209-236).

### 6.2 Floor price, escrow and floor payment

| Quantity | Formula | Rounds |
| --- | --- | --- |
| `escrowRequired(L)` for `L` shares | `mulDivUp(maxBase(L, true), floorPriceX96, Q96)`; 0 when `L == 0` | up, twice |
| Escrow target of a term | `escrowRequired(totalShares)` with `totalShares` frozen at `depositEnd`; stored as `escrowTotal` at activation | up, twice |
| Payment from escrow for `b` base tokens | `mulDiv(b, floorPriceX96, Q96)` | down |
| `floorPayout(liquidity)` | `mulDiv(maxBase(liquidity, false), floorPriceX96, Q96)` | down, twice |
| Releasable escrow (Live only) | `max(0, escrowTotal − escrowPaid − escrowReleased − escrowRequired(totalShares))` | exact |

Why the escrow always covers the floor. `maxBase(·, false)` is the floor of a quantity that is linear in
the liquidity, so for liquidity removed in pieces `ℓ_1 + ... + ℓ_n <= L` the base delivered satisfies
`Σ b_i <= Σ maxBase(ℓ_i, false) <= maxBase(L, false) <= maxBase(L, true)`. Each payment is rounded down,
so `Σ mulDiv(b_i, K, Q96) <= mulDiv(Σ b_i, K, Q96) <= target`. Removing liquidity when the price is
inside the range delivers less base than `maxBase(ℓ_i, false)`, so the bound holds at every price.

Why releases keep the escrow sufficient. Let `B(ℓ)` be the exact real base amount of `ℓ` liquidity over
the whole range (`ℓ·Q96·(sU − sL)/(sU·sL)` if base is `currency0`, `ℓ·(sU − sL)/Q96` if base is
`currency1`). It is linear in `ℓ`, and `maxBase(ℓ, false) <= B(ℓ) <= maxBase(ℓ, true)`; every removal
delivers at most `B(ℓ)` base (the PoolManager rounds removals down, F6). Claim: while Live, the remaining
escrow `R = escrowTotal − escrowPaid − escrowReleased` satisfies `R >= B(totalShares)·K/Q96` in real
numbers. It holds at activation (`R = escrowRequired(totalShares)`). An exercise of `ℓ` lowers `R` by at
most `B(ℓ)·K/Q96` and `totalShares` by `ℓ`, so it is kept by linearity. A release leaves
`R = escrowRequired(totalShares) >= B(totalShares)·K/Q96`. Hence every later exercise is paid in full and
`R >= floorPayout(totalShares)` at all times. After a release `R` may later fall a few units below
`escrowRequired(totalShares)` because of rounding; `releasableEscrow` is then 0 and nothing is unsafe.

### 6.3 Principal of a liquidity change

The hook never computes these amounts. It reads them from the PoolManager as
`principal = callerDelta − feesAccrued` (section 7.1). They are stated here so the tests can assert them
(`src/libraries/Pool.sol` L206-237, `src/libraries/SqrtPriceMath.sol` L188-211, L234-254, L261-288).

| Operation | Where the tick is | `amount0` | `amount1` |
| --- | --- | --- | --- |
| Add `ℓ` (the caller pays, rounded up) | `tickLower <= tick < tickUpper` | `getAmount0Delta(s, sU, ℓ, true)` | `getAmount1Delta(sL, s, ℓ, true)` |
| Remove `ℓ` (the hook receives, rounded down) | `tick < tickLower` | `getAmount0Delta(sL, sU, ℓ, false)` | 0 |
| Remove `ℓ` | `tickLower <= tick < tickUpper` | `getAmount0Delta(s, sU, ℓ, false)` | `getAmount1Delta(sL, s, ℓ, false)` |
| Remove `ℓ` | `tick >= tickUpper` | 0 | `getAmount1Delta(sL, sU, ℓ, false)` |

`deposit` requires `sL < s < sU`, so adds always use the first row.

### 6.4 Exercise

For an exercise of `ℓ` shares, with `(baseDelivered, quotePrincipal)` the principal of removing `ℓ`:

```
quoteFromEscrow = mulDiv(baseDelivered, floorPriceX96, Q96)          // down
quoteOut        = quotePrincipal + quoteFromEscrow
```

Properties the tests must check:

- When the position holds only base, `quotePrincipal == 0`, `baseDelivered == maxBase(ℓ, false)` and
  `quoteOut == floorPayout(ℓ)` exactly.
- When the position holds only quote (base price at or above the top of the range), `baseDelivered == 0`,
  `quoteFromEscrow == 0` and `quoteOut == quotePrincipal`, the full-range quote amount of 6.3.
- At any pool price, `quoteOut >= floorPayout(ℓ) − (floorPriceX96 >> 96) − 2`. In real numbers `quoteOut`
  is smallest when the position holds only base, because every base token not yet bought by the range is
  replaced by quote tokens worth more than `K` each; the tolerance covers the rounding of one base unit
  and two quote units.

For the same reason `quoteOut` rises with the base price, up to that rounding. This is why a push of the
pool price downwards before an exercise costs the LP money and `minQuoteOut` exists (section 4.3).

### 6.5 Auction

For `depositEnd <= t < auctionEnd`:

```
offeredSharePips(t) = minSharePips
                    + mulDiv(maxSharePips − minSharePips, t − depositEnd, auctionEnd − depositEnd)   // down
```

The offer starts at `minSharePips` and stays below `maxSharePips` unless the two are equal. The one fill
at time `t` records `sharePips = offeredSharePips(t)`. The fee share the LPs pay is `sharePips / PIPS`,
which is at most `maxSharePips / PIPS`. This is a plain rising-offer (Dutch) auction: the first party
willing to escrow the whole target at the share offered now wins it.

### 6.6 Fees

Fees reach the hook only when the hook changes or touches the position: on `deposit`, on `withdraw` in
Deposit or Void, at activation, on `exercise` and on `settleTerm`. Each time, the PoolManager returns
the fees accrued by the whole position since the previous time, `(f0, f1)`, in both currencies.

Split, for each currency `c`, with `sharesBefore` the term's `totalShares` before the call changes it:

```
if term.activatedAt != 0:                      // exercise and settleTerm of an activated term
    toUnderwriter_c = mulDiv(f_c, term.sharePips, PIPS)     // down
    feesEarned_c += f_c
    feesPaid_c   += toUnderwriter_c
else:                                          // deposit, withdraw, the collection at activation
    toUnderwriter_c = 0
toLps_c = f_c − toUnderwriter_c
if sharesBefore != 0:
    unchecked { lpFeeGrowth_cX128 += mulDiv(toLps_c, Q128, sharesBefore) }   // down; wraps
// else: f_c == 0 (the position had no liquidity, F8), so nothing is owed and the accumulator is left
// alone. FullMath.mulDiv reverts on a zero denominator even with a zero numerator (F26), so the branch
// is required, not an optimisation.
```

`sharesBefore == 0` happens on the first deposit of every term and on a deposit after every LP withdrew
in the Deposit phase. In every other collection `sharesBefore > 0`. The `mulDiv` itself cannot overflow:
`toLps_c < 2^128` (fees arrive as `int128`), so the quotient is below `2^256` for any `sharesBefore >= 1`.

Each currency is split on its own, in kind. Nothing is converted (D11).

| Quantity | Formula | Rounds |
| --- | --- | --- |
| An LP's pending fees in `c` | `mulDiv(account.shares, lpFeeGrowth_cX128 − account.feeGrowth_cLastX128, Q128)`, the subtraction `unchecked` | down |
| The underwriter's fees in `c`, at `claim` | `feesPaid_c` | exact |

The accumulator and the subtraction wrap modulo `2^256`, as the PoolManager's fee growth does
(`src/libraries/Position.sol` L91-97). The difference is then correct as long as the true growth between
two marks of one LP is below `2^256`, which needs fewer than `2^128` fee units per unit of liquidity. With
checked arithmetic a sole LP holding 1 unit of liquidity could, by cycling donations, drive the sum to
`2^256` and make every later collection revert, including `settleTerm`.

An LP's pending fees are paid, and its marks moved to the current growth values, whenever its share count
changes (`deposit`, `withdraw`, `exercise`).

Fees that accrue between expiry and the call to `settleTerm` are split the same way. Fees collected
before activation, and all fees of a void term, belong to LPs only.

### 6.7 Settlement

| Quantity | Formula | Rounds |
| --- | --- | --- |
| LP principal in `c` (`withdraw` in Settled) | `mulDiv(settledAmount_c, account.shares, settledShares)` | down |
| Escrow returned to the underwriter | `escrowTotal − escrowPaid − escrowReleased` | exact |
| Base tokens to the underwriter at final claim | `baseBought − baseClaimedEarly[termId]` | exact |

Worked example, in real numbers, for orientation only (the tests compute exact integers themselves).
Start price 1, range 840 ticks on each side (`0.9194` to `1.0876`), liquidity `L`:

- deposit: `0.04113·L` of each token, worth `0.08226·L` quote in total;
- most base the range can hold: `0.08402·L`; floor price `0.9194`; escrow `0.07725·L`, which is 93.9% of
  the deposit value;
- an LP that exercises below the floor receives `0.07725·L`, 6.1% less than the deposit value, however
  far the price has fallen. Without the floor the same position is worth `0.06302·L` at a price 25%
  below the start, 23.4% less.

---

## 7. PoolManager call sequences

### 7.1 The one liquidity routine

Every interaction that changes PoolManager state goes through one internal routine,
`_modifyPosition(termId, liquidityDelta, payer, amount0Max, amount1Max)`.

```
hook                                               PoolManager
 │ unlock(abi.encode(args)) ───────────────────────▶ src/PoolManager.sol L104-114
 │                                                   reverts AlreadyUnlocked if already unlocked (L105)
 │ ◀──────────────── unlockCallback(data) ────────── calls back msg.sender, the hook (L110)
 │
 │ 1. modifyLiquidity(key, {tickLower, tickUpper, liquidityDelta, salt: bytes32(termId)}, "")   L145-184
 │      returns (callerDelta, feesAccrued)
 │      principal_c = callerDelta_c − feesAccrued_c      for c in {currency0, currency1}
 │
 │ 2. only if liquidityDelta > 0 (deposit): for each c with principal_c < 0, one currency at a time
 │      revert SlippageExceeded if −principal_c > amountNMax        (before any token moves)
 │      sync(c)                                                      L279-288
 │      token_c.transferFrom(payer, poolManager, −principal_c)
 │      settle()                                                     L300-302, L349-365
 │
 │ 3. for each c whose remaining delta is positive:
 │      take(c, address(hook), delta_c)                              L291-297
 │      (remaining delta_c = feesAccrued_c + max(principal_c, 0))
 │
 │ 4. return abi.encode(callerDelta, feesAccrued)
 │ ────────────────────────────────────────────────▶ requires all deltas to be zero (L112), locks (L113)
```

Notes on each step:

- Step 1. The position's owner is `msg.sender`, the hook, and the salt is the term id
  (`src/PoolManager.sol` L161, L166; key derivation in `src/libraries/Position.sol` L48-67).
  `callerDelta` is principal plus fees and is booked to the hook (L171, L183). No hook callback runs:
  the before-callbacks skip the hook's own calls (`noSelfCall`, `src/libraries/Hooks.sol` L171-175,
  L195-206), `afterModifyLiquidity` returns early for them (L217), and the hook has no liquidity flags.
- Step 2. The depositor pays the full principal, not the net delta. The fees returned in the same call
  belong to the LPs who were already in the position; netting them against the depositor's payment would
  credit fees the hook never received. `sync` must be followed by the transfer and `settle` before
  anything else touches that currency: `settle` credits the balance increase since `sync`
  (L358-360) and resets the synced currency (L361). The two currencies are therefore settled one after
  the other, and all `take` calls come after both. The pattern is the one in `test/utils/CurrencySettler.sol`
  L19-35.
- Step 3. `take` debits the hook's delta and transfers the tokens (L294-295). After it, both deltas are
  zero.
- The PoolManager only ever pays the hook. Users are paid afterwards by the hook, from its own balance,
  after its storage is updated.

### 7.2 Operations

| Operation | `unlock` | `liquidityDelta` | Payer | PoolManager calls, in order | Token moves by the hook itself |
| --- | --- | --- | --- | --- | --- |
| `beforeInitialize` | no | | | none | none |
| `openTerm` | no | | | `extsload` (read `slot0`) | none |
| `deposit` | yes | `+liquidity` | caller | `extsload`; `unlock`; `modifyLiquidity`; `sync`, `settle` for each currency owed; `take` for each currency with fees | pending fees to the caller |
| `withdraw` in Deposit or Void | yes | `−shares` | | `unlock`; `modifyLiquidity`; `take` up to twice | principal and pending fees to the caller |
| `withdraw` in Settled | no | | | none | pro-rata principal and pending fees to the caller |
| `underwrite` | yes | `0` | | `unlock`; `modifyLiquidity`; `take` for each currency with fees; `extsload` (tick) | `transferFrom(caller, hook, amount)`, before the `unlock` |
| `exercise` | yes | `−liquidity` | | `unlock`; `modifyLiquidity`; `take` up to twice | quote: `quoteOut` plus pending fees to the caller; base: pending fees to the caller |
| `releaseEscrow` | no | | | none | `releasable` quote to the underwriter |
| `claimPurchasedBase` | no | | | none | outstanding purchased base to the calling underwriter |
| `settleTerm` | only if `totalShares > 0` | `−totalShares` | | `unlock`; `modifyLiquidity`; `take` up to twice | none |
| `claim` | no | | | none | remaining escrow, undelivered purchased base and fees to the underwriter |

ERC-6909 claims are not used anywhere: the hook never calls `mint` (`src/PoolManager.sol` L322-329) or
`burn` (L332-336) and never holds a claim balance (D7).

### 7.3 Inside a swap callback

`afterSwap` runs inside the swapper's `unlock`, after the swap is applied: the PoolManager calls
`_swap` and then the hook (`src/PoolManager.sol` L206-221), and the pool's `slot0` is written before
`_swap` returns (`src/libraries/Pool.sol` L439). The hook's only PoolManager call there is the static
`extsload` behind `StateLibrary.getSlot0` (`src/libraries/StateLibrary.sol` L40-63). It does not call
`unlock`, `modifyLiquidity`, `take`, `settle`, `sync`, `mint` or `burn`, and it creates no delta. The
returned `int128` is ignored by the PoolManager because the hook has no return-delta flag
(`src/libraries/Hooks.sol` L159-168, L298-303).

### 7.4 Facts checked in the source

| # | Fact | Where |
| --- | --- | --- |
| F1 | `unlock` calls `unlockCallback` on its caller and requires every delta to be zero afterwards. | `src/PoolManager.sol` L104-114 |
| F2 | `unlock` reverts if the PoolManager is already unlocked. | `src/PoolManager.sol` L105 |
| F3 | `modifyLiquidity` uses `msg.sender` as position owner and `params.salt` as salt. | `src/PoolManager.sol` L159-168 |
| F4 | `callerDelta = principalDelta + feesAccrued`; both are returned; the delta is booked to `msg.sender`. | `src/PoolManager.sol` L171, L183 |
| F5 | No hook callback runs when the hook itself modifies liquidity. | `src/libraries/Hooks.sol` L171-175, L195-206, L217 |
| F6 | Adding liquidity rounds the caller's payment up; removing rounds the amount returned down. | `src/libraries/SqrtPriceMath.sol` L261-288 |
| F7 | Principal by tick position: only `currency0` below the range, both inside, only `currency1` at or above the upper tick. | `src/libraries/Pool.sol` L206-237 |
| F8 | Fees owed are `(feeGrowthInside − last) × liquidityBefore / 2^128`, rounded down, and are returned by every `modifyLiquidity` on the position. | `src/libraries/Position.sol` L76-102; `src/libraries/Pool.sol` L183-193 |
| F9 | A zero `liquidityDelta` on a position with zero liquidity reverts. With liquidity it collects fees and changes nothing else. | `src/libraries/Position.sol` L84-86; `src/libraries/Pool.sol` L159, L206 |
| F10 | A tick that is not a multiple of the spacing reverts when its bitmap bit is flipped, that is on the first liquidity that uses it. | `src/libraries/TickBitmap.sol` L47-75; `src/libraries/Pool.sol` L175-180 |
| F11 | Liquidity per tick is capped (`TickLiquidityOverflow`). | `src/libraries/Pool.sol` L165-173 |
| F12 | `sync` records the currency and the PoolManager's balance; `settle` credits the increase to `msg.sender` and resets the synced currency. | `src/PoolManager.sol` L279-288, L349-365 |
| F13 | `take` debits the caller's delta and transfers the tokens to `to`. | `src/PoolManager.sol` L291-297 |
| F14 | Hook address validity: at least one flag, and no return-delta flag without its action flag. `0x2040` is valid. | `src/libraries/Hooks.sol` L109-127 |
| F15 | `beforeInitialize` is called with the key before the pool is created; a pool cannot be initialised twice. | `src/PoolManager.sol` L126-134; `src/libraries/Hooks.sol` L178-182; `src/libraries/Pool.sol` L100-107 |
| F16 | `afterSwap` is called after `slot0` is updated; without the return-delta flag only the selector is checked. | `src/PoolManager.sol` L206-221; `src/libraries/Pool.sol` L439; `src/libraries/Hooks.sol` L152-154, L163 |
| F17 | A revert inside a hook callback reverts the whole call, wrapped in `CustomRevert.WrappedError(hook, selector, reason, HookCallFailed.selector)`. | `src/libraries/Hooks.sol` L137; `src/libraries/CustomRevert.sol` L83-116 |
| F18 | After a `zeroForOne` swap that stops exactly on the price of the tick its last step targeted, `slot0.tick` is that tick minus one, whether or not the tick is initialised. The step target is the next initialised tick or the edge of the bitmap word (every `256 · tickSpacing` ticks: tick 0, ±15,360, ... at spacing 60). So a swap down to `SQRT_PRICE_1_1` can leave `slot0.tick == −1` with `sqrtPriceX96 == SQRT_PRICE_1_1`, and a swap down to exactly `sL` leaves `tickLower − 1`, where the position already counts as below the range. | `src/libraries/Pool.sol` L344-359, L409-432; `src/libraries/TickBitmap.sol` L94-105 |
| F19 | With no liquidity in range a swap moves the price to its limit without exchanging tokens and without fee growth. | `src/libraries/Pool.sol` L344-437, L401-407; `src/libraries/SwapMath.sol` L63-86 |
| F20 | Donations add to fee growth of in-range liquidity and so reach the position as fees. | `src/libraries/Pool.sol` L466-480 |
| F21 | The static fee of a pool is `key.fee`; `0x800000` marks a dynamic fee and is not a valid static fee. | `src/libraries/LPFeeLibrary.sol` L15, L25, L51-56 |
| F22 | State readers used by the hook and the tests: `getSlot0`, `getPositionLiquidity`, `getPositionInfo`. | `src/libraries/StateLibrary.sol` L40-63, L230-286 |
| F23 | ERC-6909 `mint` and `burn` exist and are not used. | `src/PoolManager.sol` L322-336; `src/ERC6909Claims.sol` L13-22 |
| F24 | The unlock pattern of the official test routers (decode, act, settle negatives, take positives). | `src/test/PoolModifyLiquidityTest.sol` L59-95; `src/test/PoolSwapTest.sol` L48-116 |
| F25 | The PoolManager's fee-growth subtraction is `unchecked`: overflow is expected and wraps. | `src/libraries/Position.sol` L91-97 |
| F26 | `FullMath.mulDiv` reverts when the denominator is 0, whatever the numerator (`require(denominator > prod1)`). | `src/libraries/FullMath.sol` L28-30 |
| F27 | Anyone may initialise a pool at any price; `beforeInitialize` sees the price but this hook ignores it. With no liquidity in range the price can then be moved anywhere for gas only (F19). | `src/PoolManager.sol` L117-142 |

---

## 8. Hard limits and constants

All are compile-time constants of the hook. Nobody can change them.

| Constant | Value | Reason |
| --- | --- | --- |
| `PIPS` | `1_000_000` | Same unit as v4 fees. |
| `MAX_FEE_SHARE_PIPS` | `500_000` (50%) | The "bounded share" of the public description. An LP always keeps at least half of what its range earns, whatever the curator and the auction do. |
| `MIN_BOUNDARY_DISTANCE_TICKS` | `100` (about 1.0%) | A boundary closer than this to the current price is crossed by ordinary noise: on the floor side the cover would be an immediate sale, on the other side the position would stop earning. It also guarantees the range is "around the current price". |
| `MAX_BOUNDARY_DISTANCE_TICKS` | `2_500` (about 22% down, 28% up) | A floor further away than this is not the bounded loss the description promises. It also bounds the escrow per unit of liquidity. |
| `MIN_DEPOSIT_WINDOW` | `10 minutes` | LPs need time to see a term before the LP set is frozen. |
| `MAX_DEPOSIT_WINDOW` | `7 days` | Bounds the time a term can occupy the single slot without cover. |
| `MIN_AUCTION_WINDOW` | `10 minutes` | An auction shorter than this is not an auction: the curator could be the only underwriter able to fill. |
| `MAX_AUCTION_WINDOW` | `1 days` | During the auction LPs are locked without a floor. This bounds that time. |
| `MIN_LIVE_WINDOW` | `1 hours` | Measured from `auctionEnd` to `expiry`. A shorter term gives LPs no time to exercise. |
| `MAX_LIVE_WINDOW` | `30 days` | Bounds how long escrow and liquidity can be locked. With the two windows above, every token can leave at most 38 days after `openTerm`. |
| `MIN_FLOOR_PRICE_X96` | `2^32` | Keeps at least 32 bits of precision in the floor price, so its rounding is below one part in four billion. |

Other limits that follow from the design rather than from a constant:

- one pool per deployment, enforced by `beforeInitialize`;
- one term in progress, enforced by `openTerm`;
- escrow exactly equal to the target, enforced by the single fill in `underwrite`;
- `totalShares <= maxLiquidity`, a per-term parameter the curator sets (only `> 0` is required), enforced
  by `deposit`;
- `totalShares >= minLiquidity` at `depositEnd`, a per-term parameter the curator sets (at most
  `maxLiquidity`, 0 allowed), or the term is Void;
- withdrawals in the Deposit phase only before `withdrawEnd`, the middle of the deposit window (at least
  5 minutes before `depositEnd`, because `MIN_DEPOSIT_WINDOW` is 10 minutes);
- `curator`, the currencies, the fee and the tick spacing are immutable.

---

## 9. Invariants

Each must be checked by at least one test (section 10). "Position" means the PoolManager position
`(owner = hook, tickLower, tickUpper, salt = bytes32(termId))` of a term.

| # | Invariant |
| --- | --- |
| I1 | Shares are liquidity. Until settlement, `term.totalShares` equals the liquidity of the position as read from the PoolManager, and equals the sum of all LP `shares` of the term. After settlement the position's liquidity is 0. |
| I2 | Full funding. At activation `escrowTotal == escrowRequired(totalShares)` exactly, and `totalShares <= maxLiquidity`. While a term is Live or Expired, `escrowTotal − escrowPaid − escrowReleased >= floorPayout(totalShares)`, so the remaining escrow covers every share that could still be exercised (section 6.2). Right after a `releaseEscrow`, the remaining escrow equals `escrowRequired(totalShares)`. |
| I3 | Cash, not marks. For each currency `c`, at all times, the hook's balance of `c` is at least the sum of the hook's liabilities in `c` over every term and every actor. Liabilities, computed by the test from the hook's storage with `FullMath` and the formulas of section 6 (not with the hook's views): each LP's pending fees in every term; in a Settled term each remaining LP's principal (`mulDiv(settledAmount_c, shares, settledShares)`); for an activated term whose underwriter has not claimed, `feesPaid_c`, plus in quote `escrowTotal − escrowPaid − escrowReleased` and in base `baseBought − baseClaimedEarly[termId]`. The LP fees paid out in a term never exceed the fees credited to LPs in it (`Σ toLps_c`). No withdrawal or claim ever reverts for lack of tokens. After every party of every term has withdrawn and claimed, the hook's balance of each token is rounding dust: at most two units for each fee collection, withdrawal, exercise and claim that took place. |
| I4 | Delivery against payment. An exercise of `ℓ` shares pays exactly `quotePrincipal + mulDiv(baseDelivered, floorPriceX96, 2^96)`, where the two principal amounts are the PoolManager's amounts for removing `ℓ` at that price (section 6.3). In the same call `baseBought` grows by `baseDelivered`, `escrowPaid` by `quoteFromEscrow`, and the LP's shares fall by `ℓ`. |
| I5 | Floor bound. When the position holds only base, `quoteOut == floorPayout(ℓ)`. At any pool price `quoteOut >= floorPayout(ℓ) − (floorPriceX96 >> 96) − 2`. |
| I6 | Fee cap. In every fee collection of an activated term, `toUnderwriter_c == mulDiv(f_c, sharePips, PIPS) <= f_c·maxSharePips/PIPS <= f_c/2`. In every collection before activation and in a void term, `toUnderwriter_c == 0`. |
| I7 | Auction pricing. The fill records `offeredSharePips(t)` of section 6.5 for its block timestamp. The underwriter's fee claim in each currency is exactly `feesPaid_c`. |
| I8 | Activation. Before activation `escrowTotal == 0`. The one `underwrite` call pulls exactly `escrowRequired(totalShares)`, stores it as `escrowTotal` and activates the term in the same call, never before `depositEnd`, never at or after `auctionEnd`, never after its `deadline`. After activation `escrowTotal` never changes; `escrowRequired` may fall below it and is not compared with it. |
| I9 | Void. A void term has no underwriter and no escrow. Every LP gets back the principal of its liquidity at the price of its withdrawal plus all fees its shares earned. |
| I10 | Lock. In Auction, Live and Expired, `deposit` and `withdraw` revert; in Deposit `withdraw` reverts from `withdrawEnd`. `exercise`, `releaseEscrow` and `claimPurchasedBase` work only in Live. `underwrite` works only in Auction. `claim` works only in Settled. |
| I11 | Conservation at settlement. For each currency the LPs' principal claims sum to at most `settledAmount_c`, and the difference is less than the number of LPs. The underwriter receives exactly `escrowTotal − escrowPaid − escrowReleased` and a total of `baseBought` base across early deliveries and the final claim, and over the term `escrowPaid + escrowReleased + escrowReturned == escrowTotal`. |
| I12 | Curator. `openTerm` reverts for every other caller and for every parameter outside the limits of section 8. A term's configuration never changes after `openTerm`. The curator has no other function and no function pays the curator. |
| I13 | Swaps are untouched. `afterSwap` never reverts and returns no delta. The same swap in the hooked pool and in a pool without a hook, with the same fee, spacing, price and liquidity, returns the same `BalanceDelta`. |
| I14 | Record. `termRecord` equals the sums of the term's events: `feesEarned_c` and `feesPaid_c` equal the sums of `fees_c` and `toUnderwriter_c` over the `FeesCollected` events of the term emitted after its `TermActivated` (the collections at `deposit`, at `withdraw` in Deposit or Void, and at activation come before it and are LP-only); `escrowPaid`, `baseBought`, `sharesExercised` equal the sums over `Exercised`; `escrowReleased` equals the sum over `EscrowReleased`. `floorReached` is true exactly when the tick at activation or at the end of a swap during the live window had the position holding only base (it can be true at activation: `underwrite` has no price check). `extremeTick` is not written outside the live window. The fee fields cover activation to settlement, including fees accrued between expiry and `settleTerm` (Q12). |
| I15 | One pool. `initialize` with this hook and any other key reverts. |
| I16 | Permissions. `getHookPermissions()` has exactly `beforeInitialize` and `afterSwap` set, and no return-delta permission. |
| I17 | Both token orders. I1 to I16 hold when the base token is `currency0` and when it is `currency1`. |

---

## 10. Test plan

### 10.1 Rules

1. Build and run with `FOUNDRY_PROFILE=floorrange forge test`. Never via-IR.
2. Tests run against the real PoolManager through `test/common/HookTest.sol`. The hook is placed with
   `_deployHook("FloorRangeHook.sol:FloorRangeHook", abi.encode(manager, base, quote, fee, tickSpacing,
   curator), uint160(Hooks.BEFORE_INITIALIZE_FLAG | Hooks.AFTER_SWAP_FLAG), 1)`.
3. Both token orders: every test contract is abstract over `_baseIsCurrency0()` and is instantiated
   twice, once with base = `currency0` and once with base = `currency1` (I17).
4. Expected amounts are computed in the test with v4-core's own libraries (`TickMath`, `SqrtPriceMath`,
   `FullMath`, `StateLibrary`), not with the hook's views or `FloorMath`. A separate test checks that
   the hook's views agree with those numbers.
5. Expected ticks (`extremeTick`, the `TermActivated` tick, boundary distances in `openTerm` tests) are
   read from `StateLibrary.getSlot0` after the swap that set the price, never derived from the target
   sqrt price with `TickMath.getTickAtSqrtPrice`: a downward swap that stops on a step target leaves
   the tick one lower (F18). Expected amounts keep using the sqrt price.
6. No test may pass vacuously:
   - before asserting on a phase-dependent effect, assert the phase with `phaseOf`;
   - before asserting on a fee split, assert that the fees collected are greater than zero in the
     currency being checked;
   - revert tests expect the exact error. Errors raised inside `beforeInitialize` arrive wrapped (F17);
     expect the full wrapped encoding, not a bare `expectRevert()`;
   - constructor reverts are checked by etching the creation code at a flagged address and calling it,
     then comparing the returned revert data (the fixture's helper replaces it with a generic message);
   - fuzz tests bound their inputs so the property is reached on every run, and do not swallow reverts;
   - the stateful test's handler counts the actions that succeeded. A deterministic companion test
     replays one fixed handler sequence and asserts that every kind of action succeeds in it, so the
     handler is known to reach them, and `afterInvariant` asserts that deposits and swaps happened in
     the run.
7. Default parameters, unless a test says otherwise: fee `3000`, tick spacing `60`, start price 1
   (`SQRT_PRICE_1_1`, tick 0), range `[-840, 840]`, deposit window 1 hour, auction window 1 hour, live
   window 7 days, `minSharePips = 100_000`, `maxSharePips = 400_000`, `maxLiquidity = 1_000_000e18`,
   `underwrite` deadline `block.timestamp`.
8. Shared fixture, `test/floorrange/FloorRangeFixture.sol`: deploys the core, the hook and the pool for
   the chosen token order; funds two LPs and two underwriters (two candidates; at most one fills a term)
   and approves the hook; offers helpers to
   move the pool price to a target (a swap through the official swap router with a price limit), to
   express a move in base-price terms for either token order, to run a term up to a given phase, and to
   compute the expected amounts of section 6 independently.

### 10.2 Unit and integration tests

| Test | What it does | Invariants |
| --- | --- | --- |
| `test_permissions_matchAddressFlags` | Reads `getHookPermissions()` and the address bits. Deploying at an address with other flags reverts. | I16 |
| `test_constructor_rejectsBadArguments` | Native currency, equal currencies, fee above 1,000,000 (including `0x800000`), zero curator. Each with its own error. | I15 |
| `test_initialize_onlyTheOnePool` | The right key initialises. A different fee, a different spacing and a different currency pair each revert with the wrapped `WrongPool`. | I15 |
| `test_callbacks_onlyPoolManager` | `beforeInitialize`, `afterSwap`, `unlockCallback` revert for other callers; unimplemented callbacks revert. | I13 |
| `test_openTerm_onlyCurator` | Another caller reverts. | I12 |
| `test_openTerm_limits` | For every limit of section 8: one value exactly on the limit succeeds, one value one step outside reverts with the specific error. Misaligned and inverted ticks revert. `maxLiquidity == 0` reverts with `InvalidLiquidityCap`; `1` succeeds. `minLiquidity == maxLiquidity` succeeds, one unit more reverts with `InvalidLiquidityCap`. | I12 |
| `test_openTerm_onlyWhenPreviousTermFinished` | Reverts in Deposit, Auction, Live, Expired; succeeds after Settled and after Void. The stored config of the old term is unchanged. | I12 |
| `test_deposit_exactAmountsAndShares` | The first deposit of a term (`sharesBefore == 0`: succeeds, `lpFeeGrowth` stays 0). Two LPs deposit at two different prices inside the range. Then both withdraw in the Deposit phase and one deposits again (`sharesBefore == 0` again, after fees had accrued). Token balances fall by exactly the amounts of 6.3. Shares, `totalShares` and the position's liquidity agree. | I1 |
| `test_deposit_reverts` | Wrong phase, zero, `maxLiquidity` exceeded by one unit (and exactly reaching it succeeds), price outside the range (both sides), each amount cap exceeded by one unit. | I10 |
| `test_emptyPool_priceGrief` | Shows non-goal 15. With the position empty, a stranger swaps 1 wei with a price limit outside the range: `slot0` moves, no token changes hands, and the next `deposit` reverts with `PriceOutOfRange`; the same move before `openTerm` makes it revert with `RangeOutsideLimits`. Recovery: a contract LP (a helper in `test/floorrange/`) moves the price back and deposits in one call and holds the shares. | I12 |
| `test_withdraw_inDepositPhase` | Principal equals the removal amounts of 6.3; fees equal the LP's accrued fees; the position's liquidity falls. | I1, I9 |
| `test_withdraw_closesHalfwayThroughDepositWindow` | Withdrawing at `withdrawEnd − 1` succeeds, at `withdrawEnd` reverts with `WithdrawalsClosed` (before `NothingToClaim`); deposits stay open until `depositEnd`; a void term pays back whatever the time; `withdrawEnd` for the shortest and an odd window. | I10 |
| `test_minLiquidity_voidBelowAuctionAt` | One unit under `minLiquidity` at `depositEnd`: Void, `underwrite` reverts with `WrongPhase(Void)`; exactly `minLiquidity`: Auction and a fill. | I9 |
| `test_attack_capSquat_leavesInTimeOrStays`, `test_attack_capSquat_leftoverUnitIsVoid` | Fix round 1, money-1: a squatter fills the cap; it cannot leave in the last second, so either it stays a real LP through the auction or it leaves at `withdrawEnd − 1` and an honest LP fills the room; a one-unit leftover under `minLiquidity` is Void and frees the slot at once. | I10 |
| `test_feesBeforeActivation_goToLpsOnly` | LP A deposits, swaps happen, LP B deposits, more swaps, activation. A receives all fees of the first period and its pro-rata part of the second; the underwriter receives none of either. Exact amounts. | I6 |
| `test_auction_shareCurve` | `offeredSharePips` at the first second, at one quarter, at three quarters and at the last second of the window, and with `min == max`. | I7 |
| `test_underwrite_fillsWholeTargetAndActivates` | One fill at a chosen time. The caller's quote balance falls by exactly `escrowRequired(totalShares)` computed in the test; `underwriter`, `sharePips`, `escrowTotal`, `activatedAt`, `extremeTick` (from `getSlot0`) and the `TermActivated` event match. A second candidate's `underwrite` in the next block reverts with `WrongPhase(Live)`. Repeated with the pool price below the range: the fill succeeds (no price check) and `floorReached` is true at once. | I2, I7, I8 |
| `test_underwrite_reverts` | Before `depositEnd`, at `auctionEnd`, `deadline` one second in the past, after activation. | I8, I10 |
| `test_void_whenNobodyUnderwrites` | Nobody fills; time passes to `auctionEnd`. LPs withdraw principal and all fees. `exercise`, `underwrite`, `releaseEscrow` and `claim` revert with `WrongPhase(Void)`. | I9 |
| `test_void_whenNobodyDeposits` | The term is Void at `depositEnd` and a new term can be opened. | I12 |
| `test_lock_noJoinNoLeave` | `deposit` and `withdraw` revert in Auction, Live and Expired. | I10 |
| `test_exercise_belowFloor_exact` | The price is moved below the range. An LP exercises a part, then the rest. `baseDelivered == maxBase(ℓ, false)`, `quotePrincipal == 0`, `quoteOut == floorPayout(ℓ)`; balances of the LP and the hook, `escrowPaid`, `baseBought`, `sharesExercised`, the position's liquidity. | I1, I2, I3, I4, I5 |
| `test_exercise_insideRange_exact` | The price is inside the range, lower than at deposit. Amounts equal 6.3 and 6.4. | I4, I5 |
| `test_exercise_reverts` | Before activation, at expiry, more than the caller's shares, zero, `minQuoteOut` one unit too high. A non-LP cannot exercise. | I10 |
| `test_exercise_aboveRange_succeedsWithoutDelivery` | The price is pushed above the range in base terms. `exercise` with `minQuoteOut = floorPayout(ℓ)` succeeds: `baseDelivered == 0`, `quoteFromEscrow == 0`, `quoteOut == quotePrincipal ==` the full-range quote amount of 6.3, `escrowPaid` unchanged. | I4, I5 |
| `test_earlyExit_manufactured_andEscrowRelease` | Shows Q1. LP A (99.9% of the shares, a contract in the test) in one call pushes the base price above the range, exercises all its shares (no base delivered; the exercise pays exactly the 6.3 removal amount) and swaps back; it ends with its market-price share of both tokens minus round-trip fees. LP B (the rest) does nothing. `releasableEscrow` then equals `escrowTotal − escrowRequired(totalShares)` computed in the test; `releaseEscrow` pays exactly that to the underwriter (called by a stranger); a second call reverts with `NothingToClaim`. Then the price falls below the range and B exercises everything: B is paid exactly `floorPayout` and the call does not run short. `settleTerm` succeeds at once (Live with no shares). | I2, I3, I4 |
| `test_outsideLiquidity_dilutesUnderwriterFees` | Shows non-goal 16. The same swaps run twice from one snapshot: once with only the hook's position, once after a stranger adds liquidity directly to the pool in a narrow band around the price. `feesEarned` and `feesPaid` are lower in the second run, by the stranger's share of in-range liquidity; the floor (`escrowRequired`) is unchanged. | I6 |
| `test_exercise_pushDownIsStoppedByMinQuoteOut` | `minQuoteOut` is set from `previewExercise` with the price inside the range. A swap then pushes the price below the range. The exercise reverts with `SlippageExceeded`. With `minQuoteOut = floorPayout` it succeeds and pays exactly `floorPayout`. | I5 |
| `test_feeSplit_exact` | One underwriter, swaps in both directions so both currencies earn fees, an exercise, then settlement. `toUnderwriter_c == mulDiv(f_c, sharePips, PIPS)` per collection; the underwriter's claim equals `feesPaid_c`; LPs receive the rest within the dust bound. | I6, I7 |
| `test_settle_andClaims_exact` | Two LPs and one underwriter, one LP exercised partly and the escrow was partly released. After expiry: `settleTerm`, every `withdraw` and `claim`. Exact amounts of 6.7; `escrowPaid + escrowReleased + escrowReturned == escrowTotal`; a second `claim` and a `claim` by a stranger revert with `NothingToClaim`; hook balances end as dust within the bound of I3. | I3, I11 |
| `test_settle_earlyWhenNoSharesLeft` | Every LP exercises everything; `settleTerm` succeeds before expiry and the PoolManager is not called. | I2 |
| `test_settle_reverts` | While Live with shares left, in Deposit, in Auction, in Void, twice. | I10 |
| `test_afterSwap_recordsLowestBasePrice` | Swaps before activation and after expiry leave `extremeTick` unchanged. During Live it follows the lowest base price only. `floorReached` flips exactly when a swap ends with the position holding only base, including a swap that stops exactly on the boundary tick. | I14 |
| `test_swap_matchesPoolWithoutHook` | A second pool without a hook, same fee, spacing, price and liquidity. The same swaps, in each phase and both directions, return identical `BalanceDelta`s. | I13 |
| `test_termRecord_matchesEvents` | Records logs through a whole term with swaps in the Deposit phase, during Live and between expiry and `settleTerm`, an exercise and a release. Compares the sums of the events after `TermActivated` with `termRecord`, and asserts that `FeesCollected` events before `TermActivated` exist (with `toUnderwriter == 0`) and are not in the record. | I14 |
| `test_settle_earlyFreezesTheRecord` | Fix round 1, tests-2. Every LP exits above the range and the term is settled early; a swap below the floor before expiry leaves `extremeTick` and `floorReached` unchanged. | I14 |
| `test_lpFeeAccumulator_wrapsInEveryCollection` | Fix round 1, tests-1. Donations of about `2^126` to one unit of liquidity make the LP fee accumulator pass `2^256` inside `deposit`, `withdraw`, `underwrite`, `exercise` and `settleTerm`; the accumulators equal the model modulo `2^256`, every payout is exact, the residue is dust (section 6.6). | I3 |
| `test_secondTerm_isIndependent` | A second term with another range after the first is settled. Positions, accounts and records do not mix; claims of the first term still work. | I1, I12 |
| `test_views_agreeWithIndependentMath` | `escrowTarget`, `escrowRequired`, `releasableEscrow`, `floorPayout`, `previewExercise`, `pendingLpFees` against the test's own computation, before and after an exercise. | I2, I5 |
| `test_reentrancy_isBlocked` (stretch) | A second fixture whose quote token calls back into the hook during a transfer; the nested call reverts with `Reentrancy`. Such tokens are a non-goal; this only shows the lock works. | I3 |

### 10.3 Fuzz and stateful tests

| Test | What it does | Invariants |
| --- | --- | --- |
| `testFuzz_escrowCoversEveryExercise` | Random liquidity, random split of exercises among three LPs at random prices (the lowest price, the floor boundary, and base ticks from −3,000 to +3,000, so below, inside and above the range; fix round 1, tests-3), with `releaseEscrow` called after a random subset of them. The sum paid never exceeds the escrow, every release leaves `escrowRequired(totalShares)`, and the last exercises, at the lowest price, each pay exactly `floorPayout`. The companion `test_escrowCoversEveryExercise_largeRelease` shows a release of more than a tenth of the escrow. | I2 |
| `testFuzz_exerciseNeverBelowFloor` | Random liquidity and random pool price from far below the range to above its top. `quoteOut` respects I5 and the call never reverts with `minQuoteOut = floorPayout(ℓ) − (floorPriceX96 >> 96) − 2`. | I5 |
| `test_I5_floorBound_highPrice`, `test_I5_floorBound_lowPrice`, `testFuzz_exerciseNeverBelowFloor_highPrice`, `testFuzz_exerciseNeverBelowFloor_lowPrice` | Fix round 1, tests-5. The I5 bound and the exact only-base payout on a pool around a base price of about 4.9e8 (`floorPriceX96 >> 96` about 4.8e8) and one whose floor price is just above `MIN_FLOOR_PRICE_X96`. | I5 |
| `testFuzz_feeSplitNeverExceedsCap` | Random fill timestamp in the auction, random `minSharePips <= maxSharePips <= MAX_FEE_SHARE_PIPS`, random fee amounts. | I6, I7 |
| `invariant_fundingAndShares` | A handler performs `openTerm` (so that two or more terms coexist: earlier ones Settled or Void with unclaimed balances), deposits, swaps in both directions, donations, time jumps, fills, exercises, releases, settlement, withdrawals and claims with a small set of actors. After every call: I1, I2, I3 (the liability inequality, both currencies, all terms), I8. `afterInvariant` warps past the current term's expiry and settles it if it was activated, lets every actor withdraw and claim on every term, asserts that none of those calls reverts, and that the residue in each currency is within the dust bound of I3. | I1, I2, I3, I8 |

### 10.4 Scenario test: the comparison table

`test_scenarioTable` prints one table per token order. Run it with
`FOUNDRY_PROFILE=floorrange forge test --match-test test_scenarioTable -vv`.

Setup, identical for every ending (use `vm.snapshotState` and `vm.revertToState`):

- Pool A is the hooked pool. Pool B is a second pool with the same currencies, fee `3000`, spacing `60`
  and no hook. Both start at price 1.
- One LP deposits `1_000e18` liquidity in `[-840, 840]` through the hook. The test contract adds the same
  liquidity in the same range to pool B through the official liquidity router. This is "the same range
  without the floor".
- Auction: `minSharePips = 100_000`, `maxSharePips = 400_000`, window 1 hour. The underwriter fills the
  whole target 33 minutes (1,980 seconds) into the window: `100_000 + mulDiv(300_000, 1_980, 3_600) =
  265_000` pips exactly, a share of 26.5%.
- Every swap is made in both pools with the same parameters: exact input, a large amount, and a
  `sqrtPriceLimitX96` at the target price, so both pools follow the same price path. A swap whose limit
  equals the current price reverts (`PriceLimitAlreadyExceeded`, `src/libraries/Pool.sol` L322-338), so
  the price-moving helper does nothing when the pool is already at the target.
- Trading, all of it after activation and before expiry: ten round trips of the base price between 300
  ticks above and 300 ticks below the start, then back to the start. (In pool terms the direction is
  mirrored when base is `currency1`.)
- "25% below the start" is base price 0.75: `sqrtPriceX96 = 68613601432514898801242805944` when base is
  `currency0` (`√0.75 · 2^96`), `91484801910019865068323741258` when base is `currency1` (`√(4/3) · 2^96`).
  Below the range the pools have no liquidity, so the price moves there freely (F19).

Endings:

| Ending | Price path after the trading | What the LP does |
| --- | --- | --- |
| A | Stays at the start price, inside the range. | Nothing. Withdraws after settlement. |
| B | Falls to 0.75 and stays there. | Exercises all its shares at 0.75. |
| C1 | Falls to 0.75, then returns to the start price. | Exercises all its shares at 0.75, before the recovery. |
| C2 | Same path as C1. | Does not exercise. Withdraws after settlement. |

The third ending has two rows because the result depends on whether the LP exercised at the low. Both
are printed: an LP that exercised holds stablecoin and has left the range before the recovery.

Each ending then warps past `expiry`, calls `settleTerm`, and lets every party withdraw and claim. In
pool B the test collects fees with a zero-liquidity change and then removes the liquidity.

Columns, one row per ending. Amounts are printed in whole tokens with four decimals, percentages in basis
points with a sign. "Value" is quote tokens plus base tokens times the final pool price (the mark). The
mark is the scenario's own final price, not cash, so quote and base are printed separately next to it.

| Column | Content |
| --- | --- |
| LP with floor | quote received, base received, value at the mark, change against the value deposited |
| LP, same range, no floor | quote, base, value at the mark, change against the value deposited |
| Underwriter | escrow returned (released plus claimed), base bought, fees in quote, fees in base, result at the mark (everything received minus escrow placed), result as a share of the escrow |
| Fees earned by the range | `feesEarned0`, `feesEarned1` |
| Fees paid for the floor | `feesPaid0`, `feesPaid1`, value at the mark |
| Floor reached / floor used | `floorReached`, `baseBought`, `escrowPaid` |

Exact assertions (the table is printed after they pass):

- A and C2: the LP's principal from the hook equals the principal removed in pool B, in both currencies.
  `feesEarned_c` equals the fees pool B's position collected, in both currencies. The LP's fees equal
  `feesEarned_c − feesPaid_c` within one unit. The underwriter receives exactly the escrow it placed, no
  base, and exactly `feesPaid_c`.
  `escrowPaid == 0`, `baseBought == 0`. `floorReached` is false in A and true in C2.
- B and C1: the LP received exactly `floorPayout(1_000e18)` from the escrow, no principal in quote, and
  delivered exactly `maxBase(1_000e18, false)` base. The underwriter receives exactly `baseBought` base
  and `escrowTotal − escrowPaid` quote (nobody calls `releaseEscrow` in the scenario). `floorReached` is
  true. In ending B
  the position in pool B is removed as exactly `maxBase(1_000e18, false)` base and no quote: the LP
  without the floor holds the tokens the LP with the floor sold at the floor price.
- In every ending there is exactly one fee collection after activation (at settlement in A and C2, at
  the exercise in B and C1), so `feesPaid_c == mulDiv(feesEarned_c, 265_000, PIPS)` exactly, which is at
  most 26.5% of `feesEarned_c` with no tolerance.
- Before any of the above, the test asserts that the trading produced fees in both currencies and that
  the term was Live when the price moved.

Expected magnitudes, from a floating-point model. They are orientation for the reader and are not
asserted:

| Ending | LP with floor | LP without floor | Underwriter, share of escrow |
| --- | --- | --- | --- |
| A | +1.6% | +2.2% | +0.6% |
| B | −4.6% | −21.4% | −17.9% |
| C1 | −4.4% | +2.5% | +9.4% |
| C2 | +1.8% | +2.5% | +0.7% |

The table must be reproduced in `RESULT.md` with the exact printed numbers once the test passes.

---

## 11. Open questions that need a human decision

Each has the default the prototype uses.

| # | Question | Default in the prototype | What changes if decided otherwise |
| --- | --- | --- | --- |
| Q1 | An LP can leave a live term early, at any market price, for the cost of round-trip swap fees: in one transaction it pushes the pool price above the range, exercises (no base delivered) and pushes the price back. So "no LP may leave except by exercising at the floor price" does not hold economically. Is that acceptable? | Yes. Exercise has no price condition (D8). The escrow that no remaining share can use is released to the underwriter (`releaseEscrow`, section 5.6a), so it does not stay locked. If every LP leaves, the term can be settled at once (D19). What remains: an LP that keeps a tiny holding (even 1 unit of liquidity) keeps the term Live, so the underwriter earns almost nothing and `openTerm` reverts with `TermInProgress` until `expiry`, at most `MAX_LIVE_WINDOW` (30 days) after `auctionEnd`. A term cannot start that small on purpose: below the curator's `minLiquidity` at `depositEnd` it is Void (fix round 1, money-1), so a holding that blocks the slot was part of a term of at least `minLiquidity` when it was underwritten. | Alternatives: charge an exit (forfeit part of the exiting LP's fees to the underwriter); allow exercise only in the lower part of the range (a price condition that can be blocked, see D8); settle early when the remaining escrow falls below a threshold. Each adds a rule. |
| Q2 | Should deposits wait idle in the hook and be added to the pool once, at activation, instead of at deposit? | No. Liquidity is added at deposit (D3). | Idle balances, a reference price, leftovers when the price moves, and no fees or price exposure before activation. |
| Q3 | Full cover or void. Should a term be able to start with part of the escrow, covering part of each LP's base? | Full or void, with a liquidity cap `maxLiquidity` set by the curator at `openTerm` (added after review, abuse-5). Without the cap anyone could deposit a large amount in the last block of the deposit window, make the target unfillable, lock the other LPs without cover through the auction and void the term at almost no cost, every term. With the cap the largest target is known before anyone deposits; a large depositor can take places in the term but not make it larger. Fix round 1 (money-1): a depositor could also take every place and leave in the last second of the window, so that no other LP got in, and then activate a one-unit leftover itself for about one wei of escrow, holding the single term slot until expiry. Withdrawals in the Deposit phase now close at `withdrawEnd`, halfway through the window, so a depositor that leaves frees its room while the other half of the window is open to other LPs; and a term with fewer than `minLiquidity` units at `depositEnd` is Void. Residual risk: a depositor that keeps every place through `depositEnd` still keeps other LPs out of that term, but it is then a real LP with its whole liquidity exposed through the auction (and, if someone underwrites, through the term, paying the fee share); if nobody underwrites the term is Void and it leaves with its fees, having paid gas and price exposure for up to `MAX_DEPOSIT_WINDOW + MAX_AUCTION_WINDOW` (8 days). A first-come cap cannot tell a squatter from a large honest LP. | Partial cover needs a covered fraction in every exercise formula. |
| Q4 | Underwriters are described as stablecoin holders, but their fee share arrives in both tokens and the tokens they buy stay base tokens. Should the hook sell them for the quote token? | No. Everything is paid in kind (D11, D12). | A sale needs a swap at a pool price, which brings slippage and manipulation questions the prototype avoids. |
| Q5 | Is the `afterSwap` record worth its cost on every swap? | Yes, kept (D13). | Without it the flags are `0x2000`, `extremeTick` and `floorReached` disappear, and nothing else changes. |
| Q6 | Should the pool accept liquidity that does not come through the hook? | Yes (D14). Consequence (abuse-6): an LP can add its own liquidity directly in a narrow band around the price and take most of the swap fees there unshared, while its hooked liquidity keeps the full floor. The underwriter's income can then fall by most of its expected value, and it cannot respond once it has filled. The fee share is therefore not a price for the cover. Shown in `test_outsideLiquidity_dilutesUnderwriterFees`. | Blocking it while a term is live needs `beforeAddLiquidity` (flags change) and makes the range the pool's only liquidity; or an income for the underwriter that does not depend on the hooked position's fee flow (Q10). |
| Q7 | Should there be a grace period after expiry, or automatic exercise at settlement, for LPs that did not exercise in time? | No (D9). | Automatic exercise would have to trust the pool price at one moment. A grace period lengthens the underwriters' lock. |
| Q8 | Who may be the curator? | One address fixed at deployment. It cannot be replaced. If it stops acting, no new term opens and no funds are affected (D15). | A replaceable curator is an admin role. A permissionless one lets anyone occupy the single term slot. |
| Q9 | Are the limit values right: 50% fee share, 100 to 2,500 ticks, the three time windows? | As in section 8. | Constants only. |
| Q10 | Underwriters' income is variable, can be diluted by the insured LPs themselves (Q6), and nobody has asked underwriters whether they accept it. Should the design guarantee them a minimum? | No. The fee share is their only income. | A minimum needs LP money upfront or a claim on LP principal. |
| Q11 | Expiry is an absolute time fixed when the term opens, so a term that activates late in the auction is slightly shorter. Should it be a duration from activation? | Absolute time (D4). | One subtraction, and underwriters no longer know the exact end date when the term opens. |
| Q12 | Fees that accrue after expiry and before someone calls `settleTerm` are split like live fees. | Yes. Anyone can settle at expiry, so the amount is small. | Excluding them needs a fee collection at expiry, which nobody is obliged to trigger. |
| Q13 | Should several underwriters be able to share one term? | No (non-goal 14). One `underwrite` call escrows the whole target. Pooling is done outside the hook. | Partial fills need a rule that stops the completing party from activating a put that earlier fillers wrote for free (abuse-1, solvency-1, v4-2): for example fills that expire at an underwriter-chosen time, or activation only by fills of one block. Cancellable fills alone do not help: the LP can race the cancellation. It also brings back fill weights and pro-rata claims. |
| Q14 | `openTerm` and `deposit` read the live price, which anyone can move for free while the pool has no liquidity in range. Should the hook protect them? | No (non-goal 15). A curator or LP that needs it acts through a contract that sets the price and calls in one transaction. | A `recipient` argument on `deposit` would let a public router bundle for externally owned accounts; or `openTerm` could bound the range width instead of the distances from the live tick. |

---

## Appendix A. Decision log

Each entry: the decision, the alternatives that were rejected, and why. The rule for choosing was: the
simplest option that keeps every sentence of the public description true (Appendix B).

**D1. One pool per deployment, one term in progress, one position per term.**
The pool key is fixed at construction. Terms are numbered from 1 and each uses the PoolManager position
with salt equal to its id.
Rejected: (a) many pools per hook: storage keyed by pool id and a key check in every callback, for no
gain in a prototype. (b) One permanent position reused across terms: a new term needs a range around the
new price, and LPs of an old term who have not withdrawn would be mixed with new ones. (c) Several terms
at once: several escrows and several positions to track, and `afterSwap` would need a list.

**D2. The floor price is the price at the floor boundary of the range.**
It is the lowest base price at which the range itself trades, so "the price falls below the range" and
"the market price is below the floor price" are the same event, and the escrow is exactly "the floor
price times the tokens the range can end up holding".
Rejected: (a) a strike below the range: cheaper cover, but the loss between the range bottom and the
strike is uncovered and the bound is no longer the range's own price; one more parameter. (b) A strike
inside the range: the right would be worth exercising while the range is still trading, so ordinary
price moves would drain the position and the escrow. (c) A strike chosen freely by the curator: more
curator power for no gain in what the prototype shows.

**D3. LP shares are liquidity units, and liquidity is added to the pool at deposit.**
A deposit of `ℓ` liquidity mints `ℓ` shares. Shares are never priced, so there is no share-price
manipulation. Deposits are open only during the deposit window, which closes before the auction starts.
Rejected: holding deposits idle and adding them to the pool once, at activation. A review of a related
design recommended that, to stop pooled money being placed at a price someone else chose. Here it would
need a reference price for deposits, a rule for when the price has moved by activation (fail, which a
tiny swap could force, or place what fits and return the rest), and accounting for idle balances. The
concern is met differently: each LP places only its own money, at the current price, under its own
amount caps; the escrow is sized from liquidity that is frozen before the auction; and the right to
exercise and the fee split start once, at the same moment, for every LP.
Cost of this choice: during the auction LPs are in the pool without a floor and cannot leave. The
auction window is capped at one day for that reason (Q2).

**D4. Phases are fixed by three timestamps set when the term opens.**
Only two transitions need a call: activation (the fill that completes the escrow) and settlement.
Rejected: (a) deposits and auction at the same time: the target would move while it is being filled,
excess escrow would need refunds, and "freeze deposits at the first fill" would let a one-unit fill lock
everyone out. (b) Phase changes triggered by the curator: that would give the curator power over timing
of other people's funds. (c) Expiry as a duration from activation: see Q11.

**D5. The auction: the offered fee share rises linearly over the window; the first call that escrows the
whole target wins at the share offered then and activates the term in the same call; if nobody does by
the end of the window the term is void.** (Revised after review: abuse-1, solvency-1, v4-2.)
An underwriter fills when the offer reaches the share it requires; waiting risks that another fills
first. `underwrite` takes a `deadline` so a fill cannot be included long after it was signed.
Rejected: (a) partial final fills, completed by whoever adds the last unit (the first version of this
specification). A partial fill is a put written from the moment of the fill and unpaid until activation;
when the market falls, an LP, who is locked and wants the floor, can nudge the empty region below the
range back inside it for almost nothing (F19), complete the escrow and exercise in one transaction
against the earlier fillers. No price check can stop that without an oracle. (b) Partial fills that can
be withdrawn before activation: the LP can race the withdrawal, and withdrawals add a way to cancel
activation at the last moment. (c) One clearing share for everyone, set by the last fill: an underwriter
could fill almost everything early and add the last unit at the end to give itself the top share.
(d) Sealed bids or an order book: sorting and more state. (e) A price check at activation (the first
version refused fills when the pool price was at or beyond the floor boundary): with one filler it
protects nobody, because the filler already decides with its own view of the market, and it let anyone
block fills by moving the pool price (abuse-8).

**D6. Rounding: required amounts up, payouts down, dust stays in the hook.**
The escrow target rounds up twice and every floor payment rounds down, which is what makes "fully
funded" hold as an inequality on integers (section 6.2).
Rejected: tracking and redistributing dust: more code than the dust is worth.

**D7. The hook holds plain ERC-20 balances. It does not use ERC-6909 claims.**
The escrow is tokens the hook holds, which is the plainest form of "fully funded": a test can read it as
a token balance.
Rejected: keeping the escrow and all proceeds as ERC-6909 claims inside the PoolManager. It saves token
transfers and lets an exercise net out inside one unlock, but then every fill, refund and claim needs an
unlock, and the hook needs about nine unlock actions instead of one routine. Worth revisiting for gas,
not for a prototype.

**D8. Exercise is per LP, partial, at any time while the term is live, and at any pool price. The LP
receives the quote tokens that liquidity held plus the floor price for each base token it held.**
The amount is given in liquidity units: any part of the LP's shares, which is any amount up to its share
of the base tokens the position holds at that moment. When the removed liquidity holds no base the
exercise pays only the quote it held and succeeds. (Revised after review, abuse-2.)
Rejected: (a) exercise only when the pool price is at or beyond the floor boundary. It is the literal
reading of the description, but when the range is the pool's main liquidity the region below it is
empty, so anyone can move the price back to just inside the range for almost nothing and block an
exercise shortly before expiry. (b) Refusing an exercise that delivers no base (the first version of this
specification). It is also a price condition: anyone could push the price above the range for one block
and make an exercise near expiry revert, at the cost of round-trip swap fees, part of which return to an
attacker that is the underwriter or an LP. With no price condition at all, no pool price makes `exercise`
revert when `minQuoteOut` is at most the floor bound of section 6.4. (c) An amount in base tokens: needs
inverse liquidity maths and its own rounding rules. (d) A vote or a keeper exercising for everyone: LPs
may disagree about the market price. (e) Selling base without removing liquidity: not possible, a v4
position cannot give up one token without giving up liquidity.
Consequences: the mix of tokens removed depends on the pool price, so `exercise` takes `minQuoteOut`;
and an LP can leave early at low cost, at any market price, by creating the high price itself (Q1). The
escrow freed by such exits is released to the underwriter (`releaseEscrow`).

**D9. Nothing is exercised automatically, and the right ends at expiry.**
Rejected: exercising for LPs at settlement when the pool price is below the floor. The hook would have
to trust the pool price at one moment; pushing it below the range at that moment would force every LP
to sell at the floor price when the market is higher.

**D10. No LP may join after the deposit window. No LP may leave in the second half of the deposit
window, or during the auction or the live term except by exercising.**
Rejected: withdrawals during the auction (the target would move under a pending fill);
deposits during the live term (the escrow would no longer be full); withdrawals until the end of the
deposit window (fix round 1, money-1: a depositor could fill the cap and leave when nobody could take its
place).
Limit: since exercise has no price condition (D8), "except by exercising" includes an exercise at a price
the LP created itself, which is in effect a withdrawal for the cost of swap fees (Q1).

**D11. Fees are split in kind, per currency, each time they are collected, at the share recorded by the
one fill. Fees collected before activation and all fees of a void term belong to LPs.**
LPs use a per-share accumulator; the underwriter's part is summed in `feesPaid_c` and paid at claim.
Rejected: (a) converting the base-token fees to the quote token: needs a swap or a price. (b) Paying
underwriters only from the quote-token fees: their income would depend on the direction of trading.
(c) Collecting fees on every swap: fee amounts are not available in a swap callback without touching
the position.

**D12. Settlement is one permissionless call that removes the remaining liquidity; all claims are pulled
by their owners, pro rata, in kind.**
Rejected: (a) each LP removing its own liquidity after expiry: underwriters' fee income would wait for
every LP. (b) The hook pushing payouts: a loop over participants. (c) Selling the underwriters' base
tokens: a swap. Delivery in kind is stated in `claim` and in its event.

**D13. Callbacks: `beforeInitialize` and `afterSwap`, nothing else.**
Reasons in sections 2.2 and 2.3.
Rejected: (a) removing the range in `afterSwap` when the price crosses the floor, so the tokens are held
for the LPs: it changes liquidity inside a stranger's swap, a fault there blocks selling in a falling
market, and it is not needed because below the range the position already holds only base. (b)
`beforeAddLiquidity` to keep other liquidity out: see D14. (c) `beforeSwap`: nothing to do with a static
fee. (d) Any return-delta permission: forbidden.

**D14. Other people may add liquidity to the pool directly.**
The hook's position earns its pro-rata fees like any position; the floor arithmetic does not depend on
other liquidity.
Rejected: making the hook's range the pool's only liquidity. It would protect the fee stream that pays
for the floor from just-in-time liquidity, but it would also shut out ordinary depositors from a pool
whose problem is too few depositors (Q6).

**D15. The curator is one immutable address whose only function is `openTerm`.**
It cannot change, cancel or extend a term and no function pays it.
Rejected: (a) anyone may open a term: with one term slot, anyone could keep it occupied with terms
nobody wants. (b) A curator that can be replaced: that is an admin key.

**D16. The base token is named at construction; all direction-dependent logic goes through the table in
section 6.1.**
Rejected: requiring the base to be `currency0`: token order is decided by addresses, not by the deployer.

**D17. The two checks that read the pool price are sanity checks, not security.**
`openTerm` (boundary distances) and `deposit` (price inside the range). Each keeps a sentence of the
description literally true ("a range around the current price") and none protects a party that relies on
it alone (section 4.3). Both can be made to revert by anyone who moves the price; while the pool has no
liquidity in range that costs gas only (non-goal 15, Q14). The third check of the first version,
`underwrite` refusing a fill when the floor was already reached, was removed after review (D5 (e)).

**D18. The record is stored per term and is never an input.**
`feesEarned`, `feesPaid`, `escrowPaid`, `baseBought`, `sharesExercised` come from the hook's own calls;
`extremeTick` comes from `afterSwap`.

**D19. A live term with no shares left can be settled at once.**
It returns the escrow to the underwriter as soon as nothing is left to cover, which also softens Q1 when
every LP has left.

**D20. Escrow that no remaining share can use is released to the underwriter during the live term.**
(Added after review, abuse-4.) Anyone may call `releaseEscrow`; it pays the excess of the remaining escrow
over `escrowRequired(totalShares)` to the underwriter. With one underwriter this needs no accumulator.
Section 6.2 shows the escrow still covers every later exercise.
Rejected: (a) nothing (the first version): exits at a self-made price (Q1) left the whole escrow locked
until expiry behind one tiny holding. (b) Settling early below a threshold of remaining shares: one more
parameter, and the holdout would still decide when the term ends.

---

## Appendix B. The public description, sentence by sentence

| Sentence of the public description | Where the prototype makes it true | Tests |
| --- | --- | --- |
| The hook lets an LP pay for a price floor under a v4 position out of the swap fees that position earns. | The only payment to underwriters is the fee share of 6.6. No function takes a premium. | `test_feeSplit_exact` |
| An LP deposits into a range around the current price, held by the hook. | `deposit` requires the price inside the range; the position's owner is the hook. | `test_deposit_exactAmountsAndShares`, `test_deposit_reverts` |
| Underwriters place stablecoin in escrow equal to the floor price times the tokens the range can end up holding. | `escrowTarget`, 6.2. One underwriter per term (non-goal 14). | `test_underwrite_fillsWholeTargetAndActivates` |
| They are paid from a bounded share of the range's swap fees, at a price set by auction. | 6.5, 6.6, `MAX_FEE_SHARE_PIPS`. | `test_auction_shareCurve`, `testFuzz_feeSplitNeverExceedsCap` |
| If the price falls below the range before expiry, the LP can hand over the tokens and receive the floor price for each one from the escrow, in the same transaction. | `exercise`. | `test_exercise_belowFloor_exact` |
| If it does not, the escrow returns to the underwriters together with the fees they earned. | `settleTerm`, `claim`. | `test_settle_andClaims_exact`, scenario ending A |
| The floor is fully funded from the start and is paid in stablecoin. | Activation only at the full target; I2, I3. | `invariant_fundingAndShares`, `testFuzz_escrowCoversEveryExercise` |
| No price oracle, no margin, no liquidation: exercise is delivery of tokens against payment, and the LP only exercises when the market price is lower. | No price input to any payout except the position's own composition; I4. The hook does not stop an LP from exercising at a loss. | `test_exercise_insideRange_exact` |
| The LP's loss for the term is bounded at a known level for the covered amount, and its cost is a known share of fees. | `floorPayout` is fixed when the term opens; the share is fixed at activation and capped when the term opens; I5, I6. | `testFuzz_exerciseNeverBelowFloor`, scenario ending B |
| Stablecoin holders are paid by traders to stand ready to buy lower. | Underwriters' income is swap fees; what they buy, they buy at the floor price. | scenario endings A, B |
| A curator opens each term inside hard limits fixed in the hook and can never touch funds. | `openTerm`, section 8, I12. | `test_openTerm_limits`, `test_openTerm_onlyCurator` |
| The hook records every term on chain: fees earned, fees paid for the floor, and whether the floor was used. | `termRecord`, I14. | `test_termRecord_matchesEvents`, `test_afterSwap_recordsLowestBasePrice` |
| No claim of higher returns: the LP gives up part of its fees in exchange for a bounded loss. | The scenario table shows the LP with the floor ending below the same range without it whenever the floor is not used. | scenario endings A, C2 |

Known weak points that the prototype shows instead of hiding:

- The escrow is idle and about as large as the position (section 6.7).
- Cover ends at expiry and needs the LP to act in time; after exercising, the LP holds stablecoin and is
  out of the range (scenario ending C1).
- Underwriters receive tokens, not a stablecoin payout, when the floor is used (Q4), and their income is
  not guaranteed (Q10).
- The insured LPs can dilute the underwriter's fee income with liquidity added outside the hook (Q6,
  `test_outsideLiquidity_dilutesUnderwriterFees`).
- An LP can leave a live term at any market price for round-trip swap fees, and a tiny holding keeps the
  term, and the single term slot, occupied until expiry (Q1, `test_earlyExit_manufactured_andEscrowRelease`).
- While the pool has no liquidity in range anyone can make `openTerm` and `deposit` revert for gas only
  (non-goal 15, `test_emptyPool_priceGrief`).
- A depositor can take every place of a term (`maxLiquidity`) and keep it through `depositEnd`, at the
  cost of price exposure on that liquidity; it can no longer leave when nobody can take its place, and a
  leftover below `minLiquidity` is Void (Q3, `test_attack_capSquat_*`).
- One underwriter per term (non-goal 14).

---

## Review dispositions

Three reviews (solvency and accounting; v4 mechanics; abuse and griefing) reported 20 findings against the
first version of this specification. Each was checked against v4-core at `59d3ecf5` before deciding.
Decisions: accepted (the specification was changed as suggested or equivalently), partly accepted (part
of the finding changed the specification, the rest is recorded as a known limit), rejected.

| Finding | Decision | Reason and change |
| --- | --- | --- |
| abuse-1 | Accepted | Confirmed: a partial fill was final, activation was left to whoever completed the escrow, and the only guard read the pool price, which can be moved from below the range back inside it for almost nothing (F19, `src/libraries/Pool.sol` L344-437). Narrowed the scope: one `underwrite` call escrows the whole target and activates the term (non-goal 14, D5, 5.6, Q13). `underwrite` takes a `deadline`. `feeWeight`, partial fills, clipping and pro-rata underwriter claims are gone. 4.3, I8 and I14 no longer suggest that a price check protects the underwriter. |
| solvency-1 | Accepted | Same issue as abuse-1; resolved by the reviewer's option (b), one fill covers the whole target. |
| v4-2 | Accepted | Same issue as abuse-1. The reviewer's options (a) and (b), withdrawable or expiring fills, were not taken: a locked LP can race a withdrawal or an expiry, as abuse-1 notes, and both keep fill weights. Option (b) of solvency-1 is simpler. |
| abuse-8 | Accepted | The cost statement was wrong: before activation the swap fees go to LPs, so a dominant LP blocks fills almost for free. With a single filler the `FloorAlreadyReached` check protects nobody, so it is removed (D5 (e), D17). `underwrite` reads no price. |
| abuse-2 | Accepted | Confirmed: `NothingToDeliver` was a price condition that a push above the range could trigger before `minQuoteOut` is checked. Removed. When the tick is at or above the top of the range the removal holds only quote (`src/libraries/Pool.sol` L206-237, F7), so `baseDelivered == 0`, `quoteFromEscrow == 0` and no escrow moves. D8, 5.7, 4.3 and the tests changed; `test_exercise_aboveRange_succeedsWithoutDelivery` added. Rejecting fee 0 is no longer needed. |
| abuse-3 | Partly accepted | Confirmed (F19; anyone may initialise at any price, F27). Recorded in 4.3, 5.3, 5.4, D17, Q14 and narrowed as non-goal 15, with `test_emptyPool_priceGrief`. Not taken: bounding the range width instead of the distances from the live tick would drop the check that the range is around the current price; a `recipient` argument on `deposit` adds a router path to a prototype. A curator or LP that needs atomicity uses a contract account; `openTerm` does not use `unlock` and `deposit` uses its own `unlock`, so both can follow a swap in one transaction (`src/PoolManager.sol` L104-114). |
| v4-3 | Partly accepted | Same as abuse-3; the test and the 4.3 wording the reviewer asked for are added. |
| abuse-4 | Partly accepted | Confirmed: with no price condition on `exercise` (abuse-2) an LP can create the exit price itself, and a tiny holding kept the whole escrow locked. Added `releaseEscrow` (5.6a, D20): the excess of the remaining escrow over `escrowRequired(totalShares)` goes to the underwriter during the live term; section 6.2 proves the escrow still covers every later exercise. With one underwriter this needs no accumulator. Q1, D8 and D10 now say the exit can be manufactured at any price. Kept as a documented weak point: a tiny holding keeps the term slot until expiry (at most `MAX_LIVE_WINDOW`); no exit fee was added. Test `test_earlyExit_manufactured_andEscrowRelease`. |
| abuse-5 | Accepted | Added `maxLiquidity` to `TermParams` (checked `> 0` in `openTerm`, enforced in `deposit` with `LiquidityCapExceeded`), Q3 rewritten, tests added. |
| abuse-6 | Partly accepted | Confirmed: other liquidity in the pool takes its pro-rata fees (D14), including the insured LP's own. Recorded in Q6, Q10, non-goal 16 and the known weak points, with `test_outsideLiquidity_dilutesUnderwriterFees`. No mechanism change: blocking outside liquidity needs `beforeAddLiquidity` and reverses D14, and a guaranteed income is Q10; both are owner decisions. |
| abuse-7 | Accepted | Confirmed: `FullMath.mulDiv` reverts on a zero denominator even with a zero numerator (`src/libraries/FullMath.sol` L28-30, F26). 6.6 now skips the accumulator update when `sharesBefore == 0`; the first-deposit and redeposit-after-full-withdrawal cases are in `test_deposit_exactAmountsAndShares`. |
| v4-1 | Accepted | Same as abuse-7. The guard is on `sharesBefore != 0` rather than `toLps_c != 0`, because `sharesBefore == 0` is the case that reverts. |
| solvency-4 | Accepted | Part (1) as abuse-7. Part (2): the accumulator and the mark difference are now `unchecked` and wrap, as the PoolManager's own fee growth (`src/libraries/Position.sol` L91-97, F25); 5.12 and 6.6. The single `mulDiv` per collection cannot overflow because collected fees are below `2^128`. |
| abuse-9 | Accepted | Confirmed: `totalShares` falls with every exercise. `escrowTotal` is the target stored at activation; `escrowTarget` returns it once activated; the shrinking amount is the new view `escrowRequired`; I2 and I8 rewritten. |
| solvency-3 | Accepted | Same as abuse-9. |
| solvency-2 | Partly accepted | I3 is now a liability inequality per currency over every term and actor, computed by the test from storage with `FullMath`, plus a bound on LP fee payouts. The handler opens further terms and donates, and `afterInvariant` drains every term and asserts no call reverts and the residue is dust. Not taken: the ghost identity "balance == received − paid". The hook's inflows from the PoolManager (`take`) are visible to a handler only as the hook's own balance change, so the identity would restate the balance; the inequality and the full drain test the same property. |
| solvency-5 | Accepted | Option (a): the record equals the sums of the term's `FeesCollected` events emitted after its `TermActivated`; the pre-activation collections (at `deposit`, `withdraw` and activation) come before that event and are LP-only. I14 and `test_termRecord_matchesEvents` rewritten; the test now trades before activation and after expiry. |
| v4-5 | Accepted | I14 now says only `extremeTick` is limited to the live window and the fee fields run from activation to settlement, including fees accrued after expiry (`src/libraries/Position.sol` L91-97 keeps accruing until the hook removes the position). |
| solvency-6 | Accepted | Resolved by the single fill: the scenario fill is at 1,980 seconds, which records exactly 265,000 pips (`100_000 + 300_000 · 1_980 / 3_600`), and the test asserts the exact identity `feesPaid_c == mulDiv(feesEarned_c, 265_000, PIPS)`, which is at most 26.5% with no tolerance. |
| v4-4 | Accepted | Confirmed: the decrement to `tickNext − 1` happens whenever a `zeroForOne` step ends on its target, initialised or not (`src/libraries/Pool.sol` L409-432), and the target can be a bitmap word edge, which includes tick 0 at spacing 60 (`src/libraries/TickBitmap.sol` L103-105). F18 corrected; rule 10.1.5 makes tests read expected ticks from `getSlot0`. The hook is not affected: `deposit` compares sqrt prices, and its tick-based record (`extremeTick`, `floorReached`) uses `slot0.tick` exactly as the PoolManager does when it decides which tokens a position holds (`src/libraries/Pool.sol` L206-237). |

No finding was rejected outright.

### Fix round 1

A review of the implementation reported one mechanism finding and six test-adequacy findings.

| Finding | Decision | Reason and change |
| --- | --- | --- |
| money-1 | Accepted | Confirmed against the code: with withdrawals open until `depositEnd` and no minimum size, a depositor could fill `maxLiquidity`, leave in the last second and activate a one-unit leftover for about one wei, holding the term slot until expiry. Added `withdrawEnd` (withdrawals in the Deposit phase close halfway through the window; error `WithdrawalsClosed`) and `minLiquidity` in `TermParams` (a term below it at `depositEnd` is Void; `InvalidLiquidityCap` when above `maxLiquidity`). `TermOpened` carries both. Sections 3.3, 4.1, 4.2, 5.3, 5.5, 5.11, 8, I10, Q1, Q3 updated; residual risk in Q3. Tests `test_attack_capSquat_leavesInTimeOrStays`, `test_attack_capSquat_leftoverUnitIsVoid`, `test_withdraw_closesHalfwayThroughDepositWindow`, `test_minLiquidity_voidBelowAuctionAt`. |
| tests-1 | Accepted | No test drove the LP fee accumulator past `2^256`. `test_lpFeeAccumulator_wrapsInEveryCollection` donates about `2^126` per collection to one unit of liquidity and makes the accumulator wrap inside `deposit`, `withdraw`, `underwrite`, `exercise` and `settleTerm`, asserting the model value modulo `2^256`, exact payouts and a dust-only residue. With either `unchecked` block removed the test fails. |
| tests-2 | Accepted | `test_settle_earlyFreezesTheRecord`: after every LP exits above the range and the term is settled early, a swap below the floor before expiry changes neither `extremeTick` nor `floorReached`. |
| tests-3 | Accepted | `testFuzz_escrowCoversEveryExercise` now exercises at prices below, inside and above the range, so releases free real amounts, and ends with full exercises at the lowest price that must pay `floorPayout` exactly; `test_escrowCoversEveryExercise_largeRelease` shows fixed seeds that release more than a tenth of the escrow. |
| tests-4 | Accepted | The tautology in `test_attack_lpDumpsThenExercises_costsTheAttacker` is replaced by A's shares and the position's liquidity, and by A's settled principal plus fees in each token against the no-attack baseline. |
| tests-5 | Accepted | `test_I5_floorBound_highPrice` / `_lowPrice` and two fuzz tests run I5 on a pool around a base price of about 4.9e8 (`floorPriceX96 >> 96` about 4.8e8) and one with the floor price just above `MIN_FLOOR_PRICE_X96`, both token orders. |
| tests-6 | Accepted | `test_I14_record` asserts `extremeTick == 0` and `floorReached == false` right after the swap before activation. |
