# RangeCall: design and evidence

**A stock holder's sell range earns a call premium. A fixed share of the inventory is held out of the
pool for the buyer, so even after public swaps sweep the range and knock it out, the buyer can still
take that share physically at the strike until expiry. The swept part settles in cash. No oracle.**

How it works, in one pass. A curator opens a series: a v4 sell range above the price, an auction
window, a reserve and an expiry. LPs deposit base into the range. Each deposit also pulls `floorBps`
of its range base into an escrow, which the hook holds as PoolManager claims outside the pool. A Dutch
auction sells one transferable right to the whole lot. The range then keeps trading. At any time
before expiry the holder may:

- **exercise live**: buy the range's remaining base plus the escrow at `K1`, and receive the cash claim
  on what swaps already bought;
- **after a knock-out** (a swap filled the range, and the hook removed it inside that swap and set
  aside the capped claim): buy the escrow at `K1` and receive the funded claim. Alternatively it can
  call `claim()`, which takes the cash and gives the escrow to the LPs.

At expiry an unexercised live right lapses, and anything left goes to the LPs. After a knock-out,
expiry ends only the right to buy the escrow: the escrow then goes to the LPs (`redeem` releases it),
while `claim()` has no deadline and the funded cash stays the holder's. In the test fixture a
1,000-base lot at `floorBps = 2500` escrows 250 base, 20% of the 1,250 deposited. Normative rules:
[SPEC §0](rangecall/SPEC.md#0-revision-3-the-escrowed-floor).

The firm part is only the escrow, and only until expiry. The range part is a best-effort amount that
swaps can reduce to zero.

## 1. Theme fit and what we know about judging

| Statement | Source class |
| --- | --- |
| The UHI11 theme is *Active Management and Curation*. | **Official, public.** [atrium.academy/sponsors](https://atrium.academy/sponsors), read 2026-12-04. (An earlier version of this file used a different title; that was wrong.) |
| The theme's example hook families: curator-controlled vaults or token-gated modules; curated LP networks; auto-rebalancing from off-chain signals; performance fees, backtesting and strategy migration; reputation-weighted curation. Each 2026 hookathon offers "specific prize pools focused on the best idea meeting the theme criteria"; partner prizes also exist. | **Official, public.** [2025 wrapped post](https://blog.atrium.academy/uniswap-hook-incubator-2025-wrapped) |
| Hookathon 2026-11-16 to 2026-12-03; Demo Day 2026-12-11. | **Official, public** (sponsors page FAQ). |
| Investors from crypto-native funds (the page names Variant Fund, a16z, Dragonfly Capital and USV) judge Demo Day; the page also calls the panel "investors & researchers". This is stated for the whole programme; no UHI11 judge is named. | **Official, public.** [atrium.academy/uniswap](https://atrium.academy/uniswap) |
| Weights: Original Idea 30%, Unique Execution 25%, Impact 20%, Functionality 15%, Presentation Pitch 10%. | **Official, by email** (Atrium, 2026-12-01), and **seen on Atrium's own slide** on 2026-12-04: the UHI10 Workshop 9 recording (course material, unlisted) shows a "Scored Evaluation" slide at about 36:57 with these five weights. It glosses them as novelty of the concept, distinctiveness of the build, potential value to users and the ecosystem, how well the hook works as outlined, and clarity of the video. That session is UHI10's. Not on any public page we found. |
| Each criterion is scored 0–5. | **Official, behind the course login**, per a team note of a course page read 2026-10-15 and not re-read (the page asked for a sign-in on 2026-12-04). The same UHI10 slide says each category is scored 0 to 5 and then weighted. |
| Final submission is due 2026-12-04 15:59 Asia/Taipei. | **Not publicly verified.** Our source record ([rules.json](../research/judging-refresh/rules.json)) takes the time from the team's task text and cites no email; no public page we checked states it. The public page says only "Thursday December 3". |
| Gates: public repo; a video of at most 5 minutes; no AI voice; a valid v4 hook; code written during the hookathon, with fork start and end commits stated; a partner-integration statement in the README; original work; tests or a front end. No deployment is required. | **Official, behind the course login**, read 2026-10-15 and not re-read. The UHI10 Workshop 9 recording shows the same gates on a "Binary Qualifications" slide at about 28:51 (re-watched 2026-12-04): miss one and the project is not judged. It lists no deployment requirement. |
| Atrium's UHI11 theme workshop lists four ideas with no match among the 759 earlier submissions: signed-intent rebalancing; curator permissions bounded by the hook; an on-chain curator track record; strategy version migration. Its three takeaways: generic auto-rebalancers are over-built; aim for real curator and ALM integrations; the win condition is automation paired with accountability (verifiable curator performance and LP exit rights). | **Official, course material** (workshop slides, seen 2026-12-04; the team's caption notes of 2026-11-13 say the same). Not public. |
| First-pass scoring counts a known problem with a new mechanism as fairly original. Theme-track entries take most prizes. | **Team inference** from workshop captions. |
| Asset-specific entries may win less often: 3 of 25 "Tokenized Stocks" rows (12.0%) have a prize, against 22.5% expected. The gap is within chance (one-sided p = 0.15), so this is not established. | **Team inference** from a count on the public directory. [Scan](../research/judging-refresh/directory-scan.json) · [Rules](../research/judging-refresh/rules.json) |

**Fit, in our reading (team inference).** RangeCall is a curator-controlled LP product. One curator per
hook opens each series within hard limits:

- strike and width (480–960 ticks);
- reserve (10–200 bp);
- auction schedule;
- term (at most 7 days);
- size cap.

The floor share is fixed when the curator's hook is deployed. Many LPs pool into one series and share
the premium, the fees and the result pro rata. The curator takes no fee and cannot move funds. Its
record (opened, sold, exercised, knocked out, lapsed, cumulative premium and result against a plain
LP) is not stored on chain any more: removing it freed the bytes for the floor. The record can be
rebuilt from the hook's events, and the test fixture's `_tally` does so and checks it against the
per-series receipts. This is closest to the theme's "curator-controlled vault" family.

Against the workshop's list (team inference):

- **Bounded curator permissions: yes, in its own domain.** The curator chooses option terms inside
  limits the hook enforces and cannot move funds. The workshop's examples are rebalancing limits (tick
  shift, share moved per epoch, approved pools), which RangeCall does not have.
- **On-chain curator track record: yes, since 2026-12-04, in a separate contract.** `RangeCallRecord`
  derives the record from the hook's own storage; anyone can update it and nobody can report to it. It
  was added after the hookathon window, so it is not part of the judged code. It holds outcome counts,
  premiums, claims and the LPs' result against a plain range. It has no drawdown figure and ranks
  nobody; one contract serves any number of hooks, so their records can be compared. It is evidence of
  what happened, not of skill: a curator who is its own LP and bidder can manufacture counts and
  premiums for gas and fees, and the result against a plain range is an estimate at the closing spot
  price, which the sender of the closing swap can move. The premium, claim, strike and base sums do
  not depend on a price. An independent review found no code defect and asked for these caveats.
- **LP exit rights: partly.** LPs withdraw freely until 30 minutes before the auction. After a sale
  they wait for the series to end, at most 7 days.
- **Not addressed:** signed intents, strategy migration, an integration with an existing curator or
  ALM, and automation. RangeCall is not an auto-rebalancer.

## 2. What is new against prior art

A range above the price is already an implicit covered call. We do not claim that idea. What we claim
is the mechanism around it.

| Prior work | Source checked | What it already does | What RangeCall does that it does not |
| --- | --- | --- | --- |
| Lambert (2021); Panoptic whitepaper | [arXiv 2204.14232](https://arxiv.org/abs/2204.14232) · [Lambert](https://lambert-guillaume.medium.com/uniswap-v3-lp-tokens-as-perpetual-put-and-call-options-5b66219db827) | Shows that a single-sided range behaves like a covered call: exactly at one tick, and approximately when wider. No expiry, and assignment is reversible. (Lambert's post could not be re-opened on 2026-12-04; Primitive RMM-01 is a related CFMM whose LP position replicates an expiring covered call.) | Sells that call explicitly for an auctioned upfront premium, with an expiry. Assignment at the cap is made final by the latch. |
| Panoptic V1 and V2 (V2 on v4) | [V1 roles](https://github.com/panoptic-labs/panoptic-v1-core/blob/df4dc38dee4fe29fd889cffaa8097dccc561e572/README.md#L61-L88) · [V2 v4 liquidity](https://github.com/panoptic-labs/panoptic-v2-core/blob/7db40a3ce3a4f7b2099ed5c9474c3eec3c8388bd/contracts/SemiFungiblePositionManagerV4.sol#L1067-L1075) | Shorts add range liquidity and longs remove it. Streaming premia. Perpetual, with force exercise. | The range stays in the pool after the sale. Fixed expiry, upfront premium, and physical delivery at `K1`. |
| Stryke CLAMM V2 | [Option market](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/DopexV2OptionMarketV2.sol#L260-L473) · [Handler](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/handlers/UniswapV3SingleTickLiquidityHandlerV2.sol#L697-L835) | Expiring American options over concentrated liquidity, with an upfront premium and partial exercise. Purchase withdraws the allocated liquidity. | The liquidity keeps serving swaps after the sale, and those swaps set the deliverable amount. |
| OpSwap (UHI6, Uniswap prize) | [Purchase path](https://github.com/lababidi/op-hook/blob/dadbdcf58c0eb353624fe3f75fa78af135bd7cae/packages/foundry/contracts/OpHook.sol#L248-L266) | A WETH vault, plus collateralised American option ERC-20s minted for cash inside a v4 swap. No link to a live tick range. | One right bound to one live LP range, delivering what is left in it. |
| Lumis (UHI1, Brevis prize) | [ivanvolov/v4-options](https://github.com/ivanvolov/v4-options) | Synthetic options built from an LP position plus Morpho borrowing and oSQTH. | No borrowing and no synthetic leg. The option is a right on the LP's own base. |
| Options Hook (UHI3, tagged "Tokenized Stocks", no prize) | [saguillo2000/OptionsHook](https://github.com/saguillo2000/OptionsHook) | A P2P place, book and execute options workflow. Its directory entry calls it a proof of concept. | Tied to an LP range; auctioned; latches inside swaps. |
| Voltaire (UHI8, Uniswap prize); Paradox Fi (UHI8, Uniswap prize) | [Directory](https://github.com/AtriumAcademy/UHI-Hook-Data/blob/9c2faeb267778f07de8430ea0ca98b29134df630/hook_directory.md#L33628-L33648) | European options through swaps; a fixed and floating split of future LP fees. | A premium paid upfront by a buyer, for a right over inventory. |
| Cally | [outdoteth/cally](https://github.com/outdoteth/cally) | Covered calls on any ERC-721 or ERC-20. Its Dutch auction keeps the premium fixed and lowers the strike. Exercise conveys the vaulted asset. | A call written on an LP NFT would deliver the whole position and could not close it at the cap inside a swap. RangeCall delivers the remaining base at `K1` plus cash for the part already sold. |
| Call Hook (Robinhood Chain testnet, deployed with a mock tAAPL/tUSDG pool) | [callhook.xyz](https://callhook.xyz/) (docs section, `config.json`, `snapshot.json`), re-checked 2026-12-04 | Covered calls on stock tokens (the site names AAPL and NVDA). The call is written on one LP position with the strike inside its range, and the right is transferable. The LP keeps its v4 NFT, which keeps serving swaps; the writer sets a fixed USDG premium. The buyer escrows the premium and LP withdrawals lock until expiry. It is settled only after expiry, in USDG, out of the withdrawn position at the pool price when it is unwound, capped at the range top, with no oracle. It uses return-delta permissions. | An auction instead of a fixed ask. Physical delivery of the remaining stock at `K1` at any time before expiry. The latch funds the capped claim inside the crossing swap, so a later reversal cannot erase it. Permissions `0x2040` with no return delta. The escrowed floor. |
| Hedgehood (Robinhood Chain mainnet) | [Options](https://docs.hedgehood.io/options) · [Earn Upfront](https://docs.hedgehood.io/earn-upfront) · [Funds](https://docs.hedgehood.io/stock-yield-funds), re-checked 2026-12-04 | Options for agents: a desk signs RFQ quotes, settled in USDG at the 16:00 New York Chainlink price within a band. Earn Upfront: users write fully collateralised calls and puts that market makers buy in a 4-second auction; the longs are ERC-6909; European; its physical series allow delivery at the strike within a day after expiry. Also covered-call funds. | No oracle and no desk or market makers. Hedgehood's physical delivery is from a fixed escrow in a one-day window after a European expiry; RangeCall delivers what a live Uniswap range still holds, at `K1`, at any time before expiry. |
| OpStock (Robinhood Chain, per its site as archived 2026-09-19; the site was offline on 2026-12-04) | [Archive capture](http://web.archive.org/web/20260919093128/https://www.opstock.finance/) | Covered calls on stock tokens: the writer locks stock as collateral, is paid a USDG premium upfront and sells at the strike if the buyer exercises at expiry. Prices come from Chainlink feeds. The locked shares are not in a pool (our inference: they earn no swap fees). | The inventory keeps trading in v4 and earning fees, with no oracle. OpStock does give a fixed share count, which RangeCall gives only for the escrowed floor. |
| RangeCover (UHI10) | [SidharthK2/rangecover](https://github.com/SidharthK2/rangecover) | An underwriter escrows a fixed cash payout and the LP prepays a premium. `afterSwap` accumulates a time-weighted tick that triggers the payout outside the range. It does not touch LP positions. | Closest to FloorRange, our backup (§7), and previously uncited. RangeCall escrows base for a buyer, not cash for an LP. |
| BackStop (UHI9, Uniswap prize) | [Removal logic](https://github.com/youssef-jeddi/backStop/blob/77c0120047a08790def43d31ec8c6c9da56b62cb/contracts/src/BackstopHook.sol#L194-L223) | An impermanent-loss insurance market with reserve payouts above a threshold and a volatility-based swap premium. | Not an LP-insurance product. (Relevant to FloorRange.) |

Off Uniswap, options on tokenised stocks are offered by OKX (Simple Options: European, buyers
cash-settled, sellers deliver the pledged stock) and were announced by PowerTrade for xStocks in July
2025. Ribbon's Theta Vaults are an earlier precedent for selling covered-call premium by auction,
without an LP range. Other stock-token option products on Robinhood Chain whose pages we could read
(PIP, Novation, TENOR) are oracle- or quote-priced, and none uses a Uniswap range.

**What we claim is new.** We found no prior work that combines these four parts:

1. An **auctioned right** over a v4 range that **keeps trading** after the sale. Call Hook already
   sells a transferable, expiring call on such a range, at a fixed premium the writer sets. Auctioned,
   transferable, expiring options without a live range already exist (Hedgehood Earn Upfront, Ribbon).
2. **Inventory-tracked physical delivery.** The holder buys whatever base the range still holds, at
   `K1`, and gets cash for the part swaps already bought.
3. A **cap latch inside the crossing swap**. `afterSwap` removes the position and funds the capped
   claim, with no return delta, so the swapper's amounts are unchanged. Removing crossed liquidity in
   `afterSwap` is the known v4 limit-order pattern (Uniswap's LimitOrder example, OpenZeppelin's
   LimitOrderHook); what is new is that the removal funds an option holder's capped claim.
4. An **escrowed floor that survives the latch** and stays deliverable at `K1` until expiry.

Our directory scan was by keyword. It covered 759 rows and was not exhaustive. Robinhood Chain
products were checked from their public pages and docs on 2026-12-04 (OpStock from its 2026-09-19
archive), not from contract source.

## 3. The floor, in rules

The full rules are in [SPEC §0](rangecall/SPEC.md#0-revision-3-the-escrowed-floor). In short:

- `floorBps` is a constructor immutable of at most 10,000. Each deposit pulls
  `ceil(baseIn × floorBps / 10,000)` more base and holds it as claims (`escrow`). A withdrawal returns
  its pro-rata share of the escrow, and the last LP takes the remainder.
- The auction prices the floor in: the reserve uses `notional + strikeQuote(escrow)`, and the start
  price is capped at `capQuote(base0 + escrow)`. The minimum lot and the sale amounts stay range-only.
- A **live exercise** computes the claim from the range only, then adds the escrow to the deliverable
  base.
- A **latched exercise** needs status `KnockedOut`, escrow ≠ 0, an unpaid claim and `now < expiry`.
  It buys `min(baseToBuy, escrow)` at `K1` and pays `claimFunded`. Any part of the floor it does not
  buy goes to the LPs. The status stays `KnockedOut` and the hook emits `FloorSettled(id, bought, toLps)`.
- `claim()` takes the cash and gives the floor up to the LPs. `redeem()` reverts with `FloorPending`
  while the floor is pending before expiry. At or after expiry it releases the floor to the LPs first.
- Void, unsold and lapsed series return the floor to the LPs. At `floorBps = 0` the hook behaves as
  before, apart from gas.

## 4. Evidence

### Tests, invariants, size

| Item | Result |
| --- | --- |
| RangeCall suite | 464 tests in 60 suites, all passing (`FOUNDRY_PROFILE=rangecall forge test`). Against the 338 tests in 48 suites before the floor ([RESULT](rangecall/RESULT.md)), the new tests are 74 floor tests (8 of them the token-pause cases and 10 the curator-record cases), 14 floor smoke tests, 18 lens floor tests, 12 floor invariant tests, 6 capacity floor tests and 2 lens-receipt equivalence tests, half of each in each token order. |
| Whole repository | 713 tests in 97 suites (`forge test --offline --fuzz-seed 1203`, the CI seed). |
| Floor invariants | F1–F7 (custody, conservation, delivery bound, the headline F4, `FloorPending`, exact deposit and withdraw amounts, no escrow once every LP leaves). They are checked after every call of a stateful fuzz (64 runs × 150 calls) at `floorBps` 2500 and 10,000 in both token orders (`RangeCallInvariantsFloor*`). The existing `floorBps = 0` run is unchanged. The handler records any call that had to succeed and failed, including every public swap, and the invariants require none. |
| Fixes outside the hook | The curator record rebuilt from events counts a floor exercise after a knock-out once (`test_F_record_latchedFloorExercise_countsTheSeriesOnce`). The capacity script reports floor and range-only amounts separately (`RangeCallCapacityFloor`, 6 tests). The Python demo, the holder tools and the Ethereum fork scripts use the ten-argument constructor with `floorBps = 0` and read receipts from the lens or from `seriesSlots`. Re-run before this commit, they produced the same token amounts as the committed receipts, with lower gas; the committed receipts keep the pre-floor gas. Some older research scripts still use the nine-argument constructor and run only from commit `c5a04ce`. |
| Swap neutrality | A knock-out swap returns the same `BalanceDelta`, and ends at the same price, as a twin hook with `floorBps = 0` (`test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin`). The floor is never touched on the swap path. |
| Size | `RangeCallHook` runtime 23,576 B, 1,000 B under EIP-170 (solc 0.8.26, optimizer runs 800, no via-IR). Creation code 25,371 B. `RangeCallExerciseLens` 5,179 B. |

The I-table changes are restated in [SPEC §0.4](rangecall/SPEC.md#04-invariants-restated-and-added), covering I3, I9, I10, I11, I12, I18, I22, I25 and I26, together with F1–F7.

### Floor after a knock-out, on a Robinhood Chain fork

This runs the current hook (23,576 B) on a local Anvil fork of chain 4663 at block 120,990,887, the
last block before 2026-11-23 UTC, against the official v4 PoolManager and the real NVDA, SPCX and USDG
token contracts. NVDA is currency1 and SPCX is currency0. Per token, hook A (`floorBps = 2500`), twin
B (`floorBps = 0`) and a hookless pool hold the same range, 200 to 690 ticks above the opening tick
rounded up to the 10-tick spacing (203 to 693 ticks above the opening tick for both tokens).
One Safe buys both rights in one transaction.

The knock-out is **real but sampled**. The day was picked because `research/stock-replay` recorded a
cap latch on it for both tokens; it is the only NVDA latch in that replay's 132 terms. The path is
27 end-of-block marks of the real v3 pool (every UTC hour, the bid block, the replay's cap block and
the block before it, and the last block before 23:59 UTC), each replayed by one trader swap per pool;
the local tick equals the real tick at every mark. Moves inside blocks and between marks are not replayed. The NVDA replay cap block ends inside
the range, because its crossing reversed within the block, so the NVDA knock-out lands at the 14:00 UTC
mark (real block 121,460,230), about 4 minutes later. SPCX knocks out at its cap block
(121,479,555). In both, the knock-out swap's `BalanceDelta` equals the hookless pool's.

At the last block before 23:59 UTC, about ten hours after the NVDA knock-out:

| | Hook A (`floorBps = 2500`) | Twin B (`floorBps = 0`) |
| --- | ---: | ---: |
| Knock-out swap gas (hookless pool: 233,370) | 358,210 | 358,210 |
| NVDA delivered after the knock-out | 25.000000000033971108 (Safe tx, 280,473 gas) | 0 (`claim()`, 131,458 gas) |
| Strike paid / cash claim (USDG) | 3,456.569891 / 342.910202 | — / 342.910202 |
| Premium paid (USDG) | 36.236375 | 28.989101 |
| Holder, A branch minus B branch, at the mark ($165.279538) | +675.418550 USDG, +668.171276 after premiums | — |
| One-atom-too-tight `maxStrike` | Whole Safe tx reverts: status 0, no logs, inner `StrikeAboveMax()`; every captured balance, claim, phase and right is unchanged | — |
| Transfer-log conservation | Per token the deltas sum to 0 and match the logs, in the exercise tx and over the lifecycle (178 Transfer logs) | Same, in the `claim()` tx |
| Writer against a plain LP at identical ticks | −982.092377 USDG (against a plain LP that also kept the floor shares) | −313.921101 USDG |
| SPCX (currency0) | 25.000000000034013623 SPCX at 3,351.065270 plus a 332.443579 claim. The mark ($133.823796) is below the strike, so the holder is 5.470362 USDG worse off than on B (12.496428 after premiums). Writer +54.902952 | 0 SPCX plus 332.443579. Writer +42.406524 |

Two more checks from the same parent block: `claim()` on hook A pays the same cash and gives the
floor up (`FloorSettled(1, 0, e)`); writer A's `redeem` before expiry reverts with `FloorPending()`.
Below the cap, a live exercise on hook A takes the range remainder plus the floor (NVDA:
32.350468721192838577 against 7.350468721158867469 on B). The run's own README rounds the A − B values
at that mark to 160.381728 and 163.161437 USDG; the independent check computes 160.381729 (NVDA) and
163.161436 (SPCX) exactly.

These are one selected day per token: the writer results are not an average. The signs differ
because NVDA stayed above the cap while SPCX fell back below the strike. Gas is local Anvil gas;
balances were funded with `anvil_dealERC20`; the background depth is the real level spread as one
uniform band. Four runs (two by the author, two by the verifier) gave identical transactions, amounts
and gas; only local block hashes differ. The verifier re-ran the
script, captured every labelled transaction with traces and state at the parent and child blocks, and
recomputed the figures: 132 of 132 checks passed. Its proof that the failing transaction changed
nothing rests on revert semantics plus the captured state, not a full state diff, because Anvil 1.3.5
returns no prestate trace.
[Run, receipts and caveats](../research/stock-floor/README.md) · [Evidence](../research/stock-floor/evidence/run1/NVDA.json) · [Independent check](../research/stock-floor/check/evidence/verify.json)

### Real stock tokens on a Robinhood Chain fork (hook without a floor)

This run used the hook from before the floor (24,495 B, commit `c5a04ce`). The fork is of chain 4663 at block
129,185,073 (2026-12-03), against the official v4 PoolManager. The PoolManager's bytecode matches the
canonical v4-core build except for its own address. The run used the real NVDA, SPCX and USDG token
contracts, and both token orders: NVDA is currency1 and SPCX is currency0. Each price path replays
hourly marks from the real v3 pool. The window was **chosen to show an exercise**: the largest
96-hour rise in each stock.

| | NVDA | SPCX |
| --- | ---: | ---: |
| From the range at the strike | 20.257560 NVDA for 2,991.950981 USDG, claim 457.220658 | 30.748578 SPCX for 4,056.201816, claim 306.421273 |
| Spot top-up in the same Safe transaction | 79.742440 NVDA for 12,760.895801 | 69.251422 SPCX for 9,778.707447 |
| Saving against cash plus all-spot, before gas | 264.110991 USDG (+105,384 gas) | 295.572394 USDG (+104,474 gas) |
| Writer against a plain LP at the same mark | −620.184294 USDG | −517.137829 USDG |

The lens quote matched the `Exercised` event exactly, and the V4Quoter matched the spot leg exactly.
Three one-atom-too-tight limits each reverted the whole batch and left the state unchanged. Token
transfers net to zero per token. Two full runs gave identical transactions.

Local, not real:

- Balances were written with `anvil_dealERC20`. They are far above the tokens' real supply.
- The twin pool's depth is the real active liquidity spread as one uniform band. It also holds the
  plain-LP control position.
- The gas price is a local setting.
- The pools start at the real price from 3–6 days before the pin.

[Run script](../research/stock-fork/run.py) · [Evidence](../research/stock-fork/evidence/run1/NVDA.json) · [Independent re-derivation](../research/stock-fork/check/archive-check.json)

### The Ethereum finalist receipt (hook without a floor)

A Safe that already owns a right needs 0.75 WETH. In one transaction it takes the range's last
0.683635 WETH at the strike and buys 0.066365 WETH on an ordinary v4 pool. It ends with 0.75 WETH and
643.999172 USDC. Taking cash and buying all 0.75 on the matched ordinary pool would leave
621.969093 USDC: a saving of 22.030079 USDC before gas, using 52,409 more gas. The writer redeems
19.777109 USDC less than a matched plain LP. A spot limit one atom too tight reverts both legs and
keeps the right. Two fresh GitHub-hosted runners went from checkout to offline verification in
104 s and 103 s. [Receipts](../research/rangecall-fork/SAFE.md) · [Hosted runs](../research/rangecall-fork/hosted/README.md) · [Presenter guide](finalist-demo.md)

## 5. Honest limits

- **Zero-sum without price impact.** When every trade is marked at the pool's own price, buyer gain
  equals writer loss on every term. This is true by construction.
  - On NVDA/USDG over 132 pre-registered daily terms, the writer averaged **+9.38 bp** against a plain LP and the buyer
    **−9.38 bp** against waiting (−9.57 bp against the better of waiting and buying early). They were
    both ahead on 0 terms.
  - SPY, QQQ, SPCX and ANT also had 0 terms where both were ahead.
  - On Ethereum WETH/USDC the buyer came out ahead on **7 of 53** dates and the writer on the other 46.
  - The floor does not change this. It buys certainty of size, not value.
  [Stock replay summary](../research/stock-replay/results/02-summary.json) · [Independent check](../research/stock-replay/check/terms-check.json) · [ETH holdout](../research/rangecall-reserve/wallet-holdout/README.md)
- **Reserved depth was tested and not supported.** Our hypothesis was that a size buyer saves price
  impact by taking delivery.
  - Across ANT, NVDA, SPCX and QQQ (USDG pools) over 30 days, the 1,318 stock buys that moved the
    price by 20 bp or more paid **$17.5k** of impact in total. That is 0.26 bp of the pools' $682M of
    volume.
  - **83%** of those moves were sold back within 60 s, almost all by other addresses. No single buy
    reached $100k.
  - The size-aware replay reported some cells where both sides came out ahead. The verifier rejected
    them. The SPCX passes depended on dropping terms in a way the pre-registration does not declare.
    The one cell left, NVDA at $250k, has a bootstrap survival probability of 0.70 and fails under
    order splitting, aggregator routing and the range's own added depth.
  [Census](../research/stock-depth/census/results/03-census.json) · [Census check](../research/stock-depth/verify-census/results/v3-totals.json) · [Replay check](../research/stock-depth/verify-depth/results/v5-stats.json) · [Splitting, routing and range depth](../research/stock-depth/replay/results/05-counter.json)
- **The floor is priced loosely.**
  - The escrow earns no swap fees.
  - After a knock-out the floor's value to the holder grows without limit as the price rises, while
    the auction's start price is capped at `capQuote(base0 + escrow)`.
  - The holder decides whether to take the floor after it has seen the price.
- **LPs wait after a knock-out.** While the floor is pending, every `redeem` reverts with
  `FloorPending` until expiry. That holds back the LP's base, quote and fees, for at most 7 days. The
  premium is not held back: `claimPremium` still pays the LP's share while the floor is pending. A
  right sent to an address nobody controls makes LPs wait the full term.
- **Receipts are approximate with a floor.** After a latched exercise, the lens's `lpVsPlain` values
  the floor purchase at the knock-out price, not the exercise price. It also counts floor base that a
  plain LP never held.
- **Costs.**
  - A live exercise at `floorBps = 0` now also reads and clears the escrow slot.
  - On the fork, the floor exercise after the knock-out is a 280,473-gas Safe transaction, against
    131,458 for the twin's `claim()`.
  - Escrow rounding dust of a few wei goes to the remaining LPs.
- **The tokens have issuers, and the hook has no rule for a pause.** The four stock tokens share one
  upgradeable implementation with `pause()`, `mint`, `burn` and `adminBurn(address,uint256)`. USDG is
  upgradeable and can be paused or frozen per address.
  - A paused token loses and strands nothing: every blocked call works again after the pause.
  - The clock keeps running. If the stock token stays paused past expiry, the holder can no longer buy
    the floor after a knock-out (the cash claim still pays), and a live series lapses with nothing for
    the premium.
  - A burn from the PoolManager's balance and a frozen USDG address are not tested.
  [Token controls and pause tests](../research/stock-token-controls/README.md)
- **Local only, no buyer.** Every fork transaction is local (chain 31337). No real bidder has priced
  a right. Nothing is audited.

## 6. Who it is for

- **A holder who already intends to sell higher.** In the NVDA/USDG v3 pool on Robinhood Chain,
  647 all-NVDA positions sit above the price. They hold **$1.19M** and belong to about **360 owners**.
  (The first census counted 354 owners; the independent check counts 360.) These positions earn no fees until the price
  reaches them, and most are far from it:
  - the median near bound is 39.9% above the price;
  - only about **$41K** (51 positions, 43 owners) has a width RangeCall accepts (480–960 ticks) with the
    near bound at least 50 ticks above the price, and only about **$2.7K** (2 positions) of that is
    within 3% of the price. With the 100-tick minimum distance that `openSeries` requires, the figure
    is about $38K;
  - a looser census rule (width at least 490 ticks, no upper limit) counts $1.11M, with $0.35M within
    3%, but 318 of its 369 positions are wider than 960 ticks, and 97% of the $0.35M is one
    2,790-tick-wide position the hook would reject.

  Moving them to RangeCall also means moving from v3 to v4.
  [Supply census](../research/stock-replay/results/03-supply.json) · [Check](../research/stock-replay/check/supply-check.json) · [Positions](../research/stock-replay/results/03-stranded-NVDA.csv)
- **A solver or desk buying future routing optionality.** It pays a premium now for a known minimum
  quantity at a known price until expiry. That quantity is the floor, and it does not disappear if
  the price runs through the range. Anything the range still holds comes on top. Whether a solver
  values this above the premium is untested. The prospective-price protocol in
  [market questions](market-questions.md) is how we would test it.

## 7. FloorRange (the backup)

FloorRange is the mirror image. An LP pays for a fully funded price floor under its own position with
an auctioned share of the swap fees it earns. On exercise it delivers its actual base into the
underwriter's escrowed quote. Swaps match a pool without the hook.

- **Closest prior art.** BackStop (UHI9) is an impermanent-loss insurance market that pays cash from a
  reserve. RangeCover (UHI10) uses a fixed premium and a cash payout triggered by a time-weighted tick,
  and does not touch LP positions. FloorRange's differences are a fee share instead of a fixed premium
  and physical delivery of the LP's own base. Both come from reading the code; the repository has no
  side-by-side run against RangeCover.
- **Economics.**
  - Across eight modelled native weekly positions, the underwriter earned 1.54–1.60 USDC more per week
    than a funded ordinary buy range. The protected LP averaged 13.23–13.37 USDC less than ordinary
    liquidity.
  - In the 28-day study, no permitted fee share met both parties' criteria in either fortnight.

[Weekly comparison](../research/floorrange-week/standing/economics/late/standing-bid/README.md) · [Fee-share study](../research/floorrange-share/README.md) · [BackStop's own Sepolia history](../research/floorrange-backstop/README.md) · [FloorRange result](floorrange/RESULT.md)

## 8. Reproduce

```sh
git submodule update --init --recursive
FOUNDRY_PROFILE=rangecall forge test                                  # 446
FOUNDRY_PROFILE=rangecall forge test --match-contract 'RangeCallFloor|RangeCallInvariantsFloor|RangeCallExerciseLensFloor' -vv
forge test --offline --fuzz-seed 1203                                 # 695
python3 research/rangecall-fork/offline/replay.py inventory --evidence reviewer-inventory.json
export CHAINSTACK_RPC_4663=<archive endpoint for chain 4663>          # never written to a file
python3 research/stock-floor/run.py --out research/stock-floor/evidence/run3
python3 research/stock-floor/compare.py research/stock-floor/evidence/run1 \
  research/stock-floor/evidence/run3 research/stock-floor/evidence/repeatability-run3.json
```

The floor fork reads its archive endpoint from that environment variable; the earlier stock fork
reads an env file named by `UHI_4663_RPC_ENV`. Neither prints the endpoint.

## 9. Earlier Ethereum studies (kept for reference)

These ran on Ethereum WETH/USDC with the hook from before the floor. They are what led to the numbers
above.

- Physical choice against cash only, same premium: it lowered the holder's cost on 3 of 53 dates,
  24.359762 USDC in total, and the writer gave up 23.925845. [Physical entitlement](../research/rangecall-reserve/physical-entitlement/README.md)
- A reserve fitted after the fact (134 bp): out of sample the buyer lost 22.958104 USDC per offer.
  [Reserve study](../research/rangecall-reserve/README.md)
- Demand precedents. 150 paid Stryke calls, none exercised: [Stryke cohort](../research/stryke-premium/lifecycle/README.md). One paid physical Opyn exercise: [Opyn](../research/physical-call-precedent/README.md). A same-day CoW buyer replayed with a Safe: [CoW order](../research/rangecall-fork/observed-order/safe-budget/README.md).
- Ordinary traders through the hook pool pay the same token amounts, plus 8,656 gas, or more when
  their swap crosses the cap. [Routing](../research/rangecall-fork/routing/README.md)
- Supply: 21 WETH-only v3 additions met the opening geometry in one month, 18 of them from one owner.
  [New v3 ranges](../research/rangecall-new-v3-ranges/README.md)
- Timing, distance and sizing. [Auction timing](../research/auction-timing/README.md) · [Distance](../research/rangecall-distance/README.md) · [Exercise window](../research/rangecall-exercise-window/README.md) · [Sizing](../research/rangecall-sizing/README.md) · [Full-year replay](../research/annual-replay/README.md)
- Writer and holder tools. [Writer planner](rangecall/WRITER-WINDOW.md) · [Bid window](rangecall/BID-WINDOW.md) · [Capacity](rangecall/CAPACITY.md) · [Holder CLI](../tools/rangecall-holder/README.md)
