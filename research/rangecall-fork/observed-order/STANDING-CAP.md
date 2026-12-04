# What the funded November 12 limit buyer could collect

The selected CoW owner had placed a 1,500 USDC / minimum 0.75 WETH limit order on October 15. It received **0.750355990181121759 WETH** in the November 12 settlement at 14:18:47 UTC. On a private fork, independently funded wallets bought the original approximately 1 WETH RangeCall lot at 01:59:11, paying **4.364196 USDC**. At 12:51:59 the observed v4 price passed the range's low tick and funded a **51.995775 USDC** claim. By the order's execution the market had returned above the range. The hook had zero remaining v4 liquidity and **zero WETH to deliver**. The direct wallet and a Safe could each sign its own claim, receive the full USDC amount and burn the right. [Original order and evidence](../../call-demand/cow-buyers/bid-window/README.md) · [Public CoW fill](https://etherscan.io/tx/0xa663af6df5ca34c6b2f957f1c2f5467e4ba265c2552739d72247b7dc63566edd)

The original 20 bp auction used ticks **199350–199840** and 1,891,956,322,069,508 liquidity units. The previously published cap-order example uses the same historical cap observation and a smaller 197960–198440 position. Its 1.258477 USDC claim belongs to that smaller lot. [Earlier cap-order fixture](../cap-order/README.md)

| Proceeds at the same cap mark | WETH | USDC |
| --- | ---: | ---: |
| Ordinary v4 LP with identical liquidity | 0 | 2,149.561504 |
| RangeCall writer, including premium | 0 | 2,101.929925 |
| Writer minus ordinary LP | 0 | **−47.631579** |

Both LPs received the same **1.074780 USDC** of swap fees along the matched private pool path. Their proceeds differ by premium less holder claim. The ordinary control withdraws at the cap, so the comparison ends its exposure at the same price as the hook. The existing holder's subsequent cash withdrawal leaves its WETH balance unchanged. The official PoolManager USDC credit left after writer redemption falls from 51.995775 to zero.

The native buyer starts with zero hook allowance. Its approval permits at most 10 USDC for the bid. The independent Safe starts with existing approvals. Each route starts from the same pre-bid snapshot and receives 10 USDC in disposable funds. In the saved run the direct buyer spent 55,558 gas to approve, 292,995 to bid and 77,269 to claim, totaling **425,822 gas**. With standing approvals the Safe spent 324,177 gas on its bid and 108,409 on its claim. Safe creation and test funding are outside purchase costs. This experiment replays the opening, bid, first cap and order-parent marks at their term-relative seconds. Gas and swap fees belong to the private executions. The public record identifies the CoW order signer. Every counterfactual RangeCall signature belongs to a disposable local account. [Signed routes and both LP withdrawals](standing-cap.json.gz)

From the repository root, verify without an Ethereum archive or recreate a new signed private-fork run.

```sh
python3 research/rangecall-fork/observed-order/standing_cap.py --verify research/rangecall-fork/observed-order/standing-cap.json.gz
FOUNDRY_PROFILE=default forge build
python3 research/rangecall-fork/observed-order/standing_cap.py --out /tmp/nov12-standing-cap.json.gz
```
