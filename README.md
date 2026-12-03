# uhi11-hooks

Proof-of-concept Uniswap v4 hooks written for the Uniswap Hook Incubator cohort 11 hookathon
(theme: Active Management and Curated Liquidity). The project code is MIT-licensed. Pinned dependencies
include Uniswap v4 core and periphery, Solmate token helpers and Forge Standard Library test utilities.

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
| RangeCall | 291 passing | `beforeInitialize`, `afterSwap` (0x2040) | 24,416 B |
| FloorRange | 230 passing | `beforeInitialize`, `afterSwap` (0x2040) | 23,772 B |

Both run against the real `PoolManager`, in both token orders, with a static fee, no return-delta permission,
no owner and no price oracle.

The full suite has 530 tests, including three shared fixture tests and six V4Quoter integration tests.
The latter compare exact-input and exact-output quotes to executed swaps in both directions and token
orders. They also exercise the swap that closes a RangeCall series at its cap.

## Finalist demo

RangeCall lets a buyer reserve inventory that continues to serve v4 swaps. The holder signs one
exercise with a 100-base minimum. The demo reconciles the gross strike, cash claim, wallet balances,
writer redemption and an equally funded plain LP withdrawal against mined local receipts.

```sh
python3 demo/rangecall/run.py
```

[Four-minute presentation guide](docs/finalist-demo.md) ·
[RangeCall receipt and checks](demo/rangecall/README.md) ·
[FloorRange alternative and its signed exercise](demo/floorrange/README.md) ·
[Why RangeCall leads](docs/design-evidence.md#finalist-decision).

## Compare an LP's choices

[Design and evidence](docs/design-evidence.md) compares the mechanisms with earlier UHI prize recipients
and walks through the buyer, LP and underwriter balances. To reproduce the payoff comparisons from two
local EVM tests, run the following command after initializing the submodules:

```sh
python3 scripts/compare_scenarios.py --downside-weight 0.05
```

RangeCall holders can [preview exercise and prepare a transaction](docs/rangecall/RESULT.md#preparing-an-exercise-from-a-wallet).
FloorRange LPs can [preview wallet proceeds](src/floorrange/FloorRangeLens.sol), including fees earned on the
account before a partial exit. Both previews use current pool state.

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

None.

## License

MIT. See [LICENSE](LICENSE).
