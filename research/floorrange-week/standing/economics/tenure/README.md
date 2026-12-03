# Could the prior week identify LPs worth insuring?

Looking only at each selected LP's previous seven days, five of the eight weekly offers met the liquidity rule at opening. All five had enough ordinary liquidity through the date the floor would actually release. Even with this supply screen, a writer at the posted 26.5916% fee share lost **1.5014 USDC per scheduled week**, or **2.4023 USDC per accepted offer**, after gas and foregone Aave interest. Keep the selection rule as an experiment. [Decision fixed before measuring prior tenure](PROTOCOL.md) · [Prior block hashes and every intervening change](selection.json) · [Economic results](results.json)

| Weekly openings, all scheduled dates | Accepted | Writer net per scheduled week | Covered LP less full ordinary at week end | Covered LP less cash sleeve at week end |
| --- | ---: | ---: | ---: | ---: |
| Oct 8–29 | 4 / 4 | −2.790 | −15.139 | −15.116 |
| Nov 5–26 | 1 / 4 | −0.213 | +4.730 | +2.896 |
| All eight | 5 / 8 | −1.501 | −5.204 | −6.110 |

Values are USDC per scheduled 1,000-USDC lot using the low fee endpoint. The protected strategy kept the full ordinary LP whenever the rule skipped an offer. The writer kept its outside yield on those dates and incurred no incremental cost. At the more conservative comparison of low protected fees against high control fees, the pooled LP trailed the full ordinary mean by 5.372 USDC and the cash sleeve mean by 6.272. It improved the worst common-date LP outcome by 18.921 against full ordinary and 15.094 against the sleeve. If ordinary and protected LPs both exited when the floor was exercised, the protected strategy trailed the cash sleeve on both mean and worst wealth. The original protocol required both parties' criteria to pass.

**What the LP knew at the opening.** The same NFT qualified on all four October dates. Its ordinary owner ultimately withdrew during the October 29 term, after the native policy would already have exercised. The rule classified four full-week stays correctly, also accepted that early withdrawal, and skipped one full-week stay (November 26). For retention to the policy's actual release, it accepted five stays, skipped two other stays, and correctly skipped the only position withdrawn before release. First-use approvals moved to Oct 8 and Nov 12. The five dates selected by prior tenure differ from the [five retrospectively retained through expiry](../README.md). These observations measure one historical pool and the same capital across multiple dates. No owner agreement, competing writer or future performance was observed.

## Reproduce

The first command recalculates the policy directly from the included weekly observations. The remaining commands can rebuild the selection with an Ethereum archive and Foundry's `cast`. The capture also runs from a populated cache without network access.

```sh
p=research/floorrange-week/standing/economics/tenure
python3 "$p/compare.py" | cmp - "$p/results.json"
python3 "$p/capture.py" --cache /tmp/uhi-week-standing > /tmp/uhi-native-tenure.json
cmp "$p/selection.json" /tmp/uhi-native-tenure.json
```
