"""Daily, unlevered one-WETH NAV and conservative strategy comparisons (basis points)."""

import argparse
import gzip
import json
from decimal import Decimal as D
from decimal import getcontext
from pathlib import Path
from statistics import mean

from capture import ETH, HERE, Q96, Q128, B, P

getcontext().prec = 90
USDC = 10**6
S = ("plain", "writer", "buffer")
PAIRS = (("writer", "plain"), ("buffer", "plain"), ("writer", "buffer"))
CEIL = B["ceil_div"]


def price(point):
    return D(10**12) * Q96**2 / int(point["sqrt"]) ** 2


def value(tokens, mark):
    usd, weth = tokens
    return D(usd) / USDC + D(weth) * mark / ETH


def fees(obs, size, depth, difference=False):
    """[low,high] raw USDC/WETH on historical fee flow with synthetic lot dilution."""
    lo = obs.get("preCapBlockGrowthLowX128", obs["growthLowX128"])
    hi = obs["growthHighX128"]
    # One atomic unit per token covers fractional fee-growth and collection rounding
    # in each compared position (two units for their difference).
    low = [max(0, size * x * depth // ((depth + size) * Q128) - 1) for x in lo]
    high = [(CEIL(size * x, Q128) + (2 if difference else 1)) if x else 0 for x in hi]
    if "inputFeeThroughCapAtoms" in obs:
        for j, x in enumerate(obs["preCapBlockGrowthHighX128"]):
            bound = (CEIL(size * x, Q128) + 2 if x else 0) + obs[
                "inputFeeThroughCapAtoms"
            ][j]
            high[j] = min(high[j], bound)
    if difference:
        low = [-1 if x else 0 for x in high]
    assert all(a <= b for a, b in zip(low, high))
    return low, high


def daily(day, keep):
    matched = day["matched"]
    end = day["held"] if keep else matched
    bid, mark = price(day["bid"]), price(end)
    lo, hi = (B["bounds"](t)[1] for t in day["ticks"])
    full, small = day["liquidity"], day["bufferLiquidity"]
    depth = day["depthFloor"]
    assert 0 < small <= full and depth > 0
    quote = day["swap"]
    cost = quote["wethWei"] if quote else 0
    if quote:
        assert day["cash"] == quote["exactOutUSDC6"]
        assert cost == min(
            x["wethWei"] for x in quote["offers"].values() if "wethWei" in x
        )

    def principal(size, spend, point):
        # Currency0 is USDC. Account for mint round-up, burn round-down and idle wei.
        minted = CEIL(size * (hi - lo), Q96)
        residual = ETH - spend - minted
        assert 0 <= residual and residual * (Q96) < (hi - lo) + Q96
        weth, usd = P["principal"](size, lo, hi, int(point["sqrt"]))
        return usd, residual + weth

    p, w = principal(full, 0, end)
    pwr, wwr = principal(full, 0, matched)
    pb, wb = principal(small, cost, end)
    lead = {
        "plain": value((p, w), mark),
        "writer": value(
            (
                pwr + day["cash"] + day["strike"] - day["cashClaim"],
                wwr - day["physical"],
            ),
            mark,
        ),
        "buffer": value((pb + day["cash"], wb), mark),
    }
    size_by = {"plain": full, "writer": full, "buffer": small}
    by = {}
    for name in S:
        paid = fees(
            (matched if name == "writer" else end)["fees"], size_by[name], depth
        )
        by[name] = [(lead[name] + value(x, mark) - bid) * 10000 / bid for x in paid]
    common = (
        fees(matched["fees"], full - small, depth, True)
        if full != small
        else ([0, 0], [0, 0])
    )

    def change(a, b):
        principal_delta = lead[a] - lead[b]
        # Scaling the same historical LP fee stream: writer and plain have identical units.
        # Buffer's smaller cash-funded position gives up only the marginal fee on the removed units.
        loss = [value(common[0], mark), value(common[1], mark)]
        if a == "buffer":
            # Same-close ordinary LP strategies have the entire held horizon in common.
            fee_loss = (
                fees(end["fees"], full - small, depth, True)
                if full != small
                else ([0, 0], [0, 0])
            )
            lo_delta, hi_delta = -value(fee_loss[1], mark), -value(fee_loss[0], mark)
        else:
            lo_delta, hi_delta = loss if b == "buffer" else [D(0), D(0)]
            if end["block"] != matched["block"]:
                post_lo, post_hi = fees(end["postCapFees"], size_by[b], depth)
                lo_delta -= value(post_hi, mark)
                hi_delta -= value(post_lo, mark)
        return [(principal_delta + v) * 10000 / bid for v in (lo_delta, hi_delta)]

    return {
        "date": day["date"],
        "principalBp": {k: (n - bid) * 10000 / bid for k, n in lead.items()},
        "returnBp": by,
        "pairedBp": {a + "-" + b: change(a, b) for a, b in PAIRS},
        "principalUSDC": lead,
        "bidUSDC": bid,
        "markUSDC": mark,
    }


def tail(rows, n, upper):
    """Report date identities only after establishing membership under all fee bounds."""
    result = {}
    sign = -1 if upper else 1
    best_case, worst_case = (1, 0) if upper else (0, 1)
    for strategy in S:

        def rank(row, index, strategy=strategy):
            return sign * row["returnBp"][strategy][index], row["date"]

        ordered = sorted(rows, key=lambda r: rank(r, best_case))
        chosen, rest = ordered[:n], ordered[n:]
        assert max(rank(r, worst_case) for r in chosen) < min(
            rank(r, best_case) for r in rest
        ), "fee bounds leave tail membership unresolved"
        result[strategy] = {
            "bp": [mean(r["returnBp"][strategy][i] for r in chosen) for i in (0, 1)],
            "dates": sorted(r["date"] for r in chosen),
        }
        if strategy == "plain":
            result["pairedBpOnOrdinaryDates"] = {
                k: [mean(r["pairedBp"][k][i] for r in chosen) for i in (0, 1)]
                for k in rows[0]["pairedBp"]
            }
    return result


def summary(rows, n):
    return {
        "n": len(rows),
        "tailSize": n,
        "meanBp": {
            s: [mean(r["returnBp"][s][b] for r in rows) for b in (0, 1)] for s in S
        },
        "meanPairedBp": {
            s: [mean(r["pairedBp"][s][b] for r in rows) for b in (0, 1)]
            for s in rows[0]["pairedBp"]
        },
        "positivePairedDays": [
            {s: sum(r["pairedBp"][s][b] > 0 for r in rows) for s in rows[0]["pairedBp"]}
            for b in (0, 1)
        ],
        "worst": tail(rows, n, False),
        "best": tail(rows, n, True),
    }


def report(data):
    # Even crossing every usable tick on every captured swap leaves <1 atom of
    # synthetic position fees attributable to Q128 step-wise growth truncation.
    max_steps = sum(w["events"]["Swap"] for w in data["windows"]) * (
        2 * 887272 // 10 + 4
    )
    assert max(d["liquidity"] for d in data["days"]) * max_steps < Q128
    result = {}
    for mode in ("matched", "keep"):
        daily_rows = [daily(d, mode == "keep") for d in data["days"]]
        groups = {
            "early": [r for r in daily_rows[:14] if r["date"] != B["FIT"]],
            "late": daily_rows[14:],
            "pooled": [r for r in daily_rows if r["date"] != B["FIT"]],
            "all": daily_rows,
        }
        result[mode] = {
            "daily": daily_rows,
            "windows": {
                k: summary(g, 3 if k in ("early", "late") else 6)
                for k, g in groups.items()
            },
        }
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "capture", nargs="?", type=Path, default=HERE / "observations.json.gz"
    )
    args = p.parse_args()
    with (gzip.open if args.capture.suffix == ".gz" else open)(
        args.capture, "rt"
    ) as source:
        result = report(json.load(source))
    print(
        json.dumps(
            result, default=lambda x: format(x.quantize(D(".000000001")), "f"), indent=2
        )
    )
