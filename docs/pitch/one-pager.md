# RangeCall: one page for the judges

**A stock holder's sell range earns a call premium. A fixed share of the inventory is held out of the
pool for the buyer, so even after public swaps sweep the range and knock it out, the buyer can still
take that share physically at the strike until expiry. The swept part settles in cash. No oracle.**
([README.md](../../README.md))

Prototype, not audited, local forks only. Paths are relative to the repository root.

## Against the rubric

Weights and the 0–5 scale per criterion are **official, by email** (Atrium, 2026-12-01). We have only
the criterion names; what each one rewards beyond its name is **team inference**.

| Criterion | Weight | Strongest evidence | Weakest point, stated plainly |
| --- | ---: | --- | --- |
| Original Idea | 30% | No prior work we found combines four parts: an auctioned, transferable, expiring right over a v4 range that keeps trading; inventory-tracked physical delivery at the strike; a cap latch inside the crossing swap; and an escrowed floor that survives the latch. Checked against Panoptic V1/V2, Stryke, OpSwap, Lumis, Options Hook, Cally, Call Hook, Hedgehood, OpStock, RangeCover and BackStop. *Source: `docs/design-evidence.md` §2.* | The core idea, that a range above the price is a covered call, is not ours (Lambert 2021; Panoptic). Call Hook already sells covered calls on Robinhood stock tokens (testnet, per its site) over a trading v4 position; our reading of it, Hedgehood and OpStock comes from an external pass over their public pages, not re-verified. The prior-art scan was by keyword over 759 directory rows and is not exhaustive. *Source: `docs/design-evidence.md` §2.* |
| Unique Execution | 25% | The latch runs in `afterSwap` with permissions `0x2040` only and no return delta; the knock-out swap returns the same `BalanceDelta` as a no-floor twin (test) and as a hookless pool (fork). 446 RangeCall tests in 60 suites; floor invariants F1–F7 checked after every call of a 64 × 150 stateful fuzz at `floorBps` 2500 and 10,000 in both token orders. Runtime 23,576 B, 1,000 B under EIP-170, without via-IR. *Sources: `README.md` Evidence; `docs/design-evidence.md` §4; `test/rangecall/RangeCallFloor.t.sol`; `research/stock-floor/evidence/run1/NVDA.json` (`knockOut.swapDeltaHookedEqualsPlain`).* | Not audited. The floor is priced loosely: it earns no swap fees, its value after a knock-out is uncapped while the auction start price is capped at `capQuote(base0 + escrow)`, and the holder chooses after seeing the price. After a knock-out with the floor pending, LPs cannot redeem for up to 7 days. *Source: `docs/design-evidence.md` §5.* |
| Impact | 20% | Real supply exists: in the NVDA/USDG v3 pool on Robinhood Chain about 360 owners hold $1.19M of all-NVDA ranges above the price, earning no fees until the price reaches them. *Sources: `research/stock-replay/results/03-supply.json`; `research/stock-replay/check/supply-check.json`.* | No value is created without price impact: over 132 NVDA terms the writer averaged +9.38 bp against a plain LP and the buyer −9.38 bp against waiting, never both ahead (`research/stock-replay/results/02-summary.json`). The reserved-depth argument was tested and not supported: across four stock pools in 30 days, the 1,318 buys that moved the price 20 bp or more paid $17.5k of impact in total, and in 83% of them the price came back to within 25% of the move within 60 s (`research/stock-depth/verify-census/results/v3-totals.json`; `research/stock-depth/census/RULES.json`). Only about $0.35M of the $1.11M that fits the range rules is within 3% of the price, it would have to move from v3 to v4, and no real buyer has priced a right (`research/stock-replay/results/03-supply.json` for the $1.11M; `research/stock-replay/check/supply-check.json` `fitWithin3pct` for the $0.35M; `docs/market-questions.md`). |
| Functionality | 15% | On a fork of Robinhood Chain with the official v4 PoolManager and the real NVDA and USDG contracts, a real-path knock-out hits both hooks at the same 14:00 UTC mark, each inside the trader's swap in its own pool; about ten hours later the floor hook delivers 25.000000000033971108 NVDA for a strike of 3,456.569891 USDG and pays the 342.910202 USDG claim, and the no-floor twin delivers 0 NVDA with the same claim. SPCX, the other token order, gives 25.000000000034013623 against 0. An independent re-derivation passed 132 of 132 checks, and four runs gave identical transactions and amounts (two of them are compared in `repeatability.json`; the four-run statement is in `docs/design-evidence.md` §4). *Sources: `research/stock-floor/README.md`; `research/stock-floor/evidence/run1/NVDA.json` (`knockOut.txHookA`, `knockOut.txHookB`); `research/stock-floor/check/evidence/verify.json`; `research/stock-floor/evidence/repeatability.json`; `docs/design-evidence.md` §4 (four runs).* | Local only (chain 31337), funded with `anvil_dealERC20`. One selected day per token, chosen because it knocked out; 27 sampled end-of-block marks, not every swap, so the NVDA knock-out lands about 4 minutes after the real crossing. On that day the floor writer ended 982.092377 USDG behind a plain LP. On SPCX the price was back below the strike at the decision mark, so the same exercise left the holder 12.496428 USDG worse off after premiums than the cash-only twin; it proves delivery, not a gain. *Source: `research/stock-floor/README.md` (Caveats; Holder vs the cash-only twin; Writers vs a plain LP).* |
| Presentation Pitch | 10% | Every claim in the pitch material points to a file committed at `5137eb0`, and the focal receipt and the twin's claim can be shown from committed evidence with one-line commands and no network (`docs/pitch/addendum-script.md`). The presenter guide states the limits aloud, including the zero-sum close (`docs/finalist-demo.md`). | The recorded video predates the escrowed floor and we cannot re-record it with an AI voice; the owner has to record the addendum, and an appended addendum must keep the whole video within the 5-minute gate. The honest message (size, not value; no real buyer yet) is a weaker hook for investors than a yield or volume claim. *Sources: `docs/pitch/addendum-script.md`; `docs/design-evidence.md` §1 (gates).* |

