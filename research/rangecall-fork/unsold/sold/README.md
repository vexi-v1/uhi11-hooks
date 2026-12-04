# What does a writer pay to exit an offer that sells?

A Safe that owned one WETH of liquidity in each pool paid **144,679 extra gas** after an unexercised right expired. The same writer **saved 46,232 gas** at a cap and **98,547 gas** on physical exercise relative to its matched ordinary LP withdrawal. In the latter two cases the liquidity had already been removed in someone else's transaction. The curator paid zero additional exit gas in all three cases. [Signed receipts](receipts.json.gz) · [Precommitted protocol](PROTOCOL.md)

| Sold outcome | Safe covered exit | Safe ordinary withdrawal | Writer incremental gas | Who removed covered core liquidity? |
|---|---:|---:|---:|---|
| Lapse | 312,332 | 167,653 | **+144,679** | Writer signs one Safe batch containing permissionless close and redemption |
| Cap (latch) | 137,514 | 183,746 | **−46,232** | Independent swapper's cap-crossing transaction |
| Physical exercise | 127,914 | 226,461 | **−98,547** | Right-holder's guarded exercise |

The 147,834-gas opening transaction is a listing cost. The same series, sold right, funded wallet positions, 3.760085 USDC premium and archived bid mark are the starting point for the three branches. Each covered withdrawal and its ordinary control shared the same parent block, Safe nonce 4, signer and closing pool price. The owner signed one Safe transaction in each withdrawal branch. The Safe's nonce advanced to 5. A deliberately premature signed redemption reverted with the live right, LP shares and Safe nonce intact. Successful settlement requires no such attempt. [Dated fill-rate calculation](../dated/) · [Unfilled exit comparison](../ECONOMICS.md)

## Where the other gas went

| Outcome | Hook swap minus identical ordinary swap | Holder action | Gas difference including the holder, before an ordinary purchase | Ordinary same-quantity WETH purchase | Total difference after crediting that ordinary purchase |
|---|---:|---:|---:|---:|---:|
| Lapse | 0 | 0 | +144,679 | 0 | **+144,679** |
| Cap | +144,129 | 86,869 to claim | +184,766 | 0 | **+184,766** |
| Physical exercise | +8,656 | 430,220 to exercise | +340,329 | 166,779 | **+173,550** |

The swapper and the curator have distinct signing addresses. The two cap-triggering swaps used 411,074 and 266,945 gas for equal token quantities at the same target price. The holder's later claim of 44.798287 USDC is optional for the writer to redeem. Leaving that claim pending puts the realized writer-plus-swapper difference at **+97,897 gas**, while 44.798287 USDC remains reserved for the holder.

The exercise control is a separately signed ordinary v4 purchase of exactly **0.683634796190046459 WETH**, the physical amount delivered by the option. It uses the historical ordinary USDC/WETH pool at the same initial closing mark. The holder also received **4.408968 USDC** on exercise. The comparison excludes the ordinary top-up both routes would need to reach the full 0.75 WETH target. In the cap and lapse branches the ordinary control includes no contingent claim. Totals count only the post-bid actions shown, excluding opening, deposits, approvals, bidding, unrelated swaps and financing.

## What the writer actually received

Both deposits cost the same Safe **0.999999999999999644 WETH** per position and zero USDC. Ordinary and covered prices, per-swap token deltas and the LP fee setting agree in each paired path. Each withdrawal landed at the same mark as its comparison. The verifier reconciles the Safe wallet against all WETH and USDC transfers, verifies the covered payout event and locates the actual negative liquidity change on the official PoolManager in each path.

| Outcome | Writer WETH | Writer USDC | Ordinary WETH | Ordinary USDC | Writer minus ordinary, USDC at the common mark |
|---|---:|---:|---:|---:|---:|
| Lapse | 0.999999999999999643 | 3.760085 | 0.999999999999999643 | 0 | +3.760085 |
| Cap | 0 | 1,810.971397 | 0 | 1,852.009599 | −41.038202 |
| Exercise | 0 | 1,810.333464 | 0.683634796190046459 | 576.142859 | −19.777109 |

The private fork starts at Ethereum block 26,423,850 and locally opens the original November 15 term. Exercise follows the archived closing price. The alternative lapse holds the bid mark through expiry. The synthetic cap crosses ten ticks past the far boundary of the same series. All execution uses the official Ethereum PoolManager on private chain 31337. The two local pools share a 500-pip LP fee and have protocol fees disabled. The archive pool used for the same-quantity spot control retains its historical fee configuration. Gas can vary with wallet state, signature calldata, tick crossings and protocol fees. Reusing these measurements for other dates is a scenario assumption.

## Reproduce and check

The first command verifies signatures, receipts, roles, transfer amounts and gas arithmetic against the checked-in evidence using a fresh local Anvil. Mining additionally requires the repository's normal Solidity artifacts and an Ethereum archive at the pinned block.

```sh
python3 research/rangecall-fork/unsold/sold/replay.py
git submodule update --init --recursive
forge build
python3 research/rangecall-fork/unsold/sold/replay.py --mine /tmp/uhi-sold-exits.json.gz
python3 research/rangecall-fork/unsold/sold/replay.py --verify /tmp/uhi-sold-exits.json.gz
```

The mining entry uses the fork harness's random Anvil accounts and local Unix socket. The purchaser, curator, ordinary swapper, Safe address and Safe owner are distinct. Each fresh run generates new identities and transaction hashes. The evidence preserves both the outer signed transaction and the Safe authorization for each successful writer action, plus the reverted live redemption. [Runner and verifier](replay.py)
