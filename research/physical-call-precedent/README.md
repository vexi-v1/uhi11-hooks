# A paid call holder later took delivery of ETH

On May 25, 2020, an Ethereum wallet burned **1.000000 Opyn call token**, paid **1.000000 USDC** and received **0.004 native ETH**. This was the *first* exercise transaction in all eleven mainnet oETHc series listed by Opyn. All the options then in the wallet had come from its own paid Uniswap v1 purchases. The latest purchase occurred **52 minutes and 7 seconds earlier**. The exercised quantity was a small part of the wallet's position. [Latest purchase](https://etherscan.io/tx/0x0c896552d3ac9c02af32a4be065e1c87b48584a555329681cf0ad15bf8b6296c) · [Exercise receipt](https://etherscan.io/tx/0xebad97285b89f379ed9f48cb8f9a5988e852c22a57ec4c663fbccb8add322195) · [Prespecified selection](PROTOCOL.md)

| Wallet at block 10,137,657 | Before | After | Change |
| --- | ---: | ---: | ---: |
| May 29 $250 call, tokens | 313.512016 | 312.512016 | −1.000000 |
| USDC | 1.000000 | 0.000000 | −1.000000 |
| Native ETH | 0.094790822608184815 | 0.096352359608184815 | +0.001561537 |
| WETH, wei | 100 | 100 | 0 |

