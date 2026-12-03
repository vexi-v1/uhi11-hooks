# RangeCall

**RangeCall is our choice for the UHI11 final submission.** A Uniswap v4 LP can auction a purchase
right over a sell range that keeps serving swaps. The holder can buy the base still available and
collect the cash claim on inventory already sold. If a swap reaches the cap, the hook locks in the
cash settlement. Ordinary swap fees belong to the LP.

**I own the right and need 100 BASE. Should I take delivery or take
cash and buy on spot?** One signed local exercise delivers the 100 BASE. The buyer saves
2.0913 QUOTE before gas against the cash-plus-spot route. The seller ends 0.7623 QUOTE behind an
ordinary LP at the same closing price. [Run the demo](#finalist-demo) · [Inspect the signed receipt](demo/rangecall/example-receipt.json).

FloorRange is the second prototype we evaluated under the cohort theme of Active Management and
Curated Liquidity. The [selection evidence](docs/design-evidence.md#finalist-decision) covers both
mechanisms, prior winners and the price paths where each side bears the cost.

The project code is MIT-licensed. Pinned dependencies include Uniswap v4 core and periphery,
Solmate token helpers and Forge Standard Library test utilities.

**Status: prototypes. Not audited. Do not use with real funds.**

| Hook | Folder | What it is |
| --- | --- | --- |
| RangeCall | `src/rangecall` | An LP sells a purchase right over a sell range that stays in the pool. |
| FloorRange | `src/floorrange` | An LP pays for a fully funded price floor under its position with a share of the swap fees it earns. |

Each hook has a specification under `docs/<hook>/SPEC.md` and a result note under `docs/<hook>/RESULT.md`
(what the prototype proves, what it does not, a scenario table and gas numbers).

`docs/rangecall/LP-RESEARCH.md` reports what we measured on real pools about whether a hook can make passive
LPs better off (position-by-position rebuilds, bars fixed before measuring, independent re-derivation), the
mechanisms that failed, and what RangeCall does and does not claim.

| Hook | Tests | Hook permissions | Runtime size |
| --- | ---: | --- | ---: |
| RangeCall | 312 passing | `beforeInitialize`, `afterSwap` (0x2040) | 24,495 B |
| FloorRange | 240 passing | `beforeInitialize`, `afterSwap` (0x2040) | 23,469 B |

Both run against the real `PoolManager`, in both token orders, with a static fee, no return-delta permission,
no owner and no price oracle.

The full suite has 561 tests, including three shared fixture tests and six V4Quoter integration tests.
The latter compare exact-input and exact-output quotes to executed swaps in both directions and token
orders. They also exercise the swap that closes a RangeCall series at its cap.

## Finalist demo

A RangeCall buyer can purchase base still available in an LP's deposited v4 sell range. The holder signs one
exercise with a 100-base minimum. The demo reconciles the gross strike, cash claim, wallet balances,
writer redemption and an equally funded plain LP withdrawal against mined local receipts.

With Git, Python 3 and Foundry installed, start from a fresh directory. The first build obtains
the configured Solidity 0.8.26 compiler if needed. Subsequent runs build offline. Press Enter at
the prompt to mine the successful physical exercise.

```sh
git clone --depth 1 --branch codex/uhi11-exercise-and-swap-design \
  --recurse-submodules --shallow-submodules --jobs 4 https://github.com/vexi-v1/uhi11-hooks.git
cd uhi11-hooks
forge build
python3 demo/rangecall/run.py --present
```

On an Apple Silicon Mac with Foundry 1.3.5, Python 3.14 and the configured compiler already installed,
a fresh public checkout, all 19 nested dependencies, the first project build and the mined receipt took
**81 seconds** with the presenter pressing Enter immediately. At the measured [finalist revision](https://github.com/vexi-v1/uhi11-hooks/tree/58cf22a3a39d5ad3da4a0a80e03dfc347655cb0f),
cloning took 45.3 seconds, the first build 33.1 seconds and the demo 2.5 seconds. Network, compiler setup and presentation time vary.
An [Ubuntu 24.04 GitHub Actions run](https://github.com/vexi-v1/uhi11-hooks/actions/runs/47058064940)
also went from job setup to uploaded receipts in 114 seconds. That included checkout, Foundry setup,
compilation, the full Foundry suite, both holder currency-order checks and both signed demos.

The buyer receives 100 BASE for 97.1666 QUOTE in the highlighted transaction. With the 6.1111 QUOTE
premium already paid, total cost is 103.2777. Buying the same 100 BASE in the control pool costs
104.1114 including the swap fee and price impact. Gas can reverse this difference. At 3,000 QUOTE per native token, the measured break-even on the complete purchase is
0.4565 gwei. A holder can also take the cash claim and buy on spot. The direct-wallet demo executes
these steps in two transactions and spends 99.2580 QUOTE after the cash claim. A smart wallet can batch the steps.

[Four-minute presentation guide](docs/finalist-demo.md) ·
[RangeCall receipt and checks](demo/rangecall/README.md) ·
[Compare physical delivery with cash plus ordinary spot for your wallet](tools/rangecall-holder/README.md) ·
[FloorRange alternative and its signed exercise](demo/floorrange/README.md) ·
[Why RangeCall leads](docs/design-evidence.md#finalist-decision).

The [Ethereum state-fork replay](research/rangecall-fork/README.md) uses the deployed v4 PoolManager,
WETH and USDC at block 26,423,850. On the sole physical exercise day in a 14-day window, buying
0.08347133 WETH cost 150.124154 USDC including the right or 153.213527 in the matched ordinary pool,
before gas. Both spot controls matched the official Quoter exactly. All replay transactions ran locally.
On the same fork a standard Safe can [obtain exactly 0.75 WETH in one transaction](research/rangecall-fork/SAFE.md)
when the range contains only 0.683635 WETH. The Safe exercises for that inventory and purchases
the rest through Universal Router. On the matched ordinary pool it paid 22.030079 USDC less
than its own single-transaction cash-plus-spot alternative, before gas.

## Compare an LP's choices

[Design and evidence](docs/design-evidence.md) compares the mechanisms with earlier UHI prize recipients
and walks through the buyer, LP and underwriter balances. To reproduce the payoff comparisons from two
local EVM tests, run the following command after initializing the submodules:

```sh
python3 scripts/compare_scenarios.py --downside-weight 0.05
```

RangeCall buyers can [find the first affordable auction second](docs/rangecall/BID-WINDOW.md) for a
signed maximum premium. The read-only tool uses a pinned fork and the actual hook quote.
They can also [check how much base a lot could deliver at a chosen price](docs/rangecall/CAPACITY.md)
and see the exact price boundary for their minimum order before bidding.
RangeCall holders can [preview exercise and prepare a transaction](docs/rangecall/RESULT.md#preparing-an-exercise-from-a-wallet).
If their order exceeds the remaining inventory, the [holder comparison](tools/rangecall-holder/README.md)
shows how much the right can deliver, what an ordinary pool would charge for the rest, and whether
taking cash and buying the whole amount would cost less.
FloorRange LPs can [preview wallet proceeds](src/floorrange/FloorRangeLens.sol), including fees earned on the
account before a partial exit. The underwriter can [settle and collect its entire remaining claim in one transaction](research/v4-term-replay/README.md). Both previews use current pool state.

## Build and test

Requires [Foundry](https://book.getfoundry.sh/).

```bash
git submodule update --init --recursive
FOUNDRY_PROFILE=common forge test       # fixture smoke test
FOUNDRY_PROFILE=rangecall forge test
FOUNDRY_PROFILE=floorrange forge test
forge test                              # everything
```

Each hook has its own Foundry profile with its own output and cache folders.

## Layout

```
src/common/BaseHook.sol     minimal hook base (callback guard, permission check)
src/<hook>/                 the hook and its interfaces
test/common/HookTest.sol    fixture: real PoolManager, official test routers, two mock tokens
test/<hook>/                tests for the hook
docs/<hook>/                specification, progress notes, results
```

## Partner integrations

None. The state-fork demo uses the public Safe 1.4.1 contracts, Permit2 and the Uniswap Universal
Router. [Contracts and executed calls](research/rangecall-fork/SAFE.md).

## License

MIT. See [LICENSE](LICENSE).
