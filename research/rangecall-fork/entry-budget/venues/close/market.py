"""Price equal WETH targets across the two authenticated November 15 Ethereum snapshots."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
morning = runpy.run_path(str(HERE.parent / "market.py"))
f, d, v3, FORK, TARGET, CASH = (morning[k] for k in ("f", "d", "v3", "FORK", "TARGET", "BALANCE"))
FEES = [None, *v3.TIERS]


def pinned(when):
    number, expected = when["block"], when["hash"]
    header = f.archive("eth_getBlockByNumber", hex(number), False)
    assert header["hash"] == expected and int(header["timestamp"], 16) == when["timestamp"]
    pin = {"blockHash": expected, "requireCanonical": True}

    def read(to, sig, *args):
        return d.words(f.archive("eth_call", {"to": to, "data": d.calldata(sig, *args)}, pin))

    return read


def states(read, anchor):
    assert read(v3.QUOTER, "factory()") == [int(v3.FACTORY, 16)]
    assert read(v3.QUOTER, "WETH9()") == [int(f.WETH, 16)]
    assert read(f.QUOTER, "poolManager()") == [int(f.MANAGER, 16)]

    def inspect(fee):
        if fee is None:
            pid = f.pool_id(f.key(10, d.ZERO))
            slot = read(f.STATE, "getSlot0(bytes32)", pid)
            assert pid == f.HISTORICAL_POOL_ID and slot == anchor["slot0"]
            return dict(
                protocol="v4",
                fee=500,
                pool=pid,
                slot0=slot,
                liquidity=read(f.STATE, "getLiquidity(bytes32)", pid)[0],
            )
        (address,) = read(v3.FACTORY, "getPool(address,address,uint24)", f.USDC, f.WETH, fee)
        assert address, "The five preselected venues must all exist at these two blocks."
        pool = f"0x{address:040x}"
        assert [read(pool, getter)[0] for getter in ("token0()", "token1()", "fee()", "factory()")] == [
            int(f.USDC, 16),
            int(f.WETH, 16),
            fee,
            int(v3.FACTORY, 16),
        ]
        return dict(
            protocol="v3",
            fee=fee,
            pool=pool,
            slot0=read(pool, "slot0()"),
            liquidity=read(pool, "liquidity()")[0],
        )

    with ThreadPoolExecutor(3) as threads:
        return list(threads.map(inspect, FEES))


def price(read, venues, amounts, *, exact_input):
    """Quote each positive quantity against each venue. Keep the candidate list in tie-break order."""
    method = "quoteExactInputSingle" if exact_input else "quoteExactOutputSingle"
    key = f.key(10, d.ZERO)

    def per_venue(venue):
        result = {}
        for qty in sorted(set(amounts)):
            if venue["protocol"] == "v4":
                output = read(f.QUOTER, method + f"(({d.KEY},bool,uint128,bytes))", f"({key},true,{qty},0x)")
            else:
                output = read(
                    v3.QUOTER,
                    method + "((address,address,uint256,uint24,uint160))",
                    f"({f.USDC},{f.WETH},{qty},{venue['fee']},0)",
                )
            assert output[0] > 0
            result[qty] = output[0]
        return result

    with ThreadPoolExecutor(3) as threads:
        tables = list(threads.map(per_venue, venues))
    return {qty: [t[qty] for t in tables] for qty in set(amounts)}


def best(venues, quotes, *, exact_input=False):
    value = max(quotes) if exact_input else min(quotes)
    venue = venues[quotes.index(value)]
    return value, {k: venue[k] for k in ("protocol", "fee", "pool")}


def capture():
    with gzip.open(HERE.parent / "morning-receipts.json.gz", "rt") as file:
        first = json.load(file)
    prior = json.loads((FORK / "v3/original.json").read_text())
    old = json.loads((FORK / "v3/quotes.json").read_text())
    anchors = dict(bid=first["source"], close=prior["anchor"])
    assert anchors["bid"] == morning["ANCHOR"] and anchors["close"]["hash"] == f.CLOSE_HASH
    bid, close = map(pinned, (anchors["bid"], anchors["close"]))
    venues = dict(bid=states(bid, anchors["bid"]), close=states(close, anchors["close"]))
    archived_bid = json.loads((HERE.parent / "morning.json").read_text())
    assert archived_bid["source"] == anchors["bid"]
    for v, archived in zip(venues["bid"], archived_bid["markets"], strict=True):
        assert all(v[k] == archived[k] for k in ("protocol", "fee", "slot0", "liquidity"))
        assert v["pool"] == archived.get("pool", archived.get("poolId"))
    for v in venues["close"][1:]:
        observed = old["tiers"][str(v["fee"])]
        assert (v["pool"], v["liquidity"], v["slot0"]) == (
            observed["address"],
            observed["liquidity"],
            observed["slot0"],
        )

    def row(spend, weth, residual=None):
        return dict(
            morningSpend=spend, morningWETH=weth, remaining=TARGET - weth if residual is None else residual
        )

    rows = {"wait": row(0, 0)}
    for name, obs in first["policies"]["v3-and-v4"]["routes"].items():
        route = obs["route"]
        spend, got = int(route["quoteSpendRaw"]), int(route["baseReceivedRaw"])
        assert (
            obs["after"]["tokens"] == [got, CASH - spend] and int(route["targetRemainingRaw"]) == TARGET - got
        )
        rows[name] = row(spend, got)
    tail = prior["hookPlusSpot"]["spotWETH"]
    premium, strike, claim = (prior[k] for k in ("premium", "strike", "claim"))
    assert premium == CASH - first["bid"]["after"]["tokens"][1] == morning["PAID"]
    rows["holderTail"] = row(premium, 0, tail)

    def fill(names):
        quantities = [rows[name]["remaining"] for name in names if rows[name]["remaining"]]
        costs = price(close, venues["close"], quantities, exact_input=False)
        for name in names:
            r = rows[name]
            quotes = costs.get(r["remaining"], [])
            cost, winner = best(venues["close"], quotes) if quotes else (0, None)
            r.update(closingQuotes=quotes, closingCost=cost, winner=winner)

    fill(list(rows))
    physical = strike - claim + rows["holderTail"]["closingCost"]
    cash = rows["wait"]["closingCost"] - claim
    assert prior["hookPlusSpot"]["netUSDC"] == strike - claim + prior["hookPlusSpot"]["inputUSDC"]
    assert rows["holderTail"]["closingQuotes"][1:] == [
        old["tiers"][str(fee)]["quotes"]["tail"]["usdc"] for fee in v3.TIERS
    ]
    assert rows["wait"]["closingQuotes"][1:] == [
        old["tiers"][str(fee)]["quotes"]["full"]["usdc"] for fee in v3.TIERS
    ]
    holder = dict(
        premium=premium,
        strike=strike,
        claim=claim,
        inventory=TARGET - tail,
        physicalNet=physical,
        cashNet=cash,
    )

    def gross(name):
        r = rows[name]
        return r["morningSpend"] + r["closingCost"]

    right_total = premium + min(physical, cash)
    signed_totals = [gross(n) for n in ("wait", "ask", "ten", "fiveHundred", "full")]
    if any((a - right_total) * (b - right_total) < 0 for a, b in zip(signed_totals, signed_totals[1:])):
        budgets = [i * 100 * 10**6 for i in range(1, 5)]
        extra = price(bid, venues["bid"], budgets, exact_input=True)
        labels = []
        for spend in budgets:
            out, morning_venue = best(venues["bid"], extra[spend], exact_input=True)
            name = f"extra{spend // 10**6}"
            labels.append(name)
            rows[name] = dict(row(spend, out), morningWinner=morning_venue, morningQuotes=extra[spend])
        fill(labels)

    return dict(
        anchors=anchors, venueStates=venues, target=TARGET, initialUSDC=CASH, rows=rows, holder=holder
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    path = parser.parse_args().output
    if path.exists():
        parser.error("Choose a new path for the archive capture.")
    result = capture()
    with path.open("x") as file:
        print(json.dumps(result, indent=2), file=file)
