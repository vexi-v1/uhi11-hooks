# FloorRange in under four minutes

**Can an LP still get quote when its range has turned entirely into the falling token?**

Use the repository root with the pinned submodules, Foundry, solc 0.8.26 and Python installed.
Show the command and its output in a terminal. It mines a fresh chain locally. The mock ERC-20s have
18 decimals. A new run produces a new signed transaction hash.

```sh
python3 demo/floorrange/run.py --present
```

| Elapsed | What to show | What to say |
| --- | --- | --- |
| 0:00–0:25 | The opening question. | “Two LPs each start with 41.1282 base and 41.1282 quote. They choose the same range. One would rather give up some fees than have to sell all that base into a drawdown.” |
| 0:25–0:55 | Run the command. Point to the deposit and winning auction. | “An underwriter locks 77.2514 quote for the right to 26.5% of the fees earned by this position. Both v4 pools trade the same quantities along the same path. Both have liquidity beyond the comparison range.” |
| 0:55–1:40 | Highlight the protected LP's signed exercise hash and its quote balance. | “Base has fallen from 1 to 0.75. The LP signs once. The hook removes the LP's liquidity, delivers 84.0205 base against escrow and pays 77.2514 quote for it. The wallet also receives its share of fees. Its proceeds are worth 77.3807 quote at the closing price.” |
| 1:40–2:15 | Show the plain LP's withdrawal on the adjacent line. | “Another LP withdrew in the same block with the same position and fees before the split. It receives mostly base, worth 63.1912 quote in total. An actual one-base sale after both exits clears at 0.747685 quote in either pool. That sale includes fee and price impact. The position totals use the common 0.75 mark.” |
| 2:15–2:50 | Show the underwriter's wallet, recorded inventory and final claim. | “The 14.1894-quote difference comes from the other side. The transaction records the base the underwriter bought. Its wallet receives the base and fees when it claims. At 0.75 its proceeds are worth 63.0620 quote against 77.2514 locked.” |
| 2:50–3:25 | Show the flat and rebound rows from the scenario results. | “In a flat market the protected LP pays away some fees. After exercise it misses a rebound on the base it sold. The underwriter needs enough fee income to cover the risk, gas and its cost of funds. The contract proves who pays. A competitive auction still needs real bidders.” |

Press Enter once after explaining the live exercise quote and again after showing the balances. Drop
`--present` for an unattended run. The official video limit is under five minutes and the organizer
prohibits AI voices. The timing above allows the presenter to record in their own voice.

The highlighted transaction is the protected LP's call to `exercise`. Deployment, auction funding,
the control LP's withdrawal, final collection and the one-base depth check each have their own receipt.
Use `--evidence /tmp/floorrange-demo.json` with a new filename to retain the signed bytes, all mined
receipts, both token balances, booked underwriter proceeds and the comparison exit.

[Execution and accounting checks](../demo/floorrange/README.md) ·
[Flat and rebound controls](floorrange/RESULT.md#scenario-table) ·
[Judging criteria and finalist decision](design-evidence.md#finalist-decision).