## What we know about judging, and how we know it

Every row is copied from [design-evidence §1](../design-evidence.md#1-theme-fit-and-what-we-know-about-judging),
which has the links.

| Fact | Class |
| --- | --- |
| The UHI11 theme is *Active Management and Curation*. | Official, public (sponsors page, read 2026-12-04) |
| The theme's example families include curator-controlled vaults; prizes go to "the best idea meeting the theme criteria". | Official, public (Atrium 2025 wrapped post) |
| Hookathon 2026-11-16 to 2026-12-03; Demo Day 2026-12-11. | Official, public (sponsors page FAQ) |
| Investors from crypto funds judge Demo Day; this is stated for the programme, and no UHI11 judge is named. | Official, public (Atrium Uniswap page) |
| Weights 30 / 25 / 20 / 15 / 10, each criterion scored 0–5. | Official, by email (Atrium, 2026-12-01); not on any public page we found |
| Final submission due 2026-12-04 15:59 Asia/Taipei. | Official, by email; the public page says only "Thursday December 3" |
| Gates: public repo, video of at most 5 minutes, no AI voice, a valid v4 hook, hookathon-period code with fork start and end commits, a partner-integration statement, original work, tests or a front end; no deployment required. | Official, but behind the course login (read 2026-10-15, not re-read): neither public nor by email, so listed as its own class |
| First-pass scoring treats a known problem with a new mechanism as fairly original; theme-track entries take most prizes. | Team inference (workshop captions) |
| Asset-specific entries win less often: 3 of 25 "Tokenized Stocks" rows have a prize, p = 0.15, within chance. | Team measurement on the public directory (`research/judging-refresh/rules.json` for the figures, `directory-scan.json` for the rows); the cause is team inference |
| RangeCall fits the theme's curator-controlled vault family. | Team inference (`docs/design-evidence.md` §1) |

## The three numbers to remember

| Number | What it is | Source |
| --- | --- | --- |
| 25 vs 0 NVDA | Delivered at the strike about ten hours after a real-path knock-out, floor hook against its no-floor twin | `research/stock-floor/evidence/run1/NVDA.json` (`holderVsCashOnlyTwin.sharesDeliveredAfterKnockOut`) |
| +9.38 / −9.38 bp | Writer against a plain LP, buyer against waiting, 132 NVDA terms; both ahead on 0 terms | `research/stock-replay/results/02-summary.json` (`tokens.NVDA.primary`) |
| $1.19M, ~360 owners | All-NVDA v3 ranges above the price on Robinhood Chain | `research/stock-replay/results/03-supply.json`; `research/stock-replay/check/supply-check.json` |
