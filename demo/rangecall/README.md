# Mine a guarded RangeCall exercise

A buyer needs 100 BASE at the current pool price. What does it cost to exercise a previously purchased RangeCall, and what would the same 100 BASE cost on the spot market? This demo mines both transactions from the same parent block, then shows what the RangeCall writer and a plain LP can each withdraw.

With the submodules initialized, Foundry and Solidity 0.8.26 installed, and Python 3 available, run from the repository root.

```sh
python3 demo/rangecall/run.py --present
```

Press Enter after the two quotes appear to sign and mine the guarded exercise. For unattended playback, run `python3 demo/rangecall/run.py`. For exact integers, signed transaction inputs, receipts, gas and ERC-20 balances, run `python3 demo/rangecall/run.py --json`. The runner builds offline and starts a private Anvil chain on localhost with disposable accounts and an IPC socket. Cached runs took about 1.7 seconds each, plus any time spent at the prompt.

## The buyer's decision

Both Uniswap v4 pools start at the same price with the same 0.05% swap fee, identical background liquidity and identical 1,198.016133099329708316 BASE deposits in ticks 200–690. The buyer pays the auction premium. A trader then moves both pools to approximately 1.0404 QUOTE per BASE. The runner checks the two Swap events agree on input, output, active liquidity and ending price.

| Buyer pays for 100 BASE | QUOTE |
| --- | ---: |
| Actual exact-output spot purchase on the hookless pool, including fee and price impact | 104.111353946834373219 |
| Auction premium already paid | 6.111082211130150733 |
| Gross strike payment | 102.020031989393413798 |
| Cash claim received | 4.853393356173407050 |
| Net payment in the guarded exercise transaction | 97.166638633220006748 |
| Total RangeCall cost, including premium | 103.277720844350157481 |
| Spot minus RangeCall, before gas | **+0.833633102484215738** |

The spot purchase moves the pool price as it fills the order. The pretrade midprice values 100 BASE at approximately 104.04 QUOTE. The receipt records the buyer's actual debit of 104.111353946834373219 QUOTE. The runner takes an EVM snapshot, mines the signed exact-output swap, checks the wallet and the v4 Swap event, and restores the exact parent block before mining the signed exercise. The alternative first transactions use the same buyer nonce, starting balances, execution timestamp, base fee and fixed 1 gwei local gas price. This also preserves the untouched plain range for the writer comparison.

| Buyer gas measured from receipts | RangeCall | Spot |
| --- | ---: | ---: |
| Prior bid | 275,390 | 0 |
| Buy 100 BASE | 493,530 | 138,093 |
| Total with existing allowances | 768,920 | 138,093 |
| One first-use QUOTE approval | 46,487 | 46,487 |
| Total with first-use approval | 815,407 | 184,580 |

The buyer approves the hook once for both bid and exercise, or approves the official v4 test router once for spot. The fixture uses unlimited ERC-20 allowances and the measured router implementation. Each route is charged only its own approval. Pool deployments, the trader's common price move and subsequent LP withdrawals are outside the buyer's cost. Gas usage comes from local receipts. Gas price and the quote/native exchange rate below are illustrative inputs.

The lifecycle difference is **630,827 additional gas**. The 0.833633 QUOTE advantage before gas covers up to **0.440497 gwei at 3,000 QUOTE per native token**, or **1,321.49 QUOTE per native token at 1 gwei**. At 1 gwei and 3,000 QUOTE per native token, **spot costs 1.058847897515784262 QUOTE less** including gas. The formula subtracts `630,827 × gas price in native tokens per gas × QUOTE per native token` from the pre-gas difference. Additional chain-specific data charges and funding costs are outside this calculation.

### If the customer already owns the right

The holder can exercise for cash alone and then buy 100 BASE on spot. The runner mines both transactions on a separate snapshot branch. Cash-only exercise delivers **4.853393356173407050 QUOTE**, exactly the same claim as physical exercise, and consumes the right. The following spot trade delivers the same 100 BASE at the same 104.111353946834373219 QUOTE cost. Both strategies therefore end with 100 BASE and no outstanding right.

| Existing holder's route | Net QUOTE paid from the decision point | Gas |
| --- | ---: | ---: |
| Exercise for 100 BASE, net of cash claim | 97.166638633220006748 | 493,530 |
| Exercise cash only, then buy 100 BASE on spot | 99.257960590660966169 | 373,074 + 138,093 = 511,167 |
| Advantage for physical exercise | **2.091321957440959421** | **17,637 less** |

This comparison treats the earlier premium and bid gas as sunk on both paths. Buying spot at opening would carry BASE exposure for the intervening period. A path that leaves too little inventory for the 100 BASE minimum would revert the guarded exercise.

## The writer's proceeds

The exercise settles the original range in one transaction and makes the writer's proceeds redeemable. The LP's wallet changes on redemption. On the exercise branch the comparison LP withdraws its actual range from the hookless pool at the same closing price. The runner checks both sets of wallet transfers.

| Account or entitlement | Immediately before exercise | Immediately after exercise |
| --- | --- | --- |
| Holder wallet | 0 BASE + 243.888917788869849267 QUOTE | 100 BASE + 146.722279155649842519 QUOTE |
| Writer wallet | 801.983866900670291684 BASE + 0 QUOTE | 801.983866900670291684 BASE + 0 QUOTE |
| Writer entitlement | Active range and 6.111082211130150733 QUOTE in claimable premium | 615.107539176110524758 BASE + 601.043499089644361832 QUOTE redeemable, including premium |

| Actual withdrawal | BASE | QUOTE |
| --- | ---: | ---: |
| RangeCall writer | 615.107539176110524758 | 601.043499089644361832 |
| Matched plain LP | 715.107539176110524758 | 497.765778245294204351 |
| Writer minus plain LP | −100 | +103.277720844350157481 |

At the closing pool price, the writer finishes **0.762279 QUOTE below the plain LP** before gas. The writer comparison uses the price at withdrawal. The buyer's spot comparison includes the fee and price impact of actually buying 100 BASE.

The [example receipt](example-receipt.json) contains both signed local transaction inputs, the full receipts and the common parent block hash. The guarded exercise mined in block **32** with status **1** and hash `0x2bd3a057df6a11b5c4ca716ce94f6b2a044a31aff8a713c49f8cd7e3c41c021d`. The spot transaction on the alternative branch mined with hash `0xd028aab7daf25c3273a17c6dae5b2903615cc5839e21c39488101484192e74d3`. Fresh Anvil instances generate their own randomness for block headers. The transaction hashes, token amounts and gas usage reproduced across two independent runs.
