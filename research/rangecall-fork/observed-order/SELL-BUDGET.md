# How much WETH could the buyer receive for 1,400 USDC?

The actual CoW sell order spent **1,400 USDC** for **0.765171137863897650 WETH**. Its signed minimum was **0.757276858299182323 WETH**. At the preceding block, spending the same 1,400 USDC across the morning RangeCall premium and a later exercise plus spot purchase delivered **0.774206646672683047 WETH** on a private fork. Ordinary spot delivered **0.765337356017555703 WETH** in its own signed fork transaction. The extra **0.008869290655127344 WETH** measures one historical outcome before gas. [Ethereum settlement](https://etherscan.io/tx/0xbabef634fab6d7daacef674b4c616d905545b07dd5b28abecfcffd377a19e3b9) · [Original instruction and wallet transfers](../../call-demand/cow-buyers/README.md) · [Prespecified comparison](SELL-BUDGET-PROTOCOL.md)

| Ethereum market observation | Ordinary spot | Holder with 1,400 USDC at exercise | Premium included in 1,400 USDC |
| --- | ---: | ---: | ---: |
| Settlement parent 26,419,988, 11:04:59 UTC | 0.765337356017555703 | 0.776262416891167732 | 0.774206646672683047 |
| Settlement block close 26,419,989, 11:05:11 UTC | 0.765124158816917321 | 0.776253188096808410 | 0.774198141209287498 |

Each entry measures WETH. We asked the official Quoters for one direct USDC → WETH swap in each of five existing pools, using exact input and canonical block hashes. The largest ordinary quote came from v3 fee tier 100 on the parent and tier 500 at the settlement close. Both smaller tail orders selected tier 100 at both blocks. The actual CoW fill exceeded the second ordinary quote by 0.000046979046980329 WETH. The two snapshots bracket the transaction. A solver can source other liquidity or split an order. [All 30 quotes and parent receipts](sell-budget.json.gz) · [Uniswap v3 QuoterV2](https://github.com/Uniswap/v3-periphery/blob/main/contracts/lens/QuoterV2.sol) · [Uniswap v4 Quoter](https://github.com/Uniswap/v4-periphery/blob/main/src/lens/V4Quoter.sol)

The local term delivered **0.750033424724760461 WETH**. Its **1,354.774355 USDC** strike and **2.748025 USDC** claim gave a net inventory cost of **1,352.026330 USDC**. The holder with a fresh 1,400 USDC at exercise could therefore spend **47.973670 USDC** on spot. That branch paid the **3.760085 USDC** premium earlier and replenished it with a separately recorded funding transfer. The buyer committing just 1,400 USDC across the whole day could spend **44.213585 USDC** on spot. Each route uses the full specified budget. [Transactions and token deltas](sell-budget.json.gz)

At the parent block, even a perfect split among all five pools combined with any partial exercise could add at most 0.000180 USDC of WETH over this full-inventory result. [Intermediate quantities and a bound for all allocations](allocation/README.md)

## What the wallet had to sign

On private chain 31337, the ordinary branch starts with 1,400 USDC and buys WETH. Both holder branches sign the original bid at its scheduled second. At the decision they each sign one Safe transaction that consumes the right and spends the remainder at the historical v3 pool. The exercise minimum equals the entire quoted inventory. The router minimum equals the historical signed order's minimum less that inventory. All three payments agree with the exact-input Quoter, the canonical pool's Swap event and the Safe's token transfers down to the wei. The settlement block close is a quote-only sensitivity check. The new hook uses equal-depth scripted v4 twins at the archived opening, bid and decision marks. [Fork setup](signed.py) · [Verification](sell-budget.py)

The published receipts used **184,199 gas** for ordinary spot, **324,121** for the earlier bid, and **570,094** for the full-day buyer's settlement. With the fork's 1 gwei gas price and ETH valued at one WETH, subtracting incremental gas leaves **0.008159274655127344 WETH** of the full-day advantage over ordinary spot. The difference reaches zero at **12.4917 gwei** under these gas counts. The owner supplies gas outside the USDC budget. Setup and approvals are already in place. The real order used a solver-paid transaction. Its signed fee and Trade-event fee were zero, and the API separately reports 0.304056 USDC executed fee. Wallet transfers already capture the full 1,400 USDC debit. [Historical accounting](../../call-demand/cow-buyers/README.md) · [CoW order book](https://api.cow.fi/mainnet/api/v1/orders/0xf475b9d43b058818e8e672868361b8f419379386ba444bc34de0e8c5b7bf1d3e2fcbd7ae7f2e84e7b69618d069625c957309daa16af998d3)

Two signed controls share the full-day execution's parent state. Raising the minimum to one WETH wei above the best attainable output caused the router to revert. Asking the same funded Safe for one additional USDC atom failed in the USDC transfer. Both had reached the inner exercise, and both rolled back the right, Safe nonce, hook receipt, allowances, Safe and hook token balances, and spot pool balances and price. Each outer sender paid gas.

The real buyer held zero USDC at the 01:59 auction. The order verifies a later WETH purchase. It leaves the earlier funding decision, the value of reserving this inventory and the writer's willingness to sell at the observed premium unresolved. [Wallet chronology](../../call-demand/cow-buyers/README.md)

## Reproduce

To verify the customer's public order and make a new private purchase with the same signed 1,400-USDC budget, run this command from a built checkout. It also verifies the separately signed LP redemptions at the same mark. With an empty RPC cache and Foundry artifacts already present, one run took **47.90 seconds** from public verification to the wallet comparison. Omitting `--mine` verifies the saved transactions.

```sh
python3 research/rangecall-fork/observed-order/review.py --sell-budget \
  --cache /tmp/uhi-cow-review --mine /tmp/uhi-fresh-sell-budget.json.gz
```

From the repository root, Python 3 and Foundry `cast` and `anvil` can verify the stored transactions offline. The second run also needs pinned submodules, Forge artifacts and an Ethereum archive serving the two original blocks.

```sh
study=research/rangecall-fork/observed-order
python3 "$study/sell-budget.py" --verify "$study/sell-budget.json.gz"
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 "$study/sell-budget.py" --mine /tmp/rangecall-sell-budget.json.gz --cache /tmp/rangecall-exact-input-cache
```

The live run signs only with disposable private-fork accounts. Fresh runs reproduce token quantities and outcomes. Random signatures and calldata may change gas by a few units.
