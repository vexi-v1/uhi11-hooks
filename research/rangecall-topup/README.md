# Completing a short RangeCall exercise on spot

An existing holder needs exactly 100 BASE. It can exercise for the available BASE and buy the shortfall in an independent ordinary v4 pool, or exercise for cash and buy all 100 there. At tick +600 with one-sixth of the writer’s position enrolled, the first choice saved **1.542739 QUOTE before gas**. When only one BASE atom remained deliverable it cost two QUOTE atoms more, even before gas.

## Two transactions from an ordinary wallet

Both choices consume the same right, receive the same cash claim and end with exactly 100 more BASE. Each starts from the same local parent block, wallet, prepaid premium and approvals. Gas includes both holder transactions when a top-up is needed. The last column uses 1 gwei and 3,000 QUOTE per native token. [Signed EOA transactions and balances](eoa.json)

| Fixture | BASE from the sale / spot | Split debit | Cash plus full spot debit | Split / cash route gas | Split saving after gas (QUOTE) |
| --- | --- | ---: | ---: | ---: | ---: |
| One-sixth sale, tick +600 | 36.308192… / 63.691808… | 101.347015 | 102.889754 | 555,862 / 498,989 | +1.372120 |
| Whole sale, one atom short | 100 − 1 atom / 1 atom | 76.609301 | 81.363709 | 545,833 / 489,072 | +4.584125 |
| Whole sale, original 1.0404 mark | 100 / 0 | 97.166639 | 99.257961 | 471,408 / 489,045 | +2.144233 |
| Whole sale, only one atom deliverable | 1 atom / 100 − 1 atom | 76.906445797344769917 | 76.906445797344769915 | 575,844 / 524,748 | −0.153288 |

At +600 the holder paid **37.041629 QUOTE** gross strike and **67.671994 QUOTE** on spot. Either choice received **3.366608 QUOTE** in cash. Buying all 100 on spot cost **106.256362 QUOTE** gross. The EOA split required 56,873 more gas and broke even at **9.0420 gwei** under the stated exchange rate. With only one BASE atom left, taking that atom cost three QUOTE atoms at strike and reduced spot spending by only one. One atom is 10⁻¹⁸ token units.

The EOA signs the exercise first, then the spot transaction lands one second later in its direct child block, with no intervening trades. A control revokes the spot allowance before exercise. The signed exercise succeeds and the spot leg reverts. The buyer ends with 36.308192 BASE and has consumed the right. The runner checks the ordinary Quoter against signed spot debits, native fees against receipts, both token balances against PoolManager custody, and the writer’s claimable BASE and QUOTE against the physical amount and strike.

## One-transaction wallet

The local research wallet extends the existing fixed-purpose HolderDecision. It checks minimum claim, maximum strike, the exact physical amount, the missing spot quantity and its maximum spend in one transaction. The ordinary benchmark uses the original wallet’s cash-only exercise plus exact-output purchase. [Wallet code](TopupWallet.sol) · [Signed wallet transactions and balances](wallet.json)

| Fixture | Split / cash route gas | Split saving at 1 gwei (QUOTE) | Gas break-even |
| --- | ---: | ---: | ---: |
| One-sixth sale, tick +600 | 512,840 / 467,777 | +1.407550 | 11.4117 gwei |
| Whole sale, one atom short | 502,811 / 457,860 | +4.619555 | 35.2562 gwei |
| Whole sale, original mark | 474,652 / 457,833 | +2.040865 | 41.4476 gwei |

At +600, a spot limit one QUOTE atom below the actual cost reverted the entire signed order. The wallet kept its right and both token balances. The owner paid **530,113 gas** and the receipt contained zero logs. Deploying this fixture, funding it, moving the right and approving both spenders required **846,197 additional gas**, excluded from the existing-wallet comparison. This fixture targets series 1 and one pool. Production wallet integration and adoption remain unmeasured.

For an existing EOA holder that already has both approvals, creating this dedicated wallet for
the +600 order would cost **1.037405 QUOTE more** than taking cash and buying the whole amount
from that EOA at 1 gwei and 3,000 QUOTE/native. This compares the same received 100 BASE:
846,197 setup plus 512,840 execution gas on the new wallet versus 498,989 on the prepared EOA.
At these prices the entry cost outweighs the token saving. The [393-day size sensitivity](../requested-quantity/README.md#when-a-smaller-lot-needs-an-ordinary-spot-top-up)
shows how often the smaller lot could have needed a top-up on the historical fixed exercise rule.

## Reproduce

With Python 3.9+ and Foundry installed, initialize the pinned submodules and run either command from a checkout of commit `c5a04ce`: the runners reuse the sizing fixture, which deploys the hook as it was before the escrowed floor (nine constructor arguments, `receipt(uint256)` on the hook), so the deploy reverts on later commits. Both build the required default artifacts; the research wallet compiles separately in a temporary directory. The runners locate the checkout from their own files, so absolute script paths work from any directory.

```sh
git submodule update --init --recursive
python3 research/rangecall-topup/eoa.py
python3 research/rangecall-topup/wallet.py
```

The runners create fresh local Anvil chains (31337), sign via private Unix sockets and print JSON. Token amounts in JSON are raw 18-decimal integers. The setup reuses the midpoint Dutch bid, total 50,000 sell-range liquidity at ticks +200/+690, 500,000 background liquidity and 500 ppm fee. Twin pools reach the same closing price. The 1.0404 mark, +600 case and stale minimum come from the published studies. The last-atom control applies the same integer inventory formula at the final price allowing one atom. These fixed paths compare taking the maximum available with taking zero. The cash-only route requires a positive claim. [Sizing fixture](../rangecall-sizing/README.md) · [Guarded demo and stale fill](../../demo/rangecall/README.md)
