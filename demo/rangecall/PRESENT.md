# Offline 100 BASE demonstration

**I own a RangeCall and need 100 BASE. Should I take physical delivery or take cash and buy on spot?**

Use the repository root with the pinned submodules, Foundry, solc 0.8.26 and Python installed.
The command starts a disposable Anvil chain, deploys both v4 pools and waits for the presenter
before mining the successful exercise branch. Token amounts below refer to the demo's 18-decimal assets.

```sh
python3 demo/rangecall/run.py --present
```

| Elapsed | Screen | Suggested narration |
| --- | --- | --- |
| 0:00–0:25 | Buyer and LP | “I bought a right over the base an LP is selling on Uniswap. Its range kept serving traders, so some inventory is already gone. I need 100 base now. Should I exercise for those tokens or take the cash claim and buy them on spot?” |
| 0:25–0:55 | Run the command. Show the right, premium and current quote. | “The LP puts 1,198.0161 base into the same range as our plain LP. The buyer pays 6.1111 quote for one transferable right. Both pools then trade to the same price. By now part of the inventory has sold. I set a minimum delivery of 100.” |
| 0:55–1:40 | Press Enter. Highlight the buyer's signed transaction and wallet. | “One exercise delivers exactly 100 base. The strike costs 102.0200 quote. Inventory already sold earned a 4.8534 cash claim, so my wallet pays 97.1666 net. You can see base go from zero to 100 and quote from 243.8889 to 146.7223. A short fill would revert and leave me the right.” |
| 1:40–2:15 | Show what the seller actually receives. | “The writer's wallet doesn't change at the buyer's signature. Its claim is fixed, and the later redemption pays 615.1075 base and 601.0435 quote including premium. The plain LP withdraws 715.1075 base and 497.7658 quote. The writer gave up 100 base for 103.2777 additional quote. At the closing mark it is 0.7623 quote behind the plain LP.” |
| 2:15–2:55 | Highlight the exact-output spot receipt. | “What if I'd skipped the auction and bought the same 100 tokens at that moment? On the branch where I skip the bid, my wallet has all 250 quote until the swap. I finish with 100 base, 145.8886 quote and no right. Buying and exercising finishes with the same 100 base, 146.7223 quote and no right. The difference before gas is just 0.8336 quote. Extra transactions can easily use that up.” |
| 2:55–3:30 | Show the holder's alternatives and the no-exercise case. | “I can also take cash and buy 100 on spot. My ordinary wallet did that in two transactions for 99.2580 quote. A smart wallet can batch both steps. Physical delivery cost 97.1666 quote, saving 2.0913 before gas in either wallet. If I'd known at the auction that I needed the tokens for sure, buying spot then would have cost only 100.0700. I'm paying for the choice. If I never exercise and the cap is never reached, I lose my premium.” |

**What the recording proves.** The exercise is one signed transaction on a fresh local chain.
The auction bid, LP redemption and actual spot purchase have their own receipts. The spot control is
run from the matched starting state so it cannot move the LP withdrawal baseline. A buyer who
already owns the right can also close for cash and buy on spot; the control exercises that cash-only right and executes the 100-base spot purchase. If the LP has
already sold out at the cap, settlement is in cash and no physical supply remains. The complete no-bid comparison starts from the same pre-auction wallet. Both alternatives acquire the 100 BASE at the later decision time.

Use the presenter’s own narration. The official video limit is under five minutes and AI voices are
prohibited. This cue sheet leaves thirty seconds within the team's four-minute limit. Running
`python3 demo/rangecall/run.py --json` saves machine-readable evidence to stdout.

[Verified transactions and balances](README.md) ·
[Finalist choice and prior winners](../../docs/design-evidence.md#finalist-decision) ·
[Alternate FloorRange demonstration](../../docs/floorrange/DEMO.md).
