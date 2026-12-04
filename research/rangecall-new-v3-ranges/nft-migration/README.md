# Move part of an ordinary v3 NFT into RangeCall

A Safe LP can leave most of a concentrated position in ordinary v3, retain its NFT and supply a hook series with the same ticks in one owner authorization. In the saved example the Safe committed **1.510193139241318830 WETH** to leave **0.750000000000000152 WETH** in the hook range at its midpoint. The remaining **99.13% of the ordinary NFT's liquidity** continued in v3. Future volume and option premiums determine whether doing this pays. [Read-only planner](../../../tools/rangecall-holder/v3_migration.py) · [Predeclared selection](PROTOCOL.md)

## Historical anchor

Ethereum NFT **1409991** added 172.999999999999999409 WETH to v3 USDC/WETH 0.05%, ticks **200820–201360**, and retained its units over the following 24 hours. At the end of its mint block on November 23 at 15:12:23 UTC, v3 was at tick 201468 ($1,781.45 per WETH) and ordinary v4 at 201485 ($1,778.33). Both ranges were all WETH. A RangeCall pool initialized at that ordinary v4 price accepted the real ticks and a cap of 1.510193139241318829 WETH. Its 540-tick width and 125-tick opening distance met the hook's limits. The mark-to-mark difference did not require a swap. The historical NFT had zero stored and newly accrued fees at the end of that block. [Ethereum mint](https://etherscan.io/tx/0xd8e97a241d11899dad881d299b956b584b7eb4c1972e8ea3f2e0ce0eb1e6e890) · [24-hour check](../following-day.json) · [RangeCall opening and deposit](../../../src/rangecall/RangeCallHook.sol)

The source position had 275,610,215,287,944,874 liquidity units. The least slice reaching the target at tick 201090 is 2,405,922,868,396,978 units, leaving 273,204,292,419,547,896 in v3. The v3 burn rounds WETH down and the v4 mint rounds up. The contract checks its series cap against rounded-down inventory. The actual transfer budget includes the extra wei. The midpoint is a sizing condition. Delivery also depends on the price, holder's right, available inventory and time of exercise.

## Same Safe, two ways to move

The disposable Safe freshly minted NFT **1409992** at the identical ticks on a private chain-31337 fork. Local round-trip swaps and a small earlier decrease created separate stored and newly accrued entitlements, then restored the original v3 price and NFT liquidity before either route. The new RangeCall pool remained at the independent ordinary v4 mark. The Safe held no USDC or WETH and had zero hook allowance. Each alternative began at the same private block and Safe nonce. This exercise used no historical owner's authority. The one selected public position establishes mechanical fit. Its owner's willingness to write calls remains unknown.

| Route in the saved run | Safe authorizations | Gas | v3 NFT after | Hook shares after |
| --- | ---: | ---: | --- | ---: |
| Atomic decrease, capped collect, WETH approval and deposit | 1 | 419,473 | Remainder retained | 2,405,922,868,396,978 |
| Release first, then approve and deposit | 2 | 494,976 | Same remainder | Same shares |
| Atomic, deposit cap one wei short | 1 | 450,320 | Original liquidity and fees | 0 |
| Atomic, v3 deadline expired | 1 | 68,408 | Original liquidity and fees | 0 |
| Split, second deposit cap one wei short | 2 | 497,524 | Already decreased | 0 |

The atomic success saved **75,503 gas (15.25%)**, about **$0.13** at the same 1 gwei and $1,778.33/WETH. Setup, earlier fee generation and Safe creation are excluded from both routes. Each failed mined transaction cost the submitting account gas. In the failed split, the Safe held 1.510193139241318830 WETH withdrawn from v3. Both atomic failures preserved the wallet, both NFT fee amounts, NFT liquidity, hook shares, Safe nonce and allowance. Fresh rehearsal wallets and signature calldata may change measured gas slightly. [Signed fork transactions and states](private-fork.json.gz)

### What happens to existing fees?

| In the ordinary NFT | USDC | WETH |
| --- | ---: | ---: |
| Stored before the migration, including an earlier decrease | 8.784725 | 0.004874563286679911 |
| Newly accrued before the migration | 8.784725 | 0.004868286129350842 |
| Still owed by the NFT after the migration | 17.569450 | 0.009742849416030752 |

The v3 manager credited **1.510193139241318829 WETH** for the decrease. The collection took that principal and one WETH wei from existing entitlement, enough to fund the destination. It collected zero USDC. Both successful routes ended with zero wallet WETH, zero wallet USDC and zero hook allowance. A separate signed control started with a fresh NFT and no entitlements. The preview reported the one-wei shortfall when its wallet was empty. Funding the Safe with one WETH wei let it collect just the principal and execute the same deposit. The source's fee baseline distinguishes booked tokens from the most recent fee-growth update. [Uniswap v3 position manager](https://github.com/Uniswap/v3-periphery/blob/main/contracts/NonfungiblePositionManager.sol)

## Preview your own position

Supply the address of the RangeCall hook you intend to use and an existing deposit-phase series with matching ticks. The planner supports an Ethereum Safe 1.4.1 holding an official USDC/WETH 0.05% v3 NFT. Both markets must currently be all WETH for these ticks. The caller sets the midpoint WETH target and a maximum total deposit. The default deadline is 120 seconds after the pinned block.

```sh
python3 tools/rangecall-holder/v3_migration.py \
  --rpc "$RPC" --safe "$SAFE" --nft "$NFT_ID" --hook "$HOOK" --series "$SERIES_ID" \
  --block-hash "$BLOCK_HASH" --midpoint-weth-wei 750000000000000000 \
  --max-deposit-wei 1510193139241318830
```

The command reuses an existing sufficient hook allowance or sets an exact WETH allowance in the batch. It reports the amount due from the wallet or NFT, expected remaining entitlements, deadline, calls and Safe nonce. It emits a Safe digest only after the complete batch succeeds in a pinned Safe simulation. Subsequent price movement, another deposit filling the cap, the auction starting or a changed nonce can prevent execution. Recheck a current canonical block before signing.

From the repository root, Foundry and Python can verify the archived signatures, fee arithmetic, contract events, both successful routes and all three signed failure cases offline.

```sh
python3 research/rangecall-new-v3-ranges/nft-migration/verify.py
```

To repeat the historical reads and sign with a fresh private-fork Safe, use a checkout of commit `c5a04ce`, initialize the repo dependencies and build the default profile. The study needs that commit because it deploys the hook as it was before the escrowed floor (nine constructor arguments) and calls `receipt(uint256)` on it, which the current hook no longer has. The fork reads the historical Ethereum archive and mines all setup and migration transactions over its private Anvil socket.

```sh
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 research/rangecall-new-v3-ranges/nft-migration/study.py --out /tmp/v3-migration.json.gz
python3 research/rangecall-new-v3-ranges/nft-migration/verify.py /tmp/v3-migration.json.gz
```
