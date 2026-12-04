# Addendum: the escrowed floor (40 to 60 seconds)

The submitted video was recorded before the escrowed floor existed (commits `8aaa6e7` and `5137eb0`).
This page is a script the owner can read, in their own voice, over a screen recording of the files
and commands below. Every figure on screen comes from a committed file or a committed test; nothing
has to be re-run against a network.

Length check: the gates we read (behind the course login, read 2026-10-15, not re-read; see
[design-evidence §1](../design-evidence.md#1-theme-fit-and-what-we-know-about-judging)) cap the
video at 5 minutes and forbid AI voice. If this addendum is appended to the existing video, the
total must still fit in 5 minutes.

## Spoken script (about 139 words: about 56 s at 150 words per minute)

> **[Shot 1]** One change to the hook since this video was recorded: RangeCall now has an escrowed floor.
>
> **[Shot 2]** Each deposit puts an extra share of stock outside the pool, where swaps cannot reach
> it, and the option holder can buy that share at the strike until expiry, even after the range is
> knocked out.
>
> **[Shot 3]** This is a local fork of Robinhood Chain, with the official v4 PoolManager and the real
> NVDA token. The real November 23 price path, replayed mark by mark, knocks out two hooks at 14:00
> UTC. About ten hours later, the hook with a floor delivers 25 NVDA at the strike.
>
> **[Shot 4]** Its twin without a floor, same swaps, same ticks, pays the same cash claim and zero NVDA.
>
> **[Shot 5]** The limit: the floor buys certainty of size, not value. What the holder gains, the
> LP who wrote it loses.

The floor, in one sentence (Shot 2): *each deposit puts an extra share of stock outside the pool,
where swaps cannot reach it, and the holder can buy that share at the strike until expiry, even
after a knock-out.* Source: [SPEC §0](../rangecall/SPEC.md#0-revisions-3-and-4-the-escrowed-floor).

The one number: 25 NVDA delivered at the strike after the knock-out, against 0 on the twin. The
exact amount is 25.000000000033971108 NVDA. Source:
[research/stock-floor/README.md](../../research/stock-floor/README.md) and
`research/stock-floor/evidence/run1/NVDA.json` (`holderVsCashOnlyTwin.sharesDeliveredAfterKnockOut`).

The one limit: the holder's gain is the writer's loss. On that day, writer A ended 982.092377 USDG
behind a plain LP that kept the same floor shares, and the holder's +668.171276 USDG after premiums
is writer A's −668.171276 against writer B. Source:
[research/stock-floor/README.md](../../research/stock-floor/README.md#writers-vs-a-plain-lp-at-identical-ticks-after-expiry-at-the-same-mark).

## Shot list

Run every command from the repository root. None needs an RPC endpoint, an Anvil node or a network
connection. Each output below was captured on commit `5137eb0`.

| Shot | Time | Show | Exact command or file |
| --- | --- | --- | --- |
| 1 | 0–6 s | The README paragraph "The escrowed floor" | `README.md`, lines 16–21 |
| 2 | 6–20 s | The rule, then the swap-neutrality test passing in both token orders | `docs/rangecall/SPEC.md` §0 (first paragraph), then the test command below (A) |
| 3 | 20–40 s | The knock-out record, then the focal transaction receipt | Commands (B) and (C) |
| 4 | 40–47 s | The twin's `claim()` receipt, then the side-by-side share count | Commands (D) and (E) |
| 5 | 47–56 s | The writer rows and the independent check | `research/stock-floor/README.md`, section "Writers vs a plain LP at identical ticks"; then command (F) |

Shot times follow the word count of each spoken line at 150 words per minute (16, 36, 50, 17 and 20
words). The test in (A) compiles before it runs, so record it ahead and cut, or show the captured
output.

### (A) Swap neutrality, both token orders

```sh
FOUNDRY_PROFILE=rangecall forge test --offline --match-test test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin
```

Captured: `RangeCallFloorBase0Test` and `RangeCallFloorBase1Test` each `[PASS]`, "2 tests passed, 0
failed". It compiled 96 files in about 4 s on a cold build directory.

### (B) The knock-out: both hooks, same swap, same claim

```sh
python3 -c "import json; k=json.load(open('research/stock-floor/evidence/run1/NVDA.json'))['knockOut']; print(k['realUtc'], 'real block', k['realBlock'], k['phaseA'], k['phaseB'], 'escrow A', k['escrowAfterKnockOutA'], 'escrow B', k['escrowAfterKnockOutB'], 'claim', k['claimFundedA'], k['claimFundedB'], 'swap delta equals plain pool:', k['swapDeltaHookedEqualsPlain'])"
```

Captured:

```
2026-11-23T14:00:00Z real block 121460230 KnockedOut KnockedOut escrow A 25000000000033971108 escrow B 0 claim 342910202 342910202 swap delta equals plain pool: True
```

### (C) The focal transaction: floor hook A, about 10 h after the knock-out

```sh
python3 -c "import json; f=json.load(open('research/stock-floor/evidence/run1/NVDA.json'))['focal']; t=f['transaction']; print(t['hash'], 'status', t['status'], 'gas', t['gasUsed']); [print(x['kind'], x['token'], x['from'], '->', x['to'], x['amount']) for x in f['transfers']]"
```

Captured:

```
0xa6c561069995cf51d3150c304b197bee28dda4228ed00e0c8977b75e3e6a4dfd status 1 gas 280473
ERC6909 right on hookA id 1 safe -> zero (mint/burn) 1
ERC6909 PoolManager claim NVDA hookA -> zero (mint/burn) 25000000000033971108
ERC6909 PoolManager claim USDG hookA -> zero (mint/burn) 342910202
ERC6909 PoolManager claim USDG zero (mint/burn) -> hookA 3456569891
ERC20 NVDA PoolManager -> safe 25000000000033971108
ERC20 USDG safe -> PoolManager 3113659689
```

On screen, point at the `ERC20 NVDA PoolManager -> safe` line. The Safe pays the strike
(3,456.569891 USDG) net of the claim (342.910202 USDG), so 3,113.659689 USDG leaves it.

### (D) The control: `claim()` on twin B, same parent block

```sh
python3 -c "import json; c=json.load(open('research/stock-floor/evidence/run1/NVDA.json'))['controlClaimTwinB']; t=c['transaction']; print(t['hash'], 'status', t['status'], 'gas', t['gasUsed']); [print(x['kind'], x['token'], x['from'], '->', x['to'], x['amount']) for x in c['transfers']]"
```

Captured:

```
0xdcf7893469fa18bb94eeef864ad221de9290e8240298224d8bf4e7be3e496af0 status 1 gas 131458
ERC6909 right on hookB id 1 safe -> zero (mint/burn) 1
ERC6909 PoolManager claim USDG hookB -> zero (mint/burn) 342910202
ERC20 USDG PoolManager -> safe 342910202
```

No NVDA line: the twin delivers no stock.

### (E) Side by side

```sh
python3 -c "import json; print(json.load(open('research/stock-floor/evidence/run1/NVDA.json'))['holderVsCashOnlyTwin']['sharesDeliveredAfterKnockOut'])"
```

Captured: `{'hookA': '25.000000000033971108', 'twinB': '0'}`

### (F) The independent check

```sh
python3 -c "import json; c=json.load(open('research/stock-floor/check/evidence/verify.json'))['checks']; print(sum(x['ok'] for x in c), 'of', len(c), 'checks passed')"
```

Captured: `132 of 132 checks passed`

## What not to say

- Do not say "guaranteed size" about the live range. Swaps can empty it. Only the floor is firm, and
  only until expiry ([finalist-demo.md](../finalist-demo.md)).
- Do not call the path a full replay. It is 27 real end-of-block marks, one trader swap per pool per
  mark, on a day chosen because it knocked out. The NVDA knock-out lands at the 14:00 UTC mark, about
  4 minutes after the real crossing, which reversed inside its own block
  ([research/stock-floor/README.md](../../research/stock-floor/README.md#caveats)).
- Do not say it is deployed. Every fork transaction ran on a local Anvil fork (chain 31337).
- Do not say the holder "earns" on the floor in general. On NVDA the holder is +668.171276 USDG
  after premiums because the 23:59 mark ($165.279538) is above the strike; on SPCX the mark is below
  the strike and the same exercise is −12.496428 USDG after premiums
  ([research/stock-floor/README.md](../../research/stock-floor/README.md#holder-vs-the-cash-only-twin-at-the-2359-mark)).

## Submission-form note (if the video is not re-recorded)

Paste one of these. Each is two sentences.

While PR #2 is still open:

> The video was recorded before one change to the hook: RangeCall now escrows a fixed share of every
> deposit outside the pool (the "escrowed floor", constructor argument `floorBps`), which the option
> holder can still buy at the strike after a knock-out, until expiry. The change is in commits
> `8aaa6e7` and `5137eb0` on branch `feat/rangecall-floor` (draft PR #2), and
> `research/stock-floor/README.md` shows it on a local Robinhood Chain fork: after a knock-out on a
> real price path, the floor hook delivers 25 NVDA at the strike and its no-floor twin delivers 0.

After PR #2 is merged into the submitted branch:

> The video was recorded before one change to the hook: RangeCall now escrows a fixed share of every
> deposit outside the pool (the "escrowed floor", constructor argument `floorBps`), which the option
> holder can still buy at the strike after a knock-out, until expiry. The demo in the video used the hook
> from before this change, and `research/stock-floor/README.md` shows the floor on a local Robinhood
> Chain fork: after a knock-out on a real price path, the floor hook delivers 25 NVDA at the strike
> and its no-floor twin delivers 0.

Do not add "the video's numbers still reproduce" without checking which run the video shows.
`README.md` (Evidence, paragraph after the table) says the local demo, the Ethereum finalist fork and
the holder tools' check were re-run on the current hook at `floorBps = 0` with the same token
amounts, but the earlier Robinhood Chain stock fork (`research/stock-fork`) runs only from commit
`c5a04ce` and was not re-run on the current hook.

Check before pasting either note or reading Shot 1:

- **"One change to the hook" holds only if the video was recorded after commit `e7134df`
  (2026-12-03 13:46 +0800).** That is the last change to `src/rangecall` before the floor commit
  `8aaa6e7`; `git log -- src/rangecall` shows it. If the video is older, drop "one" and say "the
  main change".
- **PR #2 carries more than the floor.** Its base is `codex/uhi11-exercise-and-swap-design`, and it
  also carries `32c431f` (a holder-tool limit check) and `c5a04ce` (the earlier Robinhood Chain
  stock-fork evidence). The note names only the floor commits; it does not say they are the whole PR.
- **The repository's default branch is `main`, which is behind both branches** (its tip is
  `50c3967`, 2026-12-02). A judge who opens the repository's front page sees neither the floor nor
  the stock-fork evidence. State the submitted branch in the form, or merge before submitting.
