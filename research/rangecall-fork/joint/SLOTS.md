# When could both sides accept the auction price?

On November 15, the fitted 134 bp auction offered a jointly acceptable price during
**164 whole seconds**. Ethereum produced **14 blocks** in that interval, from
01:57:23 to 01:59:59 UTC. The 20 bp auction had zero price-compatible seconds.
These thresholds come from the original 0.75 WETH study, which compared waiting
until close under both ordinary LP withdrawal orderings. They use the common
break-even interval under zero gas, 1 gwei and historical median gas. The writer
owned the whole enrolled lot. Rounding the exact bounds inward to transferable
USDC atoms gives a writer minimum of **23.808164** and a buyer maximum of
**25.142888**. Other buyer strategies and other dates can change the interval.
[Two-sided comparison and signed transactions](README.md) · [Historical headers](slot-headers.json).

| Fixed price rules | Contract-compatible UTC seconds, inclusive | Potential mainnet slots | Observed execution blocks |
| --- | --- | ---: | ---: |
| Original 20 bp, measured economic bounds | None | 0 | 0 |
| Fitted 134 bp, same economic bounds | 01:57:16–01:59:59 | 14 | 14 |
| Half-share LP requires 12.242266 USDC, buyer caps at 24.490253 | 01:59:10–01:59:11 | 1 | 1 |
| Same, LP requires one more USDC atom | 01:59:10 only | 0 | 0 |
| Full-share LP and buyer each set 33.271333 USDC | 01:33:35 only | 1 | 0 |
| Both instead set the next slot's 33.202686 USDC | 01:33:47 only | 1 | 1 |

The half-share rows are teaching limits around the original scheduled bid. Only
01:59:11 had a block. Its 24.484533 USDC ask yields
`floor(24,484,533 / 2) = 12,242,266` atoms for the LP. Increasing this minimum by
one atom removes the sole slot. If that block has already been observed, a new bid
cannot enter it. The final two rows illustrate a genuine missed slot using invented
limits that each isolate exactly one second. Block 26,417,134 was timestamped
01:33:23 and its direct child 26,417,135 was timestamped 01:33:47.
[Original scheduled block](https://etherscan.io/block/26417262) · [Parent before the missed slot](https://etherscan.io/block/26417134) · [Child after the missed slot](https://etherscan.io/block/26417135).

Mainnet execution payloads must use their beacon slot's timestamp. This study uses
the 12-second schedule, aligned to a verified Ethereum execution header. Each
observed block matches the slot grid. Historical lookups include both bracketing
headers and check every intervening parent hash and height. For a future auction
the CLI reports possible slots; block production, inclusion and pool state are
still unknown. [Consensus payload validation](https://ethereum.github.io/consensus-specs/specs/bellatrix/beacon-chain/#process_execution_payload) · [Ethereum mainnet timing configuration](https://github.com/eth-clients/mainnet/blob/main/metadata/config.yaml).

The original signed 134 bp bid used private chain 31337 at November **16**, 01:58:43.
The historical Ethereum reference was November **15**, 01:59:11. Both represented
3,551 elapsed auction seconds and produced the same ask. The observed ordinary v4
pool stayed at or above tick 201502 from the opening observation through the last
qualifying block, at least 172 ticks from the 201330 strike. Only the private fork
contained this RangeCall sale. The seller's personal floor guides its decision to
supply the lot. The hook can still accept a later cheaper bid once the LP is committed.

## Check a quote

Use the same observation, lot and eligibility checks for both parties. The buyer
planner checks the frozen auction and the bid-distance rule. The writer planner
uses the LP's actual shares and the rounded premium entitlement; that personal floor
is before gas. Pass the buyer's first affordable future second and the writer's last
acceptable second to `plan`. Use zero if either planner reports no eligible second.
[Buyer planner](../../../docs/rangecall/BID-WINDOW.md) · [Writer planner](../../../docs/rangecall/WRITER-WINDOW.md).

```sh
tool=research/rangecall-fork/joint/slots.py
python3 "$tool" plan --buyer-next 1794707950 --writer-last 1794707951 --observed 1794704399
```

With the full funded curve available, `quote` computes both limits directly. Supply
the opening ask and reserve in raw token units, LP shares and total liquidity,
the buyer's maximum, and the LP's minimum after share allocation. The auction end
is exclusive. This calculation holds the supplied curve and shares fixed. Use the
on-chain planners above for phase, touch and distance eligibility before relying on
a projection.

```sh
python3 "$tool" quote --auction 1794704400 1794708000 --prices 44798288 24204224 \
  --shares 1 2 --buyer-max 24490253 --writer-min 12242266 --observed 1794704399
```

Without `--rpc`, `observedBlocks` is null. Add `--rpc` to read finalized historical
Ethereum headers and see actual blocks. A still-unfinalized window retains its
projection. To reproduce the table offline or recheck both archived ranges against
the network, run the following commands. The live check uses the public Ethereum
RPC by default or `UHI_ARCHIVE_RPC` when set.

```sh
python3 "$tool" example
python3 "$tool" example --rpc
```
