# Would the weekly underwriter prefer a funded WETH buy order?

**On the eight original weekly LP positions, underwriting earned 1.54–1.60 USDC more per offer than an equally funded ordinary v4 buy range at the same weekly close.** Both investors kept any WETH they acquired. The writer received fees from a wider trading range. At the same weekly close, the protected LP averaged 13.23–13.37 USDC less than its ordinary LP position. Neither four-week half cleared the LP’s mean and own-worst tests against both ordinary liquidity and a cash sleeve. [Fixed rules](PROTOCOL.md) · [Original LP and cash comparisons](../README.md)

A buyer with a WETH delivery deadline has a different consideration. In the November 12 term the modeled writer received **0.497694 WETH** from the protected LP. From the first swap that touched the ordinary buy range through the writer’s release, the entire historical pool took in only **0.100888 WETH**. Even assigning every incoming wei to the ordinary bid leaves a shortfall of **at least 0.396806760741590417 WETH** at that point. The historical LP held ordinary liquidity. The writer’s delivery assumes it had agreed to move that inventory into FloorRange. [The only swap in those four blocks](https://etherscan.io/tx/0x486fbe716503bb4949925c2c5bec8ee47284cd58d2563e6cd046472be3fb83d5) · [First touched Ethereum block](https://etherscan.io/block/26414510) · [Writer’s modeled exercise block](https://etherscan.io/block/26414513) · [All inputs and withdrawal observations](observations.json.gz)

### Both investors hold the same initial USDC through the comparison

Each week they have the original native lot's required collateral, 890.15–972.63 USDC. At 01:59:11 UTC the writer accepts 39.5916% of fees earned after funding. The other investor puts its whole budget into one 10-tick spacing below the floor in WETH price. It removes the bid one block after the first block ending entirely in WETH, subject to weekly expiry. Ordinary traders can move it back before removal. After exit, each investor holds its WETH, residual USDC and fees without reinvesting. Wealth uses the same week-end mark for both.

| Mean per weekly offer, USDC unless stated | October four | November four | All eight |
| --- | ---: | ---: | ---: |
| WETH principal acquired, total, writer / ordinary | 0.425277 / 0.425490 | 1.075327 / 1.075865 | 1.500604 / 1.501354 |
| Writer principal minus ordinary, at weekly close | −0.128876 | −0.232656 | −0.180766 |
| Writer fees | 3.067275 | 2.144704–2.180408 | 2.605989–2.623841 |
| Ordinary fees, constant price path | 0.604571 | 1.179723 | 0.892147 |
| Writer gas / ordinary gas at historical rates | 1.8905 / 1.9697–2.0089 | 0.2866 / 0.2165–0.2758 | 1.0885 / 1.0931–1.1423 |
| Writer minus ordinary before gas | +2.333828 | +0.732325 to +0.768030 | +1.533077 to +1.550929 |
| **Writer minus ordinary after gas** | **+2.412998 to +2.452209** | **+0.662264 to +0.757231** | **+1.537631 to +1.604720** |
| Writer wealth / ordinary wealth after gas | 962.2158 / 959.7636–959.8028 | 924.3143–924.3500 / 923.5928–923.6521 | 943.2651–943.2829 / 941.6782–941.7274 |
| Protected LP minus ordinary mean wealth, original lower fee endpoint | −16.1369 | −10.3203 | −13.2286 |
| Protected LP minus 3.414368% cash sleeve mean wealth, same endpoint | −16.1139 | −12.1547 | −14.1343 |

Under the fixed-price assumption the same three weeks deliver WETH to both investors. The October 22 bid was briefly all WETH in block 26,263,346. Its automatic removal one block later returned to USDC. At the November 19 exercise the writer's weekly advantage spans −0.0941 to +0.1242 USDC, sensitive to the ordinary exit gas for collecting both tokens. The other seven weeks favor the writer at both measured fee and exit-gas endpoints. At zero ordinary fees the pooled writer advantage rises to 2.43–2.50 USDC per offer. The ordinary bid earns real fees in the comparison model whenever the price trades through its own band.

The existing cash-lending alternative still matters for a writer that wants USDC at release. After gas and forgone Aave income, with the delivered WETH marked **at exercise**, the original writer averaged −1.76 USDC per October offer and +0.20 to +0.23 in November. The funded-bid comparison above marks **both** WETH portfolios at their weekly close and charges each its transaction costs. It does not also deduct the writer's Aave opportunity cost from a comparison in which both investors commit their cash.

### What the price path requires

We replayed all four published event digests, covering 31,346 canonical swap logs before filtering to the funded weekly intervals. Adding liquidity changes the input needed to traverse the same ticks. At each observed crossing we calculate the extra input needed to trade through the new liquidity, with the original directional fee, and credit only the 500-pip LP part to the standing order. Across swaps touching the bid while active the modeled extra input was worth 14,274 USDC at the individual week-end marks, versus 90,622 USDC of gross input observed on those swaps. The prospective limit order was large on particular dates. Fees are before core atom rounding, and neither order flow nor prices would necessarily persist after a new bid arrived.

| Isolated full crossing | WETH principal the new bid would acquire | Total WETH entering the historical pool through writer release | WETH delivered by the modeled writer | Minimum WETH missing from ordinary by writer release under observed inputs |
| --- | ---: | ---: | ---: | ---: |
| October 29 | 0.425490 | 0.425151 | 0.425277 | 0.000126 |
| November 12 | 0.497943 | 0.100888 | 0.497694 | 0.396807 |

On both dates a single historical swap crossed the previously untouched full bid. There were no additional WETH inputs through the writer's exercise block. Fixed-price conversion requires 0.425756 and 0.498255 WETH of gross input for the *new liquidity alone*, respectively. Fixed original input therefore cannot give that modeled full fill at that time. This bound counts every WETH input starting with the entire first touched block and gives the new LP priority over all other liquidity. Subsequent fills, orders placed elsewhere and trader rerouting can change its eventual acquisition.

### Reproduce

The offline comparison reads the signed late 230,358-unit funding observation, the ordinary bid's signed 159,536-unit add and its 129,163 / 136,786 / 191,733-unit quote, WETH and mixed withdrawals. An exit with fee balances in both currencies gets a sensitivity up to the mixed withdrawal meter. One approval per four-week half is included for both. Costs use base fee plus historical median priority fee and the contemporaneous pool price at each investor's own transaction block. The native writer fee endpoints, escrow, protected LP, its ordinary LP and cash-sleeve controls come from the original eight offers. Retention after opening plays no part in selection. [Signed ordinary gas controls](../../../../../floorrange-standing-bid/local/README.md) · [Late funding receipt](../../../../late/receipt.json.gz) · [All eight portfolios and bounds](results.json.gz)

From this directory, run the first command with Python 3.10+ to reproduce both endpoint calculations without network access. The second command checks every canonical swap span and refreshes the hash-pinned opening, removal and terminal StateView observations. It uses a public Ethereum archive; UHI_ARCHIVE_RPC can select another. The last line compares that result to the committed capture.

```sh
python3 compare.py | cmp - <(gzip -dc results.json.gz)
python3 capture.py --cache /tmp/uhi-weekly-bid-archive > /tmp/uhi-weekly-bid-inputs.json
cmp /tmp/uhi-weekly-bid-inputs.json <(gzip -dc observations.json.gz)
```
