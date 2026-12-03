# RangeCall exercise on an Ethereum mainnet state fork

A disposable buyer received **0.083471330007296973 WETH** on a private fork of Ethereum block **26,423,850**, using the deployed Uniswap v4 PoolManager and the real WETH9 and USDC contracts. It paid **150.124154 USDC** across its bid and exercise. To buy exactly that WETH at the same closing mark, it spent **153.374330 USDC** in a separate transaction on the historical pool, or **153.213527 USDC** on the matched ordinary pool. Both spot transactions debited exactly the official v4 Quoter amount. [Signed transactions, receipts and raw token units](example.json)

The chosen date is **November 15, 2026 UTC**, the first physical-exercise outcome under the published 01:59 holdout rule. This is a selected exercise day. The full holdout contains 12 lapses, one cap settlement and one physical exercise. All hook orders, new pools and spot purchases here occurred locally. The historical inputs are the existing pool's states at the three Ethereum blocks. [Holdout design and all 14 outcomes](../v4-holdout/README.md)

## Reproduce

With Python 3.9+, Foundry and the pinned submodules, run from the repository root. Foundry uses Solidity 0.8.26 and may download it on first build. The replay requires an Ethereum archive RPC that serves code, storage and historical calls at the pinned heights. It defaults to Tenderly's public Ethereum gateway. Set `UHI_ARCHIVE_RPC` to choose your own endpoint. The runner passes it to Anvil via an environment-backed Foundry alias and excludes it from the evidence file. The published public RPC provided all required storage reads even though historical `eth_getProof` was unavailable. A successful block-header lookup alone is insufficient.

```sh
git submodule update --init --recursive
python3 research/rangecall-fork/run.py > /tmp/rangecall-mainnet-fork.json
python3 research/rangecall-fork/run.py --verify /tmp/rangecall-mainnet-fork.json
```

The second command also works offline on [the published example](example.json). It recomputes Keccak of each raw signed envelope, uses `cast decode-transaction` to recover its signer and chain ID, and matches the sender, recipient, hash, status and gas to the archived receipt. For each order it also totals WETH and USDC Transfer events into and out of the recovered wallet, compares the sums with the reported token cost, and prints both net amounts. These checks establish internal agreement within the local evidence. A fresh fork reproduces its market state and execution. The runner checks every mined receipt against its Anvil block and actual block timestamp before discarding the fork. The historical spot and option controls branch before the bid. The ordinary-twin spot, cash-only exercise and guarded physical exercise share an exact parent block and timestamp. Hashes printed here belong to ephemeral chain **31337**. Fresh keys, contracts and signatures change on each run, as can gas for different calldata bytes or storage layouts. Fresh Anvil processes with distinct random signers reproduced the token deltas with Foundry 1.3.5 and Python 3.14.7.

The process starts a loopback-bound Anvil, pins the upstream block/hash and forces chain ID 31337. All signing and state changes use its private Unix socket with a local chain-ID check. Anvil supplies fresh randomly generated signing accounts for each run. The public RPC is used for historical reads. The upstream chain, production signers and multisigs receive no transactions.

## Markets and capital

