# Both standing orders were in a solver auction before the bid

The two previously identified WETH buyers had more than an orderbook registration timestamp. **Both exact signed UIDs appear in a regular CoW competition whose settlement reached Ethereum 12 seconds before that day's 01:59:11 UTC RangeCall bid.** Both UIDs also appear in the following competition based on the bid's parent block. None of the published proposals in these four competitions included the target order. Each settlement proof below is for the auction's other orders. [Frozen cutoff](PROTOCOL.md) · [Two signed limit orders and their eventual fills](../README.md)

| Day and auction | Start block | Distinct orders | Target UID occurrences | Proposals containing UID / total | Settlement timing |
|---|---:|---:|---:|---:|---|
| Nov 12, [14226997](https://api.cow.fi/mainnet/api/v2/solver_competition/14226997) | 26,395,725 | 6,282 | 1 | 0 / 1 | [One settlement at 01:58:59](https://etherscan.io/tx/0x7b3212157c03376bac80d99c1d4d8773e6848e3a274942723c46f4e9be5fea88) |
| Nov 12, [14226998](https://api.cow.fi/mainnet/api/v2/solver_competition/14226998) | 26,395,726 | 6,280 | 1 | 0 / 11 | One settlement in the bid block |
| Nov 20, [14284689](https://api.cow.fi/mainnet/api/v2/solver_competition/14284689) | 26,453,169 | 6,218 | 1 | 0 / 42 | [Two settlements at 01:58:59](https://etherscan.io/block/26453170) |
| Nov 20, [14284690](https://api.cow.fi/mainnet/api/v2/solver_competition/14284690) | 26,453,170 | 6,213 | 1 | 0 / 35 | No settlement hashes reported |

On November 12 the visible order offered **1,500 USDC for at least 0.75 WETH**. It remained entirely unfilled at bid, with 5,874.580060 USDC and zero WETH in the owner's wallet. At 14:18:47 the selected fill delivered **0.750355990181121759 WETH**. On November 20 the visible order offered **6,666 USDC for at least 3.871080139372822299 WETH**, allowed partial fills and had 5,301.016000 USDC available. The later **0.792716205931709319 WETH** purchase was the second fill of that larger order. An observer at bid could see the sell limits and their partial-fill terms; the later WETH quantities were unknown. The buyer economics remain those of the [two standing-order comparisons](../../../../rangecall-fork/observed-order/STANDING.md).

The official competition record supplies the order UID list and the proposals. Its start block identifies the Ethereum state used to construct the auction. The API provides no timestamp for when a particular solver first received the list. A successful receipt before the bid establishes that at least one participant had already acted on that competition. Membership does not identify a solver willing to buy the right or a customer willing to pay for protection. CoW's [database schema](https://github.com/cowprotocol/services/blob/main/database/README.md#competition_auctions) describes the auction block and order UIDs.

### Reproduce

Each date needed only the fixed ±16-block log window. CoW's transaction-hash and auction-ID endpoints agreed on the bracketing regular competitions. The three consecutive auction IDs around each cutoff had monotone start blocks, no missing ID and no duplicated UIDs in the four reported lists. The ledger stores the complete 56-byte target UID, canonical anchors, settlement receipts' hashes, and a SHA-256 of each sorted unique UID set. All source API and archive responses are cached locally for offline replay. [Ledger](results.json)

```sh
p=research/call-demand/cow-buyers/bid-window/visibility
python3 "$p/observe.py" --cache /tmp/uhi-cow-visibility > /tmp/cow-visibility.json
cmp /tmp/cow-visibility.json "$p/results.json"
```
