"""Cash claims and minimum premia for the observed position at the current hook widths."""
from pathlib import Path

from replay import Q96, ceiling, read, sqrt_tick


def compare():
    archive = read(Path(__file__).with_name("results.json"))
    positions = archive["positions"]
    eligible = [(row, positions[row["positionId"]]) for term in archive["terms"]
                for row in term["candidates"]
                if 480 <= positions[row["positionId"]]["width"] <= 960 and row["passesFinalistMinLot"]]
    assert len(eligible) == 27 and len({row["positionId"] for row, _ in eligible}) == 1

    claims = 0
    reserves = {10: 0, 20: 0}
    for row, position in eligible:
        strike = row["strikeUsdcAtoms"]
        for bps in reserves:
            reserves[bps] += ceiling(strike * bps, 10_000)
        if row["nearTouch"] is None:
            assert row["capTouch"] is None
            continue
        # The first entering swap also crosses the far edge, so all WETH principal converts to USDC.
        assert row["nearTouch"] == row["capTouch"] and row["positiveThroughClose"]
        low, high = sqrt_tick(position["lower"]), sqrt_tick(position["upper"])
        quote_principal = int(row["liquidity"]) * Q96 * (high - low) // high // low
        # RangeCallMath.capQuote uses three floor divisions for WETH as currency1.
        base = int(row["wethWei"])
        cap = (base * Q96 // high * Q96 // low) * (high - low) // high
        claims += min(cap, max(0, quote_principal - strike))
    return claims, reserves


if __name__ == "__main__":
    claims, reserves = compare()
    for bps, premium in reserves.items():
        print(f"{bps} bp: claims {claims} - minimum premium {premium} = {claims - premium} USDC atoms")
