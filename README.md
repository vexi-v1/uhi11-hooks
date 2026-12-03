# RangeCall

**RangeCall is our choice for the UHI11 final submission.** A Uniswap v4 LP can auction a purchase
right over a sell range that keeps serving swaps. The holder can buy the remaining base at the
strike and claim the sale proceeds above strike on the portion already sold. If a swap reaches the
cap, the hook locks in the cash settlement. Ordinary swap fees belong to the LP.

**My Safe needs 0.75 WETH.** It paid 3.760085 USDC earlier for the right to buy from a v4 LP’s sell range. Other traders have since bought part of the range. In one transaction the Safe takes the remaining 0.683635 WETH and buys the last 0.066365 WETH in an ordinary v4 pool.

### Run the holder’s transaction

Download and extract the [public source used for this replay](https://github.com/vexi-v1/uhi11-hooks/archive/16152930cf77719d08efca5a044800a5b76c15b7.tar.gz), or use this finalist checkout. From its root, with Python 3.10+ and Foundry 1.3.5 (`anvil` and `cast`) installed, run this command.

```sh
python3 research/rangecall-fork/offline/replay.py inventory --evidence reviewer-inventory.json
```

With only Python installed on macOS or glibc Linux, append `--fetch-foundry` to download verified temporary tools. A Mac took 148 seconds for the inventory choice and a clean Linux container took 55 for cash, starting from extracted source. [Python-only replay and receipts](research/rangecall-fork/offline/README.md#starting-with-python-alone).

Look for `Mined` and `Holder`. A fresh local relayer signs the transaction on the saved Ethereum fork, chain 31337, using the Safe owner’s prior authorization. The relayer pays native gas at 1 gwei in this replay. The Safe goes from **0 WETH and 1,996.239915 USDC** to **0.75 WETH and 643.999172 USDC**. Taking cash and buying the same quantity on the matched ordinary pool leaves 621.969093 USDC. The holder saves **22.030079 USDC before gas**. After a separate redemption the writer finishes **19.777109 USDC behind** a matched ordinary LP at the same closing price. [Compare both signed choices](research/rangecall-fork/SAFE.md#who-accounts-for-the-holders-22030079-usdc-saving) · [Four-minute presenter guide](docs/finalist-demo.md).

Would this buyer have paid the premium? On the selected day, with 10 USDC available in the morning, buying the right saved 20.166329 USDC over buying ordinary spot in two stages. With 500 USDC available early, ordinary spot saved 9.035346 USDC. Both comparisons include gas at the two historical times. [Signed purchases across five venues](research/rangecall-fork/entry-budget/venues/close/README.md).

With 25 USDC available in the morning, the buyer beat both ordinary purchase strategies on seven of 53 eligible dates outside the demo. The writer beat ordinary liquidity on the other 46. In a separate 28-day sample with a 2,000-USDC total budget, either the 10- or 20-bp right could fund 14 orders, compared with 12 for each ordinary policy. The two extra orders depended on cash claims triggered inside v4. All four comparison v3 pools stayed below the cap at those events. [53 eligible offers and a signed counterexample](research/rangecall-reserve/wallet-holdout/README.md) · [28-day funding matrix](research/v4-september/FUNDING.md) · [Signed purchase on September 23](research/v4-september/budget-cap/README.md) · [Cap prices across five pools](research/v4-september/cap-marks/README.md).

A same-day CoW customer spent **1,400 USDC for 0.765171 WETH** and had required at least 0.757277 WETH. We replayed that budget and minimum with a separate Safe. After paying the 3.760085 USDC premium, it had 1,396.239915 USDC left. In the historical v4 pool, taking inventory then spending the balance on spot delivered **0.774193 WETH**. Taking cash then buying all the WETH delivered **0.757329 WETH**. The buyer's actual order arrived 15 seconds before settlement, and its wallet held zero USDC at the morning auction. [Observed order and funding](research/call-demand/cow-buyers/README.md) · [Both signed fixed-budget purchases](research/rangecall-fork/observed-order/safe-budget/README.md).

FloorRange lets an LP reserve a fully funded sale price in exchange for a share of its fees. Across eight modeled weekly positions, the underwriter earned 1.54–1.60 USDC more per week than an ordinary funded buy range, with both portfolios held to the same close. The protected LP averaged 13.23–13.37 USDC less than ordinary liquidity. In the second four weeks its worst week improved by 18.50 USDC. [Weekly ordinary buy orders](research/floorrange-week/standing/economics/late/standing-bid/README.md) · [LP cash alternatives](research/floorrange-week/standing/economics/late/cash-reserve/README.md) · [Prior winners and finalist decision](docs/design-evidence.md#finalist-decision).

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
| RangeCall | 338 passing | `beforeInitialize`, `afterSwap` (0x2040) | 24,495 B |
| FloorRange | 240 passing | `beforeInitialize`, `afterSwap` (0x2040) | 23,469 B |

Both run against the real `PoolManager`, in both token orders, with a static fee, no return-delta permission,
no owner and no price oracle.

The local CREATE2 deployments used 26,472 bytes of initcode for RangeCall and 25,271 for
FloorRange, including their constructor arguments. Their deployed runtimes leave 81 and 1,107
bytes of headroom under the 24,576-byte limit. Each local demo records its deployment transaction
and both byte counts. [Runtime limit](https://eips.ethereum.org/EIPS/eip-170) · [Initcode limit](https://eips.ethereum.org/EIPS/eip-3860).

The full suite has 587 tests, including three shared fixture tests and six V4Quoter integration tests.
The latter compare exact-input and exact-output quotes to executed swaps in both directions and token
orders. They also exercise the swap that closes a RangeCall series at its cap.

## Finalist demo

The Safe already paid 3.760085 USDC for the right. Its decision now is how to obtain exactly
0.75 WETH. The exercise and the ordinary swap clear in one transaction, with separate limits on
physical delivery, the strike and the spot payment. The runner uses the Ethereum deployments of
Safe, Uniswap v4, Universal Router, WETH, USDC and Permit2 on an isolated Anvil fork (chain 31337).
The RangeCall, Safe, orders and receipts are local.

**To make the decision offline**, start from the saved, unspent fork state. Use a checkout or extract the [pinned source archive](research/rangecall-fork/offline/README.md). These commands require Python 3.10+ and Foundry 1.3.5. Choose either route. Each launches its own local Anvil, signs a new Ethereum transaction with a fresh relayer, mines it, and shows the wallet and LP balances. The disposable Safe owner authorized both choices when the checkpoint was prepared.

```sh
python3 research/rangecall-fork/offline/replay.py inventory --evidence inventory-receipt.json
python3 research/rangecall-fork/offline/replay.py cash --evidence cash-receipt.json
```

The archived setup and original owner signatures can also be recreated from scratch. [Checkpoint origin and offline checks](research/rangecall-fork/offline/README.md).

From a fresh directory with Git, Python 3 and Foundry installed, run the following commands. The
first build obtains Solidity 0.8.26 if needed. The fork reads a public Ethereum archive by default.
Press Enter for range inventory plus spot, type `cash` to buy everything on spot, or type `cancel`.
The runner signs the chosen Safe batch on the local fork. Use a new evidence filename for each run.

```sh
git clone --depth 1 --branch codex/uhi11-exercise-and-swap-design \
  --recurse-submodules --shallow-submodules --jobs 4 https://github.com/vexi-v1/uhi11-hooks.git
cd uhi11-hooks
forge build
python3 research/rangecall-fork/run.py --safe --present --evidence safe-demo.json
python3 research/rangecall-fork/run.py --verify safe-demo.json
```

| At the holder’s decision | WETH | USDC |
| --- | ---: | ---: |
| Safe before either route | 0 | 1,996.239915 |
| After exercise and ordinary spot top-up | 0.75 | 643.999172 |
| After claiming cash and buying all 0.75 on the matched ordinary pool | 0.75 | 621.969093 |

The exercise route used 52,409 extra gas in the published sample. At 1 gwei and 1,834.27 USDC/ETH,
its saving was 21.933947 USDC after gas. The seller’s wallet stays still during exercise. A later
redemption pays it 1,810.333464 USDC and zero WETH, including premium and fees. The ordinary LP
received 0.683635 WETH and 576.142859 USDC. Both LP wallets started this decision with
1.000000000000000356 WETH and zero USDC. After withdrawal, the writer held
1.000000000000000356 WETH and 1,810.333464 USDC. The ordinary LP held
1.683634796190046815 WETH and 576.142859 USDC. Both pools use USDC as currency0 and WETH as currency1. November 15 was the only physical exercise in the
14-day historical sample. We chose the larger 0.75 WETH request to exercise the shortfall route.

An anonymous public clone on an Apple Silicon Mac with Foundry 1.3.5 and solc already installed
took **125.7 seconds** with Anvil’s RPC storage cache disabled. Checkout took 47.7 seconds, build
31.7, the signed replay with an immediate Enter 45.6, and offline verification 0.6. This run
verified four purchases and one rejected order. A spot limit one USDC atom too low rolled back the
whole batch and left the right in the Safe. Archive and download speeds affect the time.
[Measured revision](https://github.com/vexi-v1/uhi11-hooks/tree/1b604ab1282b468c90b2f7ffdb365b238896bf9f) · [Matched receipts, limits and gas](research/rangecall-fork/SAFE.md) · [Presenter guide](docs/finalist-demo.md).

Two fresh GitHub-hosted Ubuntu runners reproduced the demo from checkout through offline signature
verification. The inventory-first run took **104 seconds** and the cash-first run **103 seconds**.
Each mined the selected purchase first, restored the starting state for the comparison, and verified
that a tighter spot limit reverted the whole purchase. The signed receipts are available directly
in this repository. [Both transactions and offline verification](research/rangecall-fork/hosted/README.md).

For an existing Safe 1.4.1 holder, the read-only CLI can prepare both legs from a single block
quote for review and signing. In the sample it saved 78,960 gas compared with sending the two
legs separately. [Prepare an unsigned Safe transaction](tools/rangecall-holder/README.md) · [Quoted and executed amounts](research/rangecall-fork/SAFE-PREPARED.md).

A first-time Safe can also bid and close with zero standing token allowances. Limiting each
approval to its transaction reduced the first purchase from three Safe transactions to two and
saved 134,743 gas in the matched replay. A returning buyer with sufficient allowances already
in place used 30,907 less gas with the existing flow. Both obtained the same 0.75 WETH.
[First-purchase balances, allowances and receipts](research/rangecall-fork/allowances/README.md).

### Offline alternative

With the project built, `python3 demo/rangecall/run.py --present` mines a complete 100 BASE example
using two local v4 pools. Physical delivery saves the existing holder 2.091322 QUOTE before gas.
This version took 81 seconds including a fresh checkout and build on the same Mac. The archived
Safe signatures, receipts and token transfers can also be verified without an Ethereum archive.
[100 BASE evidence](demo/rangecall/README.md) · [Local presenter guide](demo/rangecall/PRESENT.md) ·
[Public Ubuntu run with the full test suite and both local demos](https://github.com/vexi-v1/uhi11-hooks/actions/runs/47058064940).

## Compare an LP's choices

[Design and evidence](docs/design-evidence.md) compares the mechanisms with earlier UHI prize recipients
and walks through the buyer, LP and underwriter balances. To reproduce the payoff comparisons from two
local EVM tests, run the following command after initializing the submodules:

```sh
python3 scripts/compare_scenarios.py --downside-weight 0.05
```

RangeCall buyers can [find the first affordable auction second](docs/rangecall/BID-WINDOW.md) for a
signed maximum premium. The read-only tool uses a pinned fork and the actual hook quote.
Before bidding they can also compare that premium with buying the whole order now or spending
just the premium on spot. The tool reports how much WETH each choice leaves to buy and whether
the wallet can fund it. [Pre-bid wallet comparison](tools/rangecall-holder/README.md#compare-purchases-before-paying-the-auction-premium).
Before committing inventory, an LP can compare its own premium for keeping or adding liquidity. The
planner shows how late a bid can arrive and still meet the LP's minimum. An unsold lot pays zero.
[Writer planner and two executed LP claims](docs/rangecall/WRITER-WINDOW.md) · [Check whether both price limits fit the same Ethereum block](research/rangecall-fork/joint/SLOTS.md).
They can also [check how much base a lot could deliver at a chosen price](docs/rangecall/CAPACITY.md)
and see the exact price boundary for their minimum order before bidding.
RangeCall holders can [preview exercise and prepare a transaction](docs/rangecall/RESULT.md#preparing-an-exercise-from-a-wallet).
If their order exceeds the remaining inventory, the [holder comparison](tools/rangecall-holder/README.md)
shows how much the right can deliver, what an ordinary pool would charge for the rest, and whether
taking cash and buying the whole amount would cost less.
If a customer cancels, a funded Safe can also compare collecting cash with exercising and selling
the delivered BASE. The second route credited 21.014380 USDC to the demo Safe, versus 4.408968
for cash alone. Both left its WETH balance unchanged. [Cancellation comparison and signed sale](research/rangecall-fork/order/PLANNED.md).
FloorRange LPs can [preview wallet proceeds](src/floorrange/FloorRangeLens.sol), including fees earned on the
account before a partial exit. The underwriter can [settle and collect its entire remaining claim in one transaction](research/v4-term-replay/README.md). Both previews use current pool state.

An LP with an existing ordinary USDC/WETH v4 NFT can move a chosen portion to a matching FloorRange in one Safe transaction. The signed 1,000-USDC example saved 83,649 gas, left 80.52% of the original liquidity in the NFT, and restored the full position when the destination rejected the deposit. Across eight native-range weekly offers at 26.5916% of future fees, underwriting still lost about 1.65 USDC per offer. [LP migration and rollback](research/floorrange-week/standing/migration/README.md) · [Writer and LP returns at the original NFT ticks](research/floorrange-week/standing/economics/README.md)

## Build and test

Requires [Foundry](https://book.getfoundry.sh/).

```bash
git submodule update --init --recursive
FOUNDRY_PROFILE=common forge test       # fixture smoke test
FOUNDRY_PROFILE=rangecall forge test
FOUNDRY_PROFILE=floorrange forge test
FOUNDRY_FUZZ_RUNS=512 forge test --fuzz-seed 1203  # full finalist test run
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
