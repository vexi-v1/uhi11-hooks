# What does the solver recover if it loses the customer order?

**The empty solver recovered 19.356184 USDC in one signed closing transaction.** It started that transaction with one RangeCall right, zero WETH and zero USDC. Its only earlier token outlay was the 3.760085 USDC bid premium. The solver contract transferred the right to its own callback holder and immediately instructed that holder to exercise. The holder sold the delivered WETH before paying the hook. The private chain replay used the November 15 Ethereum order's settlement parent, block 26,419,988, and the same earlier 20 bp term, inventory and strike. [Frozen comparison](PROTOCOL.md) · [Signed receipts](receipts.json.gz)

| Choice from the same close | USDC received after settling the hook | Closing gas | Net after premium, bid and closing gas | Net including first callback deployment at closing rates |
|---|---:|---:|---:|---:|
| Take the cash claim | 2.748025 | 388,255 | −1.769113 | −1.769113 |
| Sell inside the callback on the matched ordinary v4 twin | 16.333043 | 525,068 | +11.655426 | +10.575146 |
| Sell inside the callback on canonical v3, 100 pips | **19.356184** | **560,575** | **+14.636917** | **+13.852851** |
| Win and fill the customer order with its own incoming funds | 19.982336 | 684,830 | +15.117320 | No callback holder required |

All four alternatives consumed the same right on sibling states. The winning branch used a newly signed private GPv2 order for 1,400 USDC; it paid the customer 0.765171137863897650 WETH and kept 0.000166219238342326 WETH in the settlement contract as its fee. Each lost-order branch left the customer’s full balance and allowance intact, with zero recorded fill. Winning added **0.480403 USDC** after incremental closing gas versus the reusable v3 fallback. [Customer-funded mechanics](../order-funded/README.md)

### Transfers and rollback

The official PoolManager sent **0.750033424724760461 WETH** to the v3 callback holder. The v3 pool paid **1,371.382514 USDC** for that exact input. The hook then collected the **1,352.026330 USDC** net exercise debt and the holder sent the remaining **19.356184 USDC** to the solver. Both callback holders finished with zero tokens and zero residual swap or exercise allowance. The canonical ordinary v4 pool quoted 1,354.578445 USDC for the same amount. The matched **local** ordinary v4 twin actually paid 1,368.359373. The other canonical v3 quotes ranged from 1,351.659838 to 1,370.995728 across the three other fee tiers.

The earlier prefunded v3 sale paid exactly the same tokens for 522,915 gas. It started with 1,396.239918 USDC and required 1,352.026330 to fund exercise before selling. That same direct program failed from the empty solver for 472,513 gas. On a separate signed branch, raising each callback’s minimum net by one USDC atom reverted the entire transfer and sale, for 648,881 gas on v3 or 596,274 on v4. The solver retained the original right, both holders retained zero funds, allowances and pool states were restored, and the signed customer fill remained available. The external signer paid native gas on each mined branch. [Original prefunded benchmark](../operator/README.md)

The operator can finish a winning order without transferring the right. For a lost order the two holder calls share one operator signature. Each callback holder was deployed once during fixture setup. The v3 fixture reuses the existing holder’s owner, full-quantity exercise and net-payment check, and sells through the historical v3 Router. Its deployment used **668,437 gas**, valued at 0.686870 USDC at the bid rate or 0.784067 at settlement. The original v4 fixture used **920,966 gas**. The table reprices gas at the historical bid and settlement rates; the local signer actually paid native ETH at 1 gwei. The separate paid setup of the existing authorized operator is common to the customer-funded controls.

### The writer and the market

After either physical route, the writer redeemed 1,810.272636 USDC. Its matched ordinary LP would have withdrawn 0.750033424724760461 WETH plus 454.486221 USDC, worth **15.529221 USDC more** at the shared mark. On the cash-only branch the writer retained that WETH and redeemed 455.498281 USDC, **1.012060 USDC more** than ordinary. Executing the sale on the matched v4 twin changed the ordinary LP's subsequent reserves and fees, increasing its advantage over the physical writer to 15.797972 USDC at the same mark. Selling on v3 left that matched-v4 withdrawal unchanged.

The v3 fallback could pay **18.397002 USDC** of premium after its bid and exercise gas with a reusable holder. The published LP opportunity cost and curator gas require **19.352972 USDC**, leaving a **0.955970 USDC shortfall**, or 1.740036 including first deployment at settlement rates. The funded and cashless v3 closures differ by 37,660 gas, worth 0.044175 USDC at the settlement rate. This eliminates a working-capital requirement for the solver on this one order. A seller willing to supply the option at a price both sides can accept remains unobserved.

### Reproduce

Python 3, Foundry `cast` and `anvil` suffice to check the saved fixture offline. A new private replay also requires the pinned submodules, a default Solidity build, an Ethereum archive and the existing upstream GPv2 creation-code source. The V2 setup trade leaves the canonical v3 and v4 comparison markets untouched. The disposable customer signed a new order for chain 31337. The historical customer's signature was never submitted.

```sh
p=research/rangecall-fork/observed-order/solver/no-order
python3 "$p/study.py" --verify "$p/receipts.json.gz"
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 "$p/study.py" --out /tmp/solver-no-order.json.gz
```