USDC is currency0 (6 decimals) and WETH currency1 (18). The runner verifies deployed code, token decimals, the historical pool ID derived from its complete PoolKey, and the immutable PoolManager on StateView, Quoter and the new hook. The existing 500-fee, spacing-10 pool has active liquidity **3,225,380,776,865,446** at close. StateView reports a packed protocol fee of **512125** (125 parts per million in each direction) and an LP fee of 500 ppm. The effective swap fee in this direction is 625 ppm under v4 integer rounding. [Ethereum v4 deployments](https://developers.uniswap.org/docs/protocols/v4/deployments) · [Historical pool](https://app.uniswap.org/explore/pools/ethereum/0x4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7) · [v4 protocol-fee calculation](../../lib/v4-periphery/lib/v4-core/src/libraries/ProtocolFeeLibrary.sol)

| Historical state used | Ethereum block | UTC | USDC/WETH |
| --- | ---: | --- | ---: |
| Opening observation | 26,416,669 | Nov 14 23:59:59 | 1,770.035495 |
| Scheduled bid | 26,417,262 | Nov 15 01:59:11 | 1,736.263153 |
| Decision/spot mark | 26,423,850 | Nov 15 23:59:11 | 1,834.265489 |

The historical market starts at its actual **closing** price on the fork. The new hook and ordinary twin start at the historical **opening** price. Both use the first vacant compatible ordinary spacing (5 here), 500 ppm LP fee, zero protocol fee and the same WETH-side position at ticks 200840–201330. Signed local swaps move the twins to the archived bid and close marks, with matched token deltas at each step. Their closing active liquidity is **19,317,479,938,800,637** each. This is a three-mark scripted path with new liquidity. The original historical market retains its archived order flow and liquidity distribution in its starting state. The on-fork clock translates the daily auction and exercise offsets to times after the fork block.

The fixture wraps 200 disposable ETH for the administrator and 2 each for the two LPs. The administrator sells 100 WETH for **183,252.570447 USDC** via the deployed v3 SwapRouter02, transfers 1,000 USDC to the buyer and seeds each new pool with **30.792766455902330524 WETH and 17,060.592684 USDC** of background liquidity. Funding through v3 preserves the historical v4 quote and state, both checked before the spot control. Each writer deposits **0.999999999999999644 WETH** and zero USDC. The 356 wei difference from one WETH comes from integer liquidity. The target is the floor of the published demo's 100/1,198.016133099329708316 fraction of the actual opening deposit. [v3 SwapRouter02 deployment](https://developers.uniswap.org/docs/protocols/v3/deployments/v3-ethereum-deployments) · [USDC contract](https://developers.circle.com/stablecoins/usdc-contract-addresses)

## Buyer decision

| Route | Premium | Close wallet debit | USDC paid across both times | Buyer gas |
| --- | ---: | ---: | ---: | ---: |
| Bid and exercise | 3.760085 | 146.364069 | **150.124154** | 292,939 + 493,547 |
| Historical spot only | 0 | 153.374330 | **153.374330** | 163,386 |
| Ordinary twin spot | 0 for spot benchmark | 153.213527 | **153.213527** | 157,795 |

The signed exercise charged a **150.773037 USDC gross strike** and credited a **4.408968 USDC cash claim**. The historical spot-only buyer kept its original portfolio until close. The twin spot control runs after the bid on the exercised fixture to match depth and price exactly. Its signed debit and gas measure the spot purchase in isolation. For a buyer deciding **before bidding**, the table prices a standalone purchase there with no right. The twin price is independent of the buyer's bid in the other pool.

Of the **3.250176 USDC** historical-spot difference, **0.160803** is the measured difference between the two spot venues and **3.089373** is the difference between twin spot and bid-plus-exercise. The 0.160803 includes differences in liquidity, tick spacing and protocol fees. Each contribution would require its own controlled comparison. The historical trade moved tick 201176 to 201154, the twin trade to 201172.

An **existing holder** has already paid the premium. Two signed alternatives start from the same parent block, timestamp, tick (201176), predecision mark (1,834.265489 USDC/WETH), wallet (996.239915 USDC) and single right.

| Existing holder decision | Claim received | Total net USDC spent at close | Gas paid by holder | End WETH | End USDC |
| --- | ---: | ---: | ---: | ---: | ---: |
| Physical exercise | 4.408968 | 146.364069 | 493,547 | 0.083471330007296973 | 849.875846 |
| Cash-only exercise, then buy in ordinary twin | 4.408968 | 148.804559 | 365,723 + 157,795 | 0.083471330007296973 | 847.435356 |

Cash-only exercise consumed the right and increased the buyer wallet to 1,000.648883 USDC. Its next signed transaction bought the WETH for **153.213527 USDC**. The spot purchase landed in the direct child block one second later. The runner verifies that the first call left the twin price and active liquidity untouched and the second purchase matched the official quote and the directly mined twin purchase. Both alternatives ended with zero rights. Physical delivery saved the holder **2.440490 USDC and 29,971 gas**, or **2.495465 USDC including gas** at 1 gwei and the common predecision mark. Cash-only plus historical spot would save the same claim and pay the historical gross spot price, implying a physical advantage of 2.601293 USDC before gas. The two-leg transaction sequence in this test uses the ordinary twin. [Five signed envelopes, native and token balances, and block lineage](example.json)

The lifecycle gas difference is **623,100 gas** against historical spot. Using the exogenous 1,834.265489 USDC/WETH mark, its before-gas difference falls to **2.107245 USDC at 1 gwei** and reaches zero at **2.843721 gwei**. Against twin spot it falls to **1.936187 USDC at 1 gwei**, reaching zero at **2.678989 gwei**. Each route assumes one existing approval. In this run either first-time buyer approval cost 55,906 gas. Spot gas comes from the signed standalone router call. The JSON also reports the Quoter's internal estimate for the historical pool. All modeled prices exclude cost of capital and commercial order flow.

Using the actual base fee and gas-weighted median tip from each historical block, the existing
holder's modeled all-in saving is **2.488111 USDC**. Including the bid, the buyer is **2.680443 USDC
ahead** of matched spot and the writer **2.977433 USDC behind** its plain LP. At the 75th-percentile
tip the physical transaction uses fewer units yet costs slightly more in gas, because the ordinary
spot purchase uses a cheaper child block. [Four blocks, 754 Ethereum receipts and fee assumptions](fees/README.md).

## Writer and other roles

| Same-path LP holding | WETH after withdrawal | USDC after withdrawal | Deposit + exit gas |
| --- | ---: | ---: | ---: |
| RangeCall writer | 0.600163466182749486 | 726.267013 | 222,176 + 122,187 |
| Ordinary twin writer | 0.683634796190046459 | 576.142859 | 195,389 + 177,997 |

Both LPs start with the same deposit. The covered writer ends with exactly the ordinary base less the buyer's delivery, and the ordinary quote plus premium and strike less the cash claim. At the predecision mark its tokens are worth **2.984426 USDC less** than the matched ordinary writer's, before gas. The writer saves 29,023 gas over deposit and exit here. Its first-use WETH approval cost 46,364 gas on either route. The writer’s marked loss puts a concrete limit on what buyer savings imply about adoption. The fork measures one path with a scripted willing bidder.

The curator spent 147,834 gas to open the series. The external administrator's two scripted swaps used 155,446 + 222,407 gas in the hooked pool and 150,263 + 213,751 in the twin. The fixture funded and deployed both alternatives so either could be exercised in isolation. Deployment, test routers, funding, background positions, approvals and every actor's receipts are listed separately in the [machine-readable example](example.json).
