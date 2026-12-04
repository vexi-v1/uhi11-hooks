# Can a holder combine cash exercise and spot in one transaction?

**Yes.** A contract wallet holding the RangeCall exercised for cash and bought exactly 100 BASE from the matched hookless pool in one owner-signed transaction. It used **16,334 less gas** than the same wallet's guarded physical exercise. Physical exercise still cost the holder **2.091321957440959421 less QUOTE** before gas on this price path.

| Same wallet, same starting block | Guarded physical exercise | Cash exercise + exact-output spot |
| --- | ---: | ---: |
| Externally signed transactions | 1 | 1 |
| Delivery to wallet | 100 BASE | 100 BASE |
| Cash claim | 4.853393356173407050 QUOTE | 4.853393356173407050 QUOTE |
| Net QUOTE paid at decision | 97.166638633220006748 | 99.257960590660966169 |
| Gas used | 474,145 | 457,811 |

The wallet began with one right, zero BASE and 243.888917788869849267 QUOTE. After either decision it held zero rights and 100 BASE. Its ending QUOTE balance was 146.722279155649842519 on physical exercise and 144.630957198208883098 after cash plus spot. The spot swap charged 104.111353946834373219 QUOTE including the fee and impact. Both branches verify the same cash claim, exercise price, sender, recipient wallet, nonce, timestamp, base fee and block parent. Each receipt had status 1 and was the only transaction in its block. [Signed raw transactions, receipts and balances](receipts.json)

| Local Anvil transaction | Hash |
| --- | --- |
| Physical | `0x0b8605d0ca9058eef4985a09283cbaaba64f1170e26cb566cc5f51318cad27f9` |
| Cash plus spot | `0x324a747c3908b4d253953f8f711abf60cbbbf4190addd2c00a1b8001d52742fd` |

**Gas headroom.** At an illustrative 3,000 QUOTE per native token, the physical route's token saving covers its 16,334 additional gas up to **42.6783 gwei**. At 1 gwei it retains **2.042319957440959421 QUOTE** after the gas difference. The ordinary EOA control still used 471,408 gas for direct physical exercise versus 350,952 + 138,093 = 489,045 gas for two separate transactions. That 17,637-gas saving applies to the EOA control. Wallet bytecode, routing, allowances and prices can change the comparison. [EOA control](../../demo/rangecall/README.md)

The owner funded a fixed-function fixture and transferred it one already-purchased right before the common snapshot. Deployment used 431,251 gas, moving QUOTE used 46,516, and moving the right used 32,628. Separate owner-signed transactions preapproved the hook (48,741 gas) and router (48,796 gas). These setup costs and the earlier premium are excluded from the decision table. A holder with only a hook allowance would need to authorize the router for this cash-plus-spot route. The wallet permits only its owner to call either purchase path for series 1, plus two fixed-spender approvals. It has no arbitrary dispatch and is a test fixture.

From the repository root, run the command below with the same Foundry and Solidity 0.8.26 prerequisites as the ordinary demo. Add `--json` to emit both signed envelopes and full receipts. The command recompiles the wallet in a temporary folder and mines on a disposable local Anvil only. [Comparison script](compare.py) · [Fixture source](HolderDecision.sol)

```sh
python3 research/rangecall-wallet/compare.py
```
