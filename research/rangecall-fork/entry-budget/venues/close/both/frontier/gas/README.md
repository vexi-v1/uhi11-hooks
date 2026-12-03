# Can transaction costs reverse the 25-USDC result?

For the November 15 first-term fixture, even an optimistic gas allowance leaves the buyer behind ordinary spot whenever the writer at least matches the ordinary LP. The closest upper bound is a **0.002880-USDC buyer loss**, after allowing any partial delivery, any early spend from the premium change and each affordable integer reserve. The gas calculation gives the buyer free early-spot execution, ignores the curator and lets both parties keep the maximum transaction refund. The margin is specific to these venue prices, dated fee rates, wallet and first-term storage. [Predeclared test](PROTOCOL.md) · [Market bound](../PROTOCOL.md)

| Permitted delivery | Gas charged to the buyer's exercise in the bound | Upper bound on buyer saving with a nonlosing writer, rounded up (USDC) |
| --- | ---: | ---: |
| No WETH from the right | 16,800 | −0.160434 |
| One wei through inventory minus one wei | 160,800 | −0.002880 |
| All available inventory | 160,800 | −0.132865 |

### The writer's deposit

The curator opened all 127 affordable reserve configurations, 10 through 136 bps inclusive, on sibling snapshots of the same private pre-opening block. The same writer signed exactly the same legacy deposit transaction in each branch. Its nonce, calldata, target, gas price, empty access list, timestamp and transaction hash matched. Each deposit succeeded, charged **222,176 gas** and created the same shares and core liquidity. The paired ordinary LP deposited for **195,389 gas**. The opening trace checks the written storage values and the packed reserve field. Individual opening gas can vary with calldata; the analysis assigns zero curator cost. This exhausts the finite reserve parameter for this standalone deposit. A deposit shared with unrelated orders or costs reimbursed by a different party would require a new comparison. [Signed openings and deposits](deposits.json.gz)

### Which exercise costs apply to quantities that were never signed?

Each distinct storage word that starts at zero and ends positive must incur at least one 20,000-gas set operation. With a basic transaction charge of 21,000 gas and refunds capped at one fifth, a transaction with *n* such words costs at least `(21,000 + 20,000 × n) × 4/5`. This lower bound omits calldata, cold storage, logs, Safe execution and all other work. We even reduce an otherwise empty transaction to 16,800 gas. [EIP-2200](https://eips.ethereum.org/EIPS/eip-2200) · [EIP-3529](https://eips.ethereum.org/EIPS/eip-3529)

- **Bid, six words.** The sale initializes the term's notional, premium and unpaid quote, the sole holder's right, and the first curator's cumulative notional and premium. Every affordable reserve has a positive price. The resulting lower bound is 112,800 gas.
- **Positive exercise, nine words.** The term writes its funded claim, base bought, strike paid, LP quote, packed fees and packed closing price/time. The curator writes cumulative claim, base bought and strike. The claim is 4.408968 USDC at all quantities. Closing principal exceeds the claim, earned quote fees are positive, and even one wei of delivery requires at least one micro-USDC of strike. Those nine words therefore change for every strictly positive delivery. Each packed word is counted once. We omit the optional base remainder, the curator's marked surplus and token-level transfers.
- **Cash only and writer redemption.** Cash exercise leaves the base and strike fields zero. The bound charges only 16,800 gas for this outcome and for the entire writer redemption, whether the writer receives one token or two. It uses each signed ordinary leg's observed cost and the enumerated writer deposit's minimum cost.

The verifier recomputes the storage mapping keys from the compiled layout and inspects the hook before and after signed transactions. Independent siblings exercise for zero, one wei, half the inventory, the inventory less one wei, and all the inventory. Each has the same starting state, ordinary market and claim. The direct Safe calls isolate the hook writes. The normal wallet's accompanying spot purchase only adds work. The two time-separated decisions require a bid and a later exercise; future buyer access to a preowned right, another curator, rebates or sponsored fees would change the comparison. [Signed word changes](slots.json.gz) · [RangeCall accounting](../../../../../../../../src/rangecall/RangeCallHook.sol)

### Reproduce

From the repository root, use Python 3 and Foundry. The first two commands verify signatures, state changes and the paired deposit. The third enumerates the three delivery classes and the eligible reserves using exact rational arithmetic. The optional replay uses the existing archive endpoint setting `UHI_ARCHIVE_RPC` and signs only on the disposable private chain 31337.

```sh
p=research/rangecall-fork/entry-budget/venues/close/both/frontier/gas
python3 "$p/deposit.py" "$p/deposits.json.gz"
python3 "$p/slots.py" "$p/slots.json.gz"
python3 "$p/certificate.py"
git submodule update --init --recursive
forge build
python3 "$p/deposit.py" --mine /tmp/new-deposit-enumeration.json.gz
python3 "$p/slots.py" --mine /tmp/new-storage-witnesses.json.gz
```
