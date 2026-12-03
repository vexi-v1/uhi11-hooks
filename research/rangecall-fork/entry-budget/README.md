# How much cash would an ordinary buyer have needed at entry?

With a **10 USDC** entry limit, ordinary spot cost **22.079578 USDC more** than
RangeCall to secure 0.75 WETH on the filmed November 15 path, before gas. With
**500 USDC** at entry, ordinary spot cost **6.604500 USDC less**. In both cases
the Safe spent exactly its limit in the first trade and purchased the remaining
WETH at the fixed closing price. These spending limits were selected for this
study. [Protocol](PROTOCOL.md) · [Original purchase and ordinary controls](../SAFE-ENTRY.md).

| Same buyer and 0.75 WETH target | USDC paid at entry | WETH bought at entry | USDC paid at close | Total token cost (USDC) | Total including gas (USDC) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Wait for spot | 0 | 0 | 1,378.679790 | 1,378.679790 | 1,379.023333 |
| Buy the RangeCall right | 3.760085 | 0 | 1,352.240743 | 1,356.000828 | 1,357.640551 |
| Buy spot with the paid premium | 3.760085 | 0.002164525 | 1,374.694267 | 1,378.454352 | 1,379.140444 |
| Buy spot with 10 USDC | 10 | 0.005756537 | 1,368.080406 | 1,378.080406 | 1,378.766462 |
| Buy spot with 500 USDC | 500 | 0.287634354 | 849.396328 | 1,349.396328 | 1,350.084000 |
| Buy the entire order immediately | 1,305.171413 | 0.750000000 | 0 | 1,305.171413 | 1,305.546988 |

The common Safe started with 2,000 USDC. The 500 USDC route retained 1,500 USDC after
entry. A 2,000.000001 USDC limit was clamped to the wallet and target, leaving
694.828587 USDC after buying the whole order. At the pre-bid parent's displayed
3.763095 USDC ask the ordinary Quoter returned 0.002166257839964270 WETH; the signed
next-block bid cost 3.760085 USDC. The ordinary premium-sized control uses that
realized payment. All six rows have the same terminal WETH balance. Gas uses the
measured Safe transaction receipts, 1 gwei and the 1,834.265489 USDC/WETH close mark.
The Safe already held the required approvals. The table excludes common funding and
setup, financing costs and gas borne by the separate price-moving trader.

## The observed path's crossover

**385.119174 USDC** was the smallest initial spot budget that beat the option's token
cost. Two signed two-trade controls establish the one-atom crossing:

| Entry spend (USDC) | WETH bought at entry | Closing top-up (USDC) | Total token cost (USDC) |
| ---: | ---: | ---: | ---: |
| 385.119173 | 0.221581754452816121 | 970.881655 | 1,356.000828 |
| 385.119174 | 0.221581755028160223 | 970.881653 | 1,356.000827 |

The arithmetic uses Uniswap v4's exact-input sizing and conservative exact-output
rounding, checked against each signed swap and the official Quoter. StateView's tick
bitmap, starting square-root price and active liquidity show that even the full
0.75 WETH swap at either mark stays in a single swap step. For an interval of budgets
from A to B, the entry cost at A plus the closing cost at B lower-bounds every total
inside it. Entry spend can only rise with the budget and the required top-up can only
fall. The integer search checks 887 intervals to rule out all 385,119,174 smaller
raw USDC budgets, including zero. [Cost calculation](cost.py).

Gas moves the crossover. With their own signed gas, the 368 USDC strategy still
cost **0.038412 USDC more** than the option. The 369 USDC strategy cost **0.019447
USDC less**. Holding staged gas fixed at the 500 USDC route's 374,903 gas and
option gas at its measured 893,940 yields **368.663886 USDC** as the first
modelled budget cheaper including gas. Transaction data and signatures change
gas at individual budgets. The after-gas threshold depends on that fixed-gas
assumption and the known closing price.

The live signed trades use a new hookless v4 twin, the deployed Ethereum
PoolManager, Universal Router and real USDC/WETH contracts on private chain 31337.
The early trade affects its own pool. A separate trader then brings the pool to
the same observed closing mark before the top-up. That trader spent 20,944.588987
USDC on the 10 USDC branch and 20,454.588987 on the 500 USDC branch. Start and
close marks come from Ethereum; ordinary fills, competing paths and WETH delivery
were executed locally. The comparison says how this realized route priced the
buyer's liquidity constraint. Actual buyers’ capital budgets, willingness to pay, and results on other price paths remain open.

The public pre-bid CLI accepts the same entry spending limit in raw QUOTE units. A fresh fork replay calls it for zero, the ask, the paid premium, 10 and 500 USDC, the full spot price and a limit above the wallet balance. For all seven it checks the pinned budget, early WETH purchased and amount left to source against the ordinary pool. [Wallet command](../../../tools/rangecall-holder/README.md#compare-purchases-before-paying-the-auction-premium)

## Reproduce

With Python and Foundry, verify the archived signatures, calldata, PoolManager
swaps, USDC/WETH transfers, Safe and owner identities, balances and fee arithmetic
offline. The output includes raw units for the full comparison.

```sh
study=research/rangecall-fork/entry-budget
python3 "$study/replay.py"
```

For a fresh, isolated replay, initialize the pinned submodules, compile the
artifacts and use an Ethereum archive serving the stated November close. Set
`UHI_ARCHIVE_RPC` to override the default endpoint. The fork uses disposable new
signers, which can slightly change gas.

```sh
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 "$study/replay.py" --mine /tmp/entry-budget-new.json.gz
python3 "$study/replay.py" --verify /tmp/entry-budget-new.json.gz
```
