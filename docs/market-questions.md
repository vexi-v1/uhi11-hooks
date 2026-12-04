# What would a buyer and an LP actually quote?

The missing observation for RangeCall is a buyer and a writer willing to take opposite sides
of the **same future auction**. Both see the same terms and ordinary spot prices. Each gives
its answer before seeing the other side's response or the subsequent price path. No participant
quotes have been collected. In two historical spot windows, one of 55 order-sized pool legs traced directly to its payer and WETH recipient. That wallet already held enough USDC to buy outright. In a separate CoW settlement a buyer acquired 0.765171 WETH for 1,400 USDC. It held zero USDC at the earlier bid, but had ETH available to convert. The first observed order record appeared nine hours later. Ask when the order becomes known and which assets may actually be spent before that point. [Ordinary buyers and observed funds](../research/call-demand/ordinary-buyers/README.md) · [CoW order, signature and funding](../research/call-demand/cow-buyers/README.md).

## RangeCall

### A first invitation at one posted ask

A facilitator can ask each side to accept or pass without asking either to disclose its maximum or minimum price. Before the LP's withdrawal cutoff, send both the same dated offer with one possible Ethereum slot, the ask at that slot, the writer's pro-rata share, the alternative spot quotes, the matched ordinary LP terms and who pays gas. State how much WETH the LP would deposit and how much the buyer can spend at entry and at close. Identify the same offer and version in both replies.

| Private reply | One decision |
| --- | --- |
| Buyer | “At this ask, with the stated funds and fees, I would bid / pass.” |
| LP | “For this share of the ask I would enroll / pass, knowing the lot stays committed through the cutoff and a later sale may pay less.” |

Record each reply and its receipt time privately before either sees the other's decision. Preserve a pass or a missing reply. Two timely yes replies establish stated interest at this price. Record whether the slot produced a block, whether a bid actually arrived and who funded it separately. [Auction slot calculation](../research/rangecall-fork/joint/SLOTS.md)

A synthetic rehearsal also tried salted commitments and subsequent reveals at a 1.880043-USDC ask. The 01:59:11 UTC slot on November 15 produced block 26,417,262. The answers were synthetic. Seven offline checks covered matching, missing and changed answers or terms. That flow required two commands, two files sent and a separate confirmation per participant. The first invitation uses one private reply per person. Independent receipt times and distinct participants still need corroboration in either process. No human response time or acceptance rate has been measured.

### When each side can also give a price limit

Use one prospective WETH/USDC series with one writer initially supplying approximately 1 WETH
and a buyer who may need 0.75 WETH. Record the source block and time, pool fee and depth, exact
deposited liquidity, strike, cap, withdrawal cutoff, auction schedule, expiry and who pays each
transaction fee. Record how much the ordinary pool currently charges for the whole 0.75 WETH.
Both participants should see that an exercise consumes the right, that only unsold WETH can be
delivered and that a cap crossing converts the holder's remaining entitlement to cash.

| Participant | Response to record privately before auction | Ordinary choice to price at the same time |
| --- | --- | --- |
| Buyer | Maximum total upfront premium in USDC, or pass. How much can you spend now? When will you know whether you need the WETH? How much must arrive on time? Can you fund the strike and purchase any shortfall? | Buy all 0.75 WETH now, buy as much as your entry budget allows, or wait. Record the reason for your choice. |
| Writer | Minimum premium in USDC to enroll this lot, or pass. Would you commit the WETH through the cutoff even if the auction fails or a later bid pays less? When would you otherwise withdraw or move these ticks? | Keep the same WETH in an ordinary v4 range with the same liquidity and retain its fees and withdrawal flexibility. |

Use the buyer's and writer's limits after their own stated costs. Count an overlap only if an
eligible future block can quote an amount both would accept on the same terms. Before the auction, record the possible Ethereum slots. Afterward, count the slots that actually produced blocks and record whether anyone submitted a bid. [Joint limits and historical block check](../research/rangecall-fork/joint/SLOTS.md). If neither covers
the curator's opening cost, record the unpaid amount. With multiple LPs, compare each LP's
minimum with its own pro-rata premium. A writer's stated minimum is a decision about enrolling
the lot. Once it is committed, the contract allows a later valid bid at the lower Dutch price.
A written overlap is an indication of interest. A funded auction receipt provides separate
evidence of execution. [Buyer comparisons](../tools/rangecall-holder/README.md#compare-purchases-before-paying-the-auction-premium) · [Writer premium window](rangecall/WRITER-WINDOW.md).

For a solver, record when the signed customer limit first appeared in a competition, whether the morning wallet can spend the premium and who funds exercise if the solver loses the order. Two observed early UIDs appeared in competitions that had already settled; none of the proposals in those four competitions selected either UID. One local solver could sell WETH in a callback and pay the exercise from proceeds, even with zero token balance. Ask for one premium quote covering both winning the order and taking that exit. [Observed auction lists](../research/call-demand/cow-buyers/bid-window/visibility/README.md) · [Both solver outcomes at a common parent](../research/rangecall-fork/observed-order/solver/no-order/README.md).

## What would reopen the FloorRange decision?

Give a fully funded underwriter and an LP one proposed term with the same floor, range, capital,
fee tier and expiry. The LP reports the largest **share of earned post-funding swap fees** it
would give up and whether it could instead keep USDC aside or withdraw and sell its WETH.
The underwriter reports the smallest share it would accept, the quote collateral it can lock,
its financing cost and whether buying WETH at the floor is desirable. Compare the two shares
within the hook's auction bounds. Record a pass on either side and the ordinary choice that
participant preferred. On terms that expire without exercise, the LP still gives up its agreed
share of earned fees. [Tested fee-share thresholds](../research/floorrange-share/README.md) · [Underwriter's standing spot alternative](../research/floorrange-standing-bid/README.md).
