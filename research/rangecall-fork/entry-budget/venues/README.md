# What could the finalist buyer buy before bidding?

A buyer who knew it needed **0.75 WETH** and had **2,000 USDC** could complete the entire purchase for **1,299.732556 USDC** on v3 at the November 15 morning observation. The same Safe buying from the specified ordinary v4 pool paid **1,322.422350 USDC**. Using the better direct venue saved 22.689794 USDC and 26,302 gas, worth **22.716821 USDC** together at the Ethereum block's gas price. Its wallet ended with 0.75 WETH and 700.267444 USDC. A buyer with only 10 USDC to spend at entry still needed to source 0.744228949281221208 WETH. That distinction matters to the case for buying a right. [Predeclared question](PROTOCOL.md) · [Signed morning evidence](morning-receipts.json.gz)

The historical state was Ethereum block **26,417,262**, Nov 15 at 01:59:11 UTC. The public archive supplied hash-pinned quotes for the ordinary v4/500 pool and v3 at 100, 500, 3,000 and 10,000 pips for each amount. The optional selector chose v3/100 in all four comparisons. In the first row, the target fixes WETH and the buyer caps USDC. The other rows spend the stated USDC and enforce the quoted minimum WETH. The comparison tests direct single-pool trades. [All twenty quotes and pool states](morning.json)

| Morning decision | Ordinary v4 | Selected v3/100 | Still needed after v3 (WETH) | Safe gas, v4 / v3 | Improvement including gas (USDC) |
|---|---:|---:|---:|---:|---:|
| Buy 0.75 WETH | 1,322.422350 USDC | 1,299.732556 USDC | 0 | 214,301 / 187,999 | +22.716821 |
| Spend the 3.763095-USDC quoted ask | 0.002165906383469613 WETH | 0.002171701963630718 WETH | 0.747828298036369282 | 193,552 / 179,654 | +0.024344 |
| Spend 10 USDC | 0.005755247032726529 WETH | 0.005771050718778792 WETH | 0.744228949281221208 | 193,548 / 179,654 | +0.041716 |
| Spend 500 USDC | 0.286181487722241322 WETH | 0.288540514011431543 WETH | 0.461459485988568457 | 193,480 / 188,353 | +4.101159 |

Both venue policies started at the same private parent with 2,000 USDC, zero WETH, zero rights, a previously approved Universal Router through Permit2, and Safe nonce 1. A zero budget held cash. A 2,000.000001-USDC budget was clamped first to available cash and then to the full purchase. Each trade was restored before the next, so the four decisions have independent balances. The Safe owner's local gas payments were measured separately from Safe token transfers. The USDC figures reprice the gas at **0.591831705 gwei** (base plus the observed gas-weighted median tip), and extra WETH at **1,736.263153 USDC/WETH**. Setup and approvals preceded both alternatives. A separate reverse-token-order fixture found no matching v3 pool at any of the four fees. Both selectors produced identical signed v4 transactions for every amount. [Historical gas observations](../../fees/README.md) · [Reverse-order receipts](opposite.json.gz)

The auction quoted **3.763095 USDC** at the decision parent. A ninth sibling transaction capped the purchase at that ask, paid **3.760085 USDC** into the PoolManager one second later, and received one right and zero WETH. The premium-sized spot rows spend exactly the original ask. The ordinary pool on the prior filmed twin quoted **1,305.171413 USDC** for the full target. The two ordinary v4 prices correspond to different liquidity exposures. The historical-morning results establish what the buyer could buy immediately. The future top-up cost for a partly funded buyer and commercial demand for the right remain open. [Previous staged purchases](../README.md)

Completing the same 0.75-WETH order that evening changed the decision for different wallets. With a 10-USDC morning cap the right saved 20.166329 USDC, including dated gas. With 500 USDC available early, ordinary purchases saved 9.035346 USDC. [Both trading times, signed purchases and funds remaining](close/README.md)

### What ran on the fork

The historical pool and four v3 markets remained at the 01:59:11 observation. A fresh local hook and ordinary twin replayed the opening and bid marks on the deployed v4 PoolManager. Their local auction epoch was 01:59:32 UTC. The relative bidding time put the signed decision at local 03:58:43 UTC, exactly 7,151 seconds into that local epoch. No evening market state was used to quote the morning venues. V2 exchanged setup WETH for the USDC, and the five canonical markets' prices, depths and all twenty quotes still agreed with the unmodified archive before bidding. The price-moving setup for the twin used separate capital. The Safe and its owner signed on private chain 31337. On each spot transaction the verifier recovers both signatures, matches the exact router command and caps, checks the appropriate pool's Swap log and tracks the Safe's USDC and WETH transfers. [Capture](market.py) · [Fork runner and receipt verifier](rehearse.py)

From the repository root, verify the checked-in evidence with Python 3.10+ and Foundry. These commands use a local Anvil only for signature recovery and require no archive.

```sh
venues=research/rangecall-fork/entry-budget/venues
python3 "$venues/rehearse.py" --verify "$venues/morning-receipts.json.gz"
python3 "$venues/rehearse.py" --verify "$venues/opposite.json.gz"
```

Recollect prices or sign new private transactions with an Ethereum archive and the pinned submodules. Set `UHI_ARCHIVE_RPC` to choose a read-only archive. New disposable keys change local hashes and may slightly change gas.

```sh
python3 "$venues/market.py" /tmp/new-morning-markets.json
cmp /tmp/new-morning-markets.json "$venues/morning.json"
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 "$venues/rehearse.py" --mine morning --out /tmp/new-morning-swaps.json.gz
python3 "$venues/rehearse.py" --mine opposite --out /tmp/new-reverse-swaps.json.gz
```
