#!/usr/bin/env python3
"""V3: my own QuoterV2 eth_calls at the term blocks, for every eligible term x size (from my v2 terms).
Exact output of stock (USDG in, fee 500) at the exercise block E: Q(A), Q(A-ue), Q(short); exact input of the premium
at the bid block B (ue). Cache: cache/quotes.json (data -> result). Output: results/v3-quotes.json"""
import json
from pathlib import Path

from vd_rpc import Rpc

HERE = Path(__file__).resolve().parent
V1 = json.loads((HERE / "results/v1-chain.json").read_text())
TERMS = json.loads((HERE / "results/v2-terms.json").read_text())["terms"]
QUOTER = "0x33e885ed0ec9bf04ecfb19341582aadcb4c8a9e7"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
SIZES = [10000, 50000, 100000, 250000]
CF = HERE / "cache/quotes.json"


def w(x):
    return hex(int(x))[2:].rjust(64, "0")


def qdata(sel, stock, amt):
    return "0x" + sel + USDG[2:].rjust(64, "0") + stock[2:].rjust(64, "0") + w(amt) + w(500) + w(0)


def main():
    r = Rpc()
    cache = json.loads(CF.read_text()) if CF.exists() else {}

    def fetch(items):
        need = [it for it in dict.fromkeys(items) if f"{it[1]}@{it[0]}" not in cache]
        print("fetch", len(need), flush=True)
        for i in range(0, len(need), 400):
            chunk = need[i:i + 400]
            res = r.many([r.eth_call(QUOTER, d, b) for b, d in chunk], threads=10)
            for (b, d), v in zip(chunk, res):
                cache[f"{d}@{b}"] = v if isinstance(v, str) else "ERR:" + str(v.get("__error__"))[:120]
            CF.write_text(json.dumps(cache))

    def get(b, d):
        v = cache[f"{d}@{b}"]
        return None if v.startswith("ERR") else int(v[2:66], 16)

    plan = []
    for sym, terms in TERMS.items():
        stock = V1["pools"][sym]["stock"]
        for x in terms:
            if not x.get("eligible"):
                continue
            for S in SIZES:
                Dr = int(S / x["P0"] * 10 ** 18)
                A = Dr * 3 // 4
                dlv = x["outcome"] == "exercise" and x["phys"] > 0
                short = (A - int(x["phys"] * Dr)) if dlv and x["phys"] < 0.75 else 0
                plan.append(dict(sym=sym, stock=stock, x=x, S=S, Dr=Dr, A=A, short=short, dlv=dlv,
                                 prem=round(x["prem"] * S * 1e6)))
    fetch([(p["x"]["B"], qdata("c6a5026a", p["stock"], p["prem"])) for p in plan])
    items = []
    for p in plan:
        p["ue"] = get(p["x"]["B"], qdata("c6a5026a", p["stock"], p["prem"])) or 0
        E = p["x"]["E"]
        items += [(E, qdata("bd21704a", p["stock"], p["A"])), (E, qdata("bd21704a", p["stock"], p["A"] - p["ue"]))]
        if p["short"] > 0:
            items.append((E, qdata("bd21704a", p["stock"], p["short"])))
    fetch(items)
    out = []
    for p in plan:
        E = p["x"]["E"]
        qa = get(E, qdata("bd21704a", p["stock"], p["A"]))
        qau = get(E, qdata("bd21704a", p["stock"], p["A"] - p["ue"]))
        qs = get(E, qdata("bd21704a", p["stock"], p["short"])) if p["short"] > 0 else 0
        out.append({"sym": p["sym"], "date": p["x"]["date"], "S": p["S"], "Dr": p["Dr"], "A": p["A"], "short": p["short"],
                    "ue": p["ue"], "premRaw": p["prem"], "QA": qa, "QAue": qau, "Qshort": qs})
    (HERE / "results/v3-quotes.json").write_text(json.dumps(out))
    print("done rows", len(out), "rpc", r.n)


if __name__ == "__main__":
    main()
