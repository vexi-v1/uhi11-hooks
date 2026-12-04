# Move a 1,000-USDC lot from an existing v4 NFT to FloorRange

For the October 8 position, one Safe signature moved the selected lot and left the remaining 80.52% of its liquidity in the same NFT. The atomic batch saved 83,649 gas (14.23%, 0.035737 USDC) against signing withdrawal and deposit separately. Its larger benefit was preserving the original position and accrued fees when the deposit price limit failed. An LP that left the lot in the ordinary pool spent zero migration gas and kept its withdrawal rights. [Selection fixed before execution](PROTOCOL.md) · [Signed receipts and observations](receipts.json.gz)

| Choice at the same private fork state | Signatures | Gas paid | Gas in USDC at opening | Result for the chosen lot |
| --- | ---: | ---: | ---: | --- |
| Remain in the ordinary pool | 0 | 0 | 0 | Original NFT retains the lot |
| Withdraw, then deposit | 2 | 220,031 + 367,628 | 0.251060 | 200,252,802,282,255 FloorRange shares |
| Withdraw and deposit atomically | 1 | 504,010 | 0.215323 | Same shares, remaining NFT and token balances |
| Atomic with a one-micro-USDC tighter deposit cap | 1 | 471,992 | 0.201645 | Reverted. Full NFT and accrued fees remain in place |
| Separate withdrawal, then the same rejected deposit | 2 | 220,031 + 316,397 | 0.229173 | No shares. Withdrawn tokens stay in the Safe |

The ordinary reference is the 500-pip Ethereum USDC/WETH pool, ticks 196950–198970, with a starting price of 2,574.670728 USDC/WETH. The opening block's base fee plus gas-weighted median tip was 0.165931992 gwei. Every measured transaction was mined at that gas price on chain 31337. The signer paid from its own ETH. Minting the fixture, creating the Safe and opening the destination market were setup costs outside this comparison. [Ethereum opening block](https://etherscan.io/block/26143955) · [Selected existing position](../README.md)

### What moved

A disposable Safe minted its own official PositionManager NFT with 1,028,167,725,834,304 liquidity, matching the ticks and size of historical NFT 379776. The destination hook used the official PoolManager and opened the original week's deposit and auction deadlines at the same initial price. An ordinary-pool donation generated positive fees in both currencies for the fork control. Touching the NFT pays the accrued fees of the entire NFT, including its retained portion. Both successful paths ended with 827,914,923,552,049 ordinary liquidity and the same fee balance.

| Safe flow | USDC | WETH |
| --- | ---: | ---: |
| Ordinary principal withdrawn (rounded down) | 584.368379 | 0.161430980964698023 |
| Whole clone's accrued fees collected | 0.278612 | 0.002786121547617065 |
| FloorRange principal deposited (rounded up) | 584.368380 | 0.161430980964698024 |
| Wallet after migration | 0.278611 | 0.002786121547617064 |

The Safe started with zero liquid tokens. Before the donation it lacked one micro-USDC and one wei WETH. The preview withheld the unsigned transaction. After the donation it needed zero outside funding. Both successful routes approved only the two deposit maxima, restored both hook allowances to zero and preserved the ordinary Permit2 grants. Reducing the USDC cap by one atom produced the hook's `SlippageExceeded()`. The single transaction rolled back both token movements, the fee checkpoint, both core positions and the Safe nonce. In the two-signature sequence the first signature had already withdrawn 584.646991 USDC and 0.164217102512315088 WETH. The second reverted. [Hook deposit and token accounting](../../../../src/floorrange/FloorRangeHook.sol)

### The cost of leaving the ordinary position

The actual source NFT kept its entire liquidity through the week's expiry. At opening it already owned 73.410893 USDC and 0.027344622011410989 WETH in uncollected fees. Those earnings belong to the holder under either choice. The selected lot's opening principal marked at 1,000.0000003 USDC. Left in place, by the expiry block it held 273.007695 USDC and 0.286186022494795353 WETH in principal, plus 4.176454 USDC and 0.001726944066938850 WETH of new ordinary fees. Total marked value reached **973.731847 USDC**, including **8.354449 USDC** of new fees. This is the benchmark an LP considering protection gives up, together with ordinary withdrawal flexibility. [Ethereum expiry block](https://etherscan.io/block/26194189)

The deposit proves that an LP could move that size privately. The new pool would need trading flow and a writer willing to post 919.960982 USDC for the selected lot. The original owner made no trade in this study. The signed receipts cover entry only. They establish neither historical participation nor the hypothetical hook's week-end fee income.

### Reproduce

Python 3, Foundry and the pinned repository submodules are sufficient. The verifier recovers the outer signer and Safe authorizations on a fresh, unforked Anvil node and checks the archived receipts and token flows.

```sh
p=research/floorrange-week/standing/migration
python3 "$p/verify.py" "$p/receipts.json.gz"
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build src/floorrange/FloorRangeHook.sol lib/v4-periphery/lib/v4-core/src/test/PoolDonateTest.sol
python3 "$p/study.py" --output /tmp/floorrange-nft.json.gz
python3 "$p/verify.py" /tmp/floorrange-nft.json.gz
```

The replay uses read-only Ethereum archive calls (`UHI_ARCHIVE_RPC` overrides the public default) and sends signed transactions only to its own private Anvil IPC socket. Fresh Safe owners produce different private transaction hashes and small calldata-gas differences. Both tokens and the liquidity amounts reproduce exactly.

For a known Ethereum 500/10 USDC/WETH deployment, the standalone read-only command prepares an unsigned Safe 1.4.1 plan. Supply the independently verified deployment's runtime hash for the selected hook, and the hash of the block to inspect. The plan compares each pool's price separately, limits both ordinary principal outputs and deposit inputs, checks ownership, ticks and term capacity, and runs a Safe simulation. Its deadline is at most two minutes after the pinned timestamp and before deposits close. A later price or capacity change can cause an atomic revert.

```sh
python3 "$p/prepare.py" --rpc "$RPC" --block "$BLOCK_HASH" --holder "$SAFE" \
  --nft "$NFT_ID" --hook "$HOOK" --hook-code-hash "$VERIFIED_RUNTIME_HASH" \
  --term "$TERM_ID" --liquidity "$LOT"
```
