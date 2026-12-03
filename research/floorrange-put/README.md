# Would a plain LP and a put do the same job?

**At a below-floor exit, a fixed put can match the gross hedge.** The range holds its maximum WETH quantity `q`, known at opening. If a put on exactly `q` could be exercised at the same price `S` and strike `K`, its intrinsic value would equal FloorRange’s incremental principal, `q(K−S)`, before token rounding. FloorRange also unwinds the LP position and immediately pays escrowed quote. A cash-settled put holder still owns the WETH unless they sell it.

**Signed example.** In one local block the covered LP delivered 84.020495 BASE for 77.251393 QUOTE while a plain LP withdrew the same BASE principal. At the common 0.75 mark the gross hedge was 14.236022 QUOTE. The writer’s fees were worth 0.046605, leaving an observed marked LP advantage of 14.189417. Only the FloorRange exercise and plain withdrawal were executed. [Receipt](https://github.com/vexi-v1/uhi11-hooks/blob/4f64d2d/demo/floorrange/example-receipt.json)

## If the put is held to expiry

Use all 28 funded scenarios in the original Nov 5–Dec 2, 2026 USDC/WETH study. Both investors start with the same 1,000 USDC LP position plus `p` cash. The put buyer spends `p`; the FloorRange LP keeps it and pays 26.5% of diluted post-funding fees. Both LPs exit and mark their tokens to USDC on the same block. Assume zero-cost conversion and hold USDC until midnight. The hypothetical European put then pays `q max(K−S_midnight,0)` at the pool mark. No gas, interest, market impact or fees for the option trade. Real cash budgets at opening are 1,000+`p`. [Original replay](https://github.com/vexi-v1/uhi11-hooks/blob/4f64d2d/research/v4-term-replay/PROTOCOL.md)

| Per 1,000 USDC LP | FloorRange gross | Midnight put gross | Put premium giving equal LP outcomes |
| --- | ---: | ---: | ---: |
| Nov 5 early exercise | 0.7193 | 0 | −0.5176 to −0.5142 |
| Nov 14 early exercise | 5.7729 | 2.1339 | −2.9015 to −2.7923 |
| Nov 20 early exercise | 2.6423 | 0 | −2.0093 to −2.0039 |
| Mean, first 14 | 0.4637 | 0.1524 | 0.0606–0.0793 |
| Mean, last 14 | 0.1887 | 0 | 0.2235–0.2440 |
| Mean, all 28 | 0.3262 | 0.0762 | **0.1420–0.1616** |

A negative threshold means the early floor beat even a free put held to expiry. At a fixed 0.25 USDC premium the put won 20/28 dates yet lost 0.0884–0.1080 on average. The break-even is an ex-post average at the observed pool marks. It does not establish an available premium or rank early liquidation strategies.

## What could a buyer actually trade?

On Nov 20 the listed $1,600 put traded at $2.986764/ETH near hypothetical funding, and at $20.128250/ETH 21 seconds after the LP’s early exit. Its index was still above strike at the latter trade. The price shows material time value even with zero intrinsic value. Both prints were seller-initiated; they establish neither a matching entry ask nor execution at both prices. The LP needed 0.581663 WETH at a $1,614.91 strike. [Entry print](https://history.deribit.com/api/v2/public/get_last_trades_by_instrument_and_time?instrument_name=ETH-21NOV26-1600-P&start_timestamp=1795138111795&end_timestamp=1795138111795&include_old=true) · [Exit print](https://history.deribit.com/api/v2/public/get_last_trades_by_instrument_and_time?instrument_name=ETH-21NOV26-1600-P&start_timestamp=1795200511641&end_timestamp=1795200511641&include_old=true)

On Dec 1 a buyer paid $1.987416/ETH for five ETH of $1,550 puts at 01:31 UTC. The LP needed 0.613493 WETH at $1,531.55 and paid 0.237647 USDC in fees for its floor. The smallest order was 1 ETH; the illustrative prorated premium of $1.219267 could not buy that fractional lot on that instrument. Both listed contracts expire at 08:00 UTC, eight hours after modeled term end, and settle to ETH using a 30-minute venue index average. Exact size, strike, pool basis and early liquidity matter. These cases leave the cost ranking of executable strategies open. [Dec 1 print](https://history.deribit.com/api/v2/public/get_last_trades_by_instrument_and_time?instrument_name=ETH-2DEC26-1550-P&start_timestamp=1796088674842&end_timestamp=1796088674842&include_old=true) · [Venue specification](https://support.deribit.com/hc/en-us/articles/31424939096093-Inverse-Options)

From the repository root, run `python3 research/floorrange-put/compare.py` offline using the published fixture and daily results. `python3 research/floorrange-put/fetch_nearby.py` re-reads the three exchange prints and both minimum sizes. [Comparison assumptions](PROTOCOL.md) · [Plain LP plus idle cash](../floorrange-cash/README.md).