The balances are measured at the end of the parent and exercise blocks. The transaction receipt contains the USDC transfer from the wallet to the option contract, the option burn and one vault exercise event. The internal call record shows the option contract sent the wallet 0.004 ETH. This was the transaction's only nonzero internal value transfer. Gas cost **0.002438463 ETH** (143,439 units at 17 gwei), reconciling the wallet's native balance exactly. There was no same-transaction onward payment or WETH conversion. Later use of the ETH is unknown. [Internal transfers](https://eth.blockscout.com/tx/0xebad97285b89f379ed9f48cb8f9a5988e852c22a57ec4c663fbccb8add322195?tab=internal) · [Block hashes and machine-readable evidence](results.json)

### How much premium did this holder pay?

The wallet's balance had previously reached zero. From that point until exercise, every incoming option transfer matched a successful native-ETH purchase sent by the wallet directly to the factory-identified exchange. The earlier transactions in the wallet's trading history cannot fund this burn. [Last zero balance](https://etherscan.io/tx/0x2c16dc5eabbd1d5e5ebfebea87798fd50055789110fc022dea597ab4546fc973)

| UTC | Transfer of call tokens | ETH paid (+) or received (−) | Remaining options |
| --- | ---: | ---: | ---: |
| [May 20, 10:39:05](https://etherscan.io/tx/0x02ff6aad2817afe960aeea69f073ade3183c706f14b6e9de03dd9f73fb207f4b) | +69.339291 | +0.005 | 69.339291 |
| [May 21, 22:31:15](https://etherscan.io/tx/0x362cfd8811ceb148d14ebcb6c2dd6e7a77362221d095bee22d0c5599a9867555) | +289.315827 | +0.010 | 358.655118 |
| [May 22, 18:26:31](https://etherscan.io/tx/0x95c9fe87cae8eba8020f39032c9219bf5708c746e0aa45f3c1920c988d4598d4) | −290.643705 | −0.010 | 68.011413 |
| [May 25, 21:47:16](https://etherscan.io/tx/0x0c896552d3ac9c02af32a4be065e1c87b48584a555329681cf0ad15bf8b6296c) | +245.500603 | +0.005 | 313.512016 |
| [May 25, 22:39:23](https://etherscan.io/tx/0xebad97285b89f379ed9f48cb8f9a5988e852c22a57ec4c663fbccb8add322195) | −1.000000 burned | +1 USDC to exercise | 312.512016 |

The three purchases cost **0.020 ETH gross** and the sale returned **0.010 ETH**, before transaction costs. The wallet kept 312.512016 options after exercising. Because the options were fungible, any of the three purchases could have supplied the burned token. Allocating each purchase's premium in proportion to its option units places the one-token purchase cost between **0.000020366549 and 0.000072109188 ETH**, rounded. The record does not assign a particular purchase lot to that burn.

### The complete prespecified denominator

All **11** series used USDC as underlying payment currency and native ETH as collateral. Their official Uniswap v1 exchanges recorded **2,050 positive purchases in 2,050 transactions**, paying **493.848866384105543987 ETH** in aggregate. Each purchase log matches the actual transfer of the options to its direct recipient. The v2 factory returned no WETH pair for any of the eleven. Seven series had exercises, and four had none. The **157** writer-vault exercise events represent **135 unique transactions** from **44 distinct exercising addresses**. They recorded **333,356.842230 USDC** paid and **765.771931825 ETH** delivered. Counts and flows include repeated wallets. The options were fungible, and the cohort includes secondary trading. [Per-series contracts, counts and amounts](results.json) · [Opyn's mainnet directory](https://github.com/opynfinance/Opyn-GitBooks-Docs/blob/c75649ee8c8571581a05f92f6f4e87f1785c9ef0/abis-smart-contract-addresses.md)

| Expiry | Quoted strike, USDC/ETH | Positive purchases | Exercise tx | Vault events |
| --- | ---: | ---: | ---: | ---: |
| May 29, 2020 | 250 | 104 | 1 | 1 |
| Jun 26, 2020 | 250 | 48 | 1 | 1 |
| Sep 25, 2020 | 400 | 232 | 11 | 11 |
| Oct 30, 2020 | 400 | 138 | 2 | 2 |
| Oct 30, 2020 | 500 | 79 | 0 | 0 |
| Nov 20, 2020 | 500 | 186 | 0 | 0 |
| Nov 27, 2020 | 400 | 256 | 77 | 86 |
| Dec 25, 2020 | 500 | 171 | 42 | 55 |
| Dec 25, 2020 | 640 | 147 | 0 | 0 |
| Dec 25, 2020 | 800 | 108 | 0 | 0 |
| Jan 1, 2021 | 1,000 | 581 | 1 | 1 |

**Relevance to RangeCall.** ETH call buyers have spent real premiums and subsequently paid to receive ETH onchain. The example establishes that behavioral precedent with a delivery of 0.004 ETH. A trader pursuing price exposure or testing the product could produce the same record. Opyn offered fixed physical settlement. RangeCall's available WETH can shrink as ordinary swaps sell the LP's inventory, and reaching the cap turns its holder's claim into cash. Demand for 0.75 WETH on those terms, at a premium that compensates its LP, remains a separate market question. [Opyn's purchase and exercise description](https://github.com/opynfinance/Opyn-GitBooks-Docs/blob/c75649ee8c8571581a05f92f6f4e87f1785c9ef0/faq.md) · [RangeCall mechanics](../../src/rangecall/RangeCallHook.sol)

### Reproduce

From the repository root, use Python 3.10+, Foundry's `cast` and an Ethereum archive RPC supporting historical logs, code, block-hash state calls and receipts. The capture also reads Blockscout's public internal-transactions API for the selected receipt. The complete cache supports an offline replay.

```sh
python3 research/physical-call-precedent/capture.py --cache /tmp/uhi-opyn-calls > /tmp/uhi-opyn-calls.json
cmp research/physical-call-precedent/results.json /tmp/uhi-opyn-calls.json
```

The capture checks that all option contract addresses had empty code at block 9,000,000 and that block 11,600,000 was later than all expiries. It enumerates Transfer and Exercise logs and factory-exchange purchases or swaps in contiguous inclusive ranges of at most 20,000 blocks, rejects repeated log positions, and stores canonical ordered event digests. The direct case also reconciles option, USDC, WETH and native balances and verifies the signed purchase senders, purchase payments, burn, gas and internal calls. [Capture](capture.py) · [Opyn event ABI](https://github.com/opynfinance/Convexity-Subgraph/blob/436f7436a53ba755f8635689a00afbfed52f140c/abis/OptionsContract.json) · [Uniswap v1 factory](https://github.com/Uniswap/v1-docs/blob/3d71d5d7e0ffefd08596de29b7630fe9744721d2/frontend-integration/connect-to-uniswap.md) · [Uniswap v2 factory](https://developers.uniswap.org/docs/protocols/v2/deployments)
