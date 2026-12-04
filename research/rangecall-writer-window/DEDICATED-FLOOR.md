# Can an LP lock in a minimum share of a future sale?

A curator can open a series whose auction pays a minimum to a writer **if the
writer's full deposit succeeds and the lot sells**. The terms calculator chooses
the smallest permitted reserve that meets the writer's target even at the last
legal second, and fits the buyer's ceiling in at least one supplied block.
The existing hook already enforces those terms. Its immutable curator alone
can open a series. An ordinary writer can inspect terms and choose whether to deposit.
It cannot change an open auction or veto a cheaper bid after depositing.
[Curator, funding and sale code](../../src/rangecall/RangeCallHook.sol) · [Study choices](FLOOR-PROTOCOL.md).

| Selected lot and writer target | Buyer ceiling | Last-second writer claim at 20 bp | Least qualifying reserve | Last-second claim at those terms | Ask at original 01:59:11 block |
| --- | ---: | ---: | ---: | ---: | ---: |
| Nov 15, 1 WETH lot, 23.808164 USDC minimum | 25.142888 | 3.615582 | 132 bp | 23.848788 | 24.128193 |
| Nov 6, 1.513622 WETH midpoint-sized lot, 7.141589 USDC minimum | 10.000000 | 6.867132 | 21 bp | 7.210488 | 7.498668 |
| Nov 6, full 7.046082 WETH addition, same minimum | 10.000000 | 31.967283 quoted; exceeds buyer ceiling | No rate | — | — |

On November 15 a 20 bp late sale leaves the writer **20.192582 USDC** short of
the measured floor against the original wait-until-close alternative. The 132 bp
terms leave 0.040624 USDC above it. On November 6 the illustrative writer target
equals the previously signed midpoint-sized bid. The old late sale misses it by
0.274457 USDC. The 21 bp terms clear it by 0.068899 USDC. The original full lot
costs at least 15.983642 USDC even at the permitted 10 bp minimum. Dividing inventory
addresses the budget only in the smaller case. The outside spot purchase on that
date remained cheaper. Neither seller submitted these terms. [November 15 economic bounds](../rangecall-fork/joint/README.md)
· [November 6 sizing and outside spot](../rangecall-new-v3-ranges/first-offer/PARTIAL-LOT.md).

The eligible reserve ranges at the recorded dates are **132–139 bp** and **21–29 bp**.
Both dates had actual Ethereum blocks at 01:59:11 and 01:59:59 UTC. Four private
chain-31337 forks used the production hook, actual Ethereum v4 PoolManager, USDC,
WETH and a locally funded Safe. Each recorded a bid at the latter second and a
writer `claimPremium` transfer in the next local block. The receipt verifier recovers
the Safe and outer signatures and checks Safe → PoolManager → writer USDC transfers.
The hooked pools were funded privately and kept at the bid mark through the sale.
[Nov 15 final block](https://etherscan.io/block/26417266) · [Nov 6 final block](https://etherscan.io/block/26352677).

## Why a stranger's deposit cannot lower the premium past the computed floor

Let the intended writer keep `s` shares. At opening set `maxBase = baseOf(s)`, the BASE
removable on the all-BASE side (rounded down). The deposit can cost one more raw BASE atom.
The cap applies to the whole series, including any previous or later deposits.
Use the hook's Q96 base-removal ratio `n/d` for the chosen token order. Then
`baseOf(t) = floor(t × n / d)`. The largest total liquidity the cap permits is
`T = min(2^128 − 1, ceil((maxBase + 1) × d / n) − 1)`. With the writer still holding
all `s` shares, every admitted total lies between `s` and `T` and produces the
same removable BASE and whole-lot auction curve. That curve includes the twice-rounded
strike, rounded reserve, cap on the opening ask, and integer Dutch decrement.

The smallest possible writer allocation is bounded by
`floor(lastLegalAsk × s / T)`. It allows for others joining or withdrawing before
the applicable deadlines. If the pool or wallet cannot fund the maximum total, that
bound is conservative. The included lots have `T = s`. The rounded cap can still
admit small outsiders in other ranges: in the two-token-order tests 1,000,000,000
writer shares leave room for **14** additional shares. A late 48,930-atom bid pays
the writer **48,929** when those shares are filled, even if the other LP had withdrawn
and rejoined. A 15th additional share is rejected. A stranger who deposits 15 shares
*first* can prevent the writer's planned full deposit. The writer keeps its funds
when that deposit reverts. This design gives no address an exclusive reservation.
[Dual-order PoolManager tests](../../test/rangecall/RangeCallDedicatedFloor.t.sol).

No bid means zero premium. Getting funded still depends on the live curator, available
series capacity, valid fee/tick spacing and schedule, price distance, balances and
allowances. A premature strike touch or earlier competing bid can end availability.
The floor concerns the premium. Swap fees, other settlement proceeds, and future
LP performance have separate economics.

## Include gas when it belongs in the writer's target

Each separate premium claim consumed **96,119 gas**. At 1 gwei and the respective
study marks, budget 0.176308 USDC on November 15 or 0.214955 on November 6, rounded up
to quote atoms. Adding these as explicit costs lifts the lowest reserves to **133 bp**
and **22 bp**, with last asks of **24.029366** and **7.553845 USDC**. These are calculator
results. Only 132/21 and their 20 bp controls were signed in this exercise. A writer
can also collect the premium during redemption. Charge gas once if the supplied
economic floor already includes that transaction. Actual future gas and token
conversion costs remain variable.

## Reproduce or quote an actual block

```sh
study=research/rangecall-writer-window
python3 "$study/floor.py" examples
python3 "$study/floor_proof.py" --archive
FOUNDRY_PROFILE=rangecall forge test --match-path test/rangecall/RangeCallDedicatedFloor.t.sol
python3 "$study/floor.py" quote --ticks 198340 199060 --base-index 1 \
  --writer-shares 2038041899743469 --auction 1793926800 1793930400 \
  --writer-min 7141589 --buyer-max 10000000 --min-lot-quote 1000000 \
  --gas-budget 214955 --blocks 26352673 26352677
```

`--blocks` reads finalized mainnet headers. `--seconds` accepts hypothetical times
offline; it cannot establish block inclusion. Use the pool's actual configured
`minLotQuote` and verify the deposit and entry conditions before acting. To recover
the saved signatures completely offline, omit `--archive`. To mine a new sample,
initialize the pinned submodules, run `FOUNDRY_PROFILE=default forge build`, then
`python3 "$study/floor_proof.py" --mine /tmp/uhi-floor-claims.json.gz`. The harness
signs only through private local Anvil IPC.
