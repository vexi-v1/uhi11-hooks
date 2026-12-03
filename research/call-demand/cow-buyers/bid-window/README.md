# Two WETH limit orders were already registered at the daily bid

On **two of 28 dates**, an Ethereum CoW order that would later fill for 0.70–0.80 WETH was already registered by the 01:59:11 UTC RangeCall bid. Both signatures recovered to the recorded owner. Both owners had enough USDC and allowance for the eventual selected fill at bid. Each order required a better price than any of the five direct pools quoted at that block. Both ultimately filled through CoW. No premium payment or RangeCall use was observed. [Fixed selection and cutoffs](PROTOCOL.md) · [Ledger and evidence](results.json.gz)

| November 5–December 2, 2026, daily bid through 23:59:11 UTC | Fills | Distinct order UIDs |
| --- | ---: | ---: |
| All official GPv2Settlement Trades | 315,374 | 283,794 |
| Native USDC sold for WETH | 5,542 | 3,813 |
| Selected fill received 0.70–0.80 WETH | 37 | 37 |
| Official orderbook creation at or before that day's bid | 2 | 2 |

The 37 selected orders came from **16 protocol owner addresses** across 21 dates. One fill received exactly 0.75 WETH. For **33 fills from 12 addresses**, the owner paid the USDC and received the WETH directly in the receipt. The test reconciled both token movements, including checking the declared, UID-bound recipients of competing trades in bundles. Four fills remain outside that attribution. All 37 orders reported ERC-20 sell and buy balances. None had an onchain fill or presignature recorded by its bid block. The two advance orders had authenticated EIP-712 signatures. Address counts do not identify people. [Official CoW settlement](https://github.com/cowprotocol/contracts/blob/main/src/contracts/GPv2Settlement.sol)

## What the two owners could do

| At 01:59:11 UTC on the fill date | November 12 | November 20 |
| --- | ---: | ---: |
| Already registered for | 27d 22h 05m | 1d 16h 31m |
| Signed total sell / minimum buy | 1,500 USDC / 0.75 WETH | 6,666 USDC / 3.871080139372822299 WETH |
| Original valid until, UTC | Nov 14, 03:52:57 | Jan 30, 2027, 09:37:00 |
| Wallet USDC / WETH / native ETH | 5,874.580060 / 0 / 0.020824 | 5,301.016000 / 14.362217 / 18.766733 |
| Maximum USDC at the signed ratio for 0.75 WETH | 1,500.000000 | 1,291.500000 |
| Lowest direct exact-output quote for 0.75 WETH | 1,536.925460, v3 500 | 1,299.342079, v3 100 |
| Selected actual payment / receipt | 1,499.998198 / 0.750355990181121759 | 1,364.984000 / 0.792716205931709319 |
| Implied minimum WETH for that partial payment | 0.749999099000000000 | 0.792673635307781650 |

**November 12** was an almost complete fill of a 1,500 USDC order registered October 15. At 14:18:47 UTC the owner paid settlement and received WETH in a four-trade bundle. The three other signed orders had different owners and receivers. The wallet transferred its entire WETH receipt to another address at 23:38:11 and closed the window with zero WETH. A separate 0.001802 USDC fill completed the order the following day. [Original signed terms](https://api.cow.fi/mainnet/api/v1/orders/0x04fe6081401e9c24eba405c40b831df5b3d718f239ef0d4fbf46afc1b3f9ce22c5624f1e7edd5551c6de7070d3b1263f87820af66af7db19) · [Selected settlement](https://etherscan.io/tx/0xa663af6df5ca34c6b2f957f1c2f5467e4ba265c2552739d72247b7dc63566edd) · [WETH transfer](https://etherscan.io/tx/0xacf1d8037de9ac6d5f8ac45057d0c6123c767a35ecded89709536dece232aaa4)

**November 20** was the final slice of a larger, partially fillable order. The 01:59 wallet was 1,364.984 USDC below the full signed amount. At 04:35:35 it spent the entire 5,301.016 USDC on 3.079840683320192100 WETH. At 04:43:35 another address transferred it 20,333 USDC. Three minutes later the selected fill used 1,364.984 USDC to complete the order. The wallet already held 14.362217 WETH at bid. It ended the window with 25.524607 WETH. [Original signed terms](https://api.cow.fi/mainnet/api/v1/orders/0x14dd0a99291f546c92b578b1d15b770e8bd1ba82aa7d7e3dc5b37407e6e83a6733e6ae41c3c67465ec4dca8a500a74f6449114576b5daf3c) · [Funding transfer](https://etherscan.io/tx/0x90f1fd975ba32f34633d8a48f5b9a6c19010a9716cb022b58244f0f973b62f30) · [Selected settlement](https://etherscan.io/tx/0x9151e6e81801a347bb7c1f180f1c56d7657cb446e66bfb8644fe1638b75f710f)

Both orders were valid, unfilled, approved for the vault relayer and allowed partial fills. Neither owner used internal vault balances. The November 12 wallet could fund the whole signed order. The November 20 wallet could fund the selected slice. At each bid the confirmed price requirement for 0.75 WETH excluded an immediate purchase on canonical v4 500 and v3 100/500/3000/10000. Marketability on other venues and private solver inventory remains unknown.

## How much advance notice was observable?

| CoW creation timestamp to first selected fill per UID | UIDs | At settlement timestamp | Within 1 minute | Within 5 minutes | Within 1 hour | Median | p90 | Longest |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All selected | 37 | 12 | 35 | 35 | 35 | 15.975s | 39.300s | 28d 10:25:30 |
| Excluding CoW-labelled liquidity orders | 25 | 0 | 23 | 23 | 23 | 20.743s | 40.476s | 28d 10:25:30 |

All 12 settlement-timestamp entries were flagged as liquidity orders by CoW. The remaining 25 orders belonged to 13 addresses. Of these, 23 appeared 11.964–40.476 seconds before their selected fill. The other two waited 43h 18m 36s and 28d 10h 25m 30s. This makes a long-resting, price-sensitive limit buyer a documented pre-bid comparison. Its observed alternative was to wait for the price without paying a RangeCall premium. The shorter waits support studying execution-time routing. They leave a solver's willingness to carry and pay for an earlier right unmeasured.

Coverage is conditional on an actual fill inside the daily windows and the selected per-fill WETH size. The orderbook's retrospective creation timestamp establishes recorded lead time. Private signing time, live solver visibility at every earlier instant, unfilled orders, demand persisting until expiry and willingness to pay for physical settlement remain unknown.

## Reproduce

From the repository root, use Python 3.11+ and Foundry. The first command refetches the Ethereum log census and orderbook records using a local cache. The second verifies UID hashes, recovers both advance signers on the local EVM, checks the reported transfers and recomputes summary statistics from the saved evidence. Live RPC replay also checks canonical block hashes and reconciles both pilot dates' full log digests.

```sh
cd research/call-demand/cow-buyers/bid-window
python3 census.py --cache /tmp/cow-28-day-cache --out /tmp/cow-28-day.json.gz
python3 census.py --verify results.json.gz
```
