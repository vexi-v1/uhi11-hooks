"""Capture 0.75 WETH entry, premium-budget entry and residual close quotes on the five published venues."""
import argparse
import json
from pathlib import Path
import runpy
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
QUOTES = runpy.run_path(str(RESEARCH / "rangecall-reserve/finite/quote.py"))
F, V3, VENUES, FULL = (QUOTES[k] for k in ("F", "V3", "VENUES", "FULL"))
read = QUOTES["STUDY"]["read"]
encode = QUOTES["calldata"]


def capture(url, day, mark, orders, addresses, *, sell_weth=False):
    pin = {"blockHash": mark["hash"], "requireCanonical": True}
    requests = {}

    def add(label, method, params):
        requests[label] = {"jsonrpc": "2.0", "id": len(requests) + 1, "method": method, "params": params}

    def call(label, target, sig, *args):
        add(label, "eth_call", [{"to": target, "data": encode(sig, *args)}, pin])

    add("chain", "eth_chainId", [])
    add("header", "eth_getBlockByNumber", [hex(mark["block"]), False])
    call("slot", F.STATE, "getSlot0(bytes32)", F.HISTORICAL_POOL_ID)
    call("manager", F.QUOTER, "poolManager()")
    call("factory", V3["QUOTER"], "factory()")
    for tier in V3["TIERS"]:
        call(f"pool-{tier}", V3["FACTORY"], "getPool(address,address,uint24)", F.USDC, F.WETH, tier)
    key = F.key(10, F.demo.ZERO)
    assert F.pool_id(key) == F.HISTORICAL_POOL_ID
    token_in, token_out = (F.WETH, F.USDC) if sell_weth else (F.USDC, F.WETH)
    direction = "false" if sell_weth else "true"
    for label, method, amount in orders:
        call(f"{label}:v4-500", F.QUOTER, f"{method}(({F.demo.KEY},bool,uint128,bytes))",
             f"({key},{direction},{amount},0x)")
        for tier in V3["TIERS"]:
            call(f"{label}:v3-{tier}", V3["QUOTER"], f"{method}((address,address,uint256,uint24,uint160))",
                 f"({token_in},{token_out},{amount},{tier},0)")

    answers = []
    calls = list(requests.values())
    for pos in range(0, len(calls), 3):
        query = Request(url, data=json.dumps(calls[pos:pos + 3]).encode(),
                        headers={"Content-Type": "application/json"})
        for retry in range(5):
            try:
                with urlopen(query, timeout=45) as response:
                    answers.extend(json.load(response))
                break
            except HTTPError as exc:
                if exc.code != 429 or retry == 4:
                    raise
                delay = exc.headers.get("Retry-After")
                time.sleep(float(delay) if delay and delay.isdigit() else 2 ** (retry + 1))
        time.sleep(0.35)
    raw = {answer["id"]: answer for answer in answers}
    assert len(answers) == len(raw) == len(requests)
    data = {key: raw[req["id"]] for key, req in requests.items()}

    def result(name):
        return data[name]["result"]

    header = result("header")
    assert result("chain") == "0x1" and (header["hash"], int(header["number"], 16), int(header["timestamp"], 16)) == (
        mark["hash"], mark["block"], mark["timestamp"])
    assert F.demo.words(result("slot"))[0] == int(mark["sqrt"])
    assert F.demo.words(result("manager")) == [int(F.MANAGER, 16)]
    assert F.demo.words(result("factory")) == [int(V3["FACTORY"], 16)]
    for tier in V3["TIERS"]:
        assert F.demo.words(result(f"pool-{tier}")) == [int(addresses[str(tier)], 16)]
    recorded = {}
    for label, method, amount in orders:
        outputs = {}
        for venue in VENUES:
            record = data[f"{label}:{venue}"]
            if "error" in record:
                error = record["error"]
                if "revert" not in error["message"].lower():
                    raise RuntimeError(error)
                outputs[venue] = {"revert": error}
            else:
                values = F.demo.words(record["result"])
                assert len(values) == (2 if venue.startswith("v4") else 4) and values[0] > 0
                outputs[venue] = values[0]
        recorded[label] = {"method": method, "amount": amount, "venues": outputs}
    return {"date": day, "block": mark["block"], "hash": mark["hash"], "timestamp": mark["timestamp"],
            "orders": recorded}


def best(order):
    venues = order["venues"]
    assert set(venues) == set(VENUES)
    values = [(venues[name], name) for name in VENUES if isinstance(venues[name], int) and venues[name] > 0]
    if not values:
        raise ValueError("All five historical quotes reverted")
    pick = max if order["method"] == "quoteExactInputSingle" else min
    return pick(values, key=lambda entry: entry[0])


def refresh(url):
    policies = {mark[0]: group[0] for mark, group in QUOTES["terms"]()}
    days = read(RESEARCH / "rangecall-distance/market.json")["days"]
    tiers = read(RESEARCH / "rangecall-fork/v3/quotes.json")["tiers"]
    addresses = {tier: details["address"] for tier, details in tiers.items()}
    results = []
    for day in days:
        date = day["date"]
        if date not in policies:
            continue
        policy = policies[date]
        assert policy["reserveBps"] == 20 and policy["bidBlock"] == day["bid"]["block"]
        bid = capture(url, date, day["bid"], [
            ("full", "quoteExactOutputSingle", FULL),
            ("capped", "quoteExactInputSingle", policy["premiumUSDC6"]),
        ], addresses)
        early_weth, _ = best(bid["orders"]["capped"])
        assert 0 < early_weth < FULL
        late = capture(url, date, day["late"], [("residual", "quoteExactOutputSingle", FULL-early_weth)], addresses)
        results.append({"bid": bid, "late": late})
        print(f"Captured {date} bid and closing quotes", file=sys.stderr, flush=True)
    assert len(results) == 27
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rpc", default=QUOTES["URL"])
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new path for the capture")
    rows = refresh(args.rpc)
    with args.output.open("x") as out:
        out.write("[\n" + ",\n".join("  " + json.dumps(row, separators=(",", ":")) for row in rows) + "\n]\n")
