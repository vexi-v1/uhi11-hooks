#!/usr/bin/env python3
"""Re-derive premium, holder net, writer vs plain LP and token conservation from the raw local chain of each re-run.

Input: out/rerun/raw/<TOKEN>/<day>.json.gz (every block, transaction, receipt and ERC20 balance of the final local
chain, captured by rerun.py before Anvil stopped), out/rerun/evidence (only for addresses: hooks, Safe, writers,
plain LP), and the 4663 archive for the real slot0 at the opening and 23:59 blocks (CHAINSTACK_RPC_4663, never
printed). Compares with this folder's evidence/run1 summaryRow. Writes out/derive.json.
"""
import gzip
import json
import os
import urllib.request
from decimal import Decimal, getcontext
from pathlib import Path

getcontext().prec = 80
HERE = Path(__file__).resolve().parent
D = HERE.parent
RAWD = HERE / "out/rerun/raw"
REV = HERE / "out/rerun/evidence"
RUN1 = D / "evidence/run1"
PRE = json.loads((D / "PREREG.json").read_text())
URL = os.environ["CHAINSTACK_RPC_4663"].strip().strip('"').strip("'")
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SOLD = "0x2938a0a3a4a7c19c3a1fe6ef25340b7acd26dfac11de87836084d42fccc18656"
EXERCISED = "0xc603b0c02638e2a42c87318c53b18aec328aa5a527dd36dc5b55d3f5c650a64e"
CLAIM_PAID = "0xaf3c8fdd75d667f71d36d7840b8ef9086c516c9b047ad6a83a5a66151342123a"
KNOCKED = "0xcc871e0c45a61a8daadb525c8f2b6b779c1a65cdda954770370386f353bcc04d"
SWAP4 = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
ZERO = "0x" + "0" * 40


def rpc(method, *params):
    body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)["result"]


def slot0(pool, b):
    r = rpc("eth_call", dict(to=pool, data="0x3850c7bd"), hex(b))[2:]
    return int(r[0:64], 16)


def words(data):
    h = data[2:]
    return [int(h[i:i + 64], 16) for i in range(0, len(h), 64)]


def addr(topic):
    return "0x" + topic[-40:]


def price(sq, b0):
    p = (Decimal(sq) / Decimal(2**96)) ** 2
    return p * 10**12 if b0 else Decimal(10**12) / p


def r6(x):
    return f"{x:.6f}"


def derive(tok, day):
    raw = json.load(gzip.open(RAWD / tok / f"{day}.json.gz", "rt"))
    rev = json.loads((REV / tok / f"{day}.json").read_text())
    run1 = json.loads((RUN1 / tok / f"{day}.json").read_text())
    b0 = PRE["pools"][tok]["stockIsCurrency0"]
    stock, usdg = raw["stock"], raw["usdg"]
    hA, hB = rev["contracts"]["hookA"]["address"].lower(), rev["contracts"]["hookB"]["address"].lower()
    act = {k: v.lower() for k, v in rev["fork"]["actors"].items()}
    safe = rev["auction"]["transaction"]["to"].lower() if rev["auction"].get("sold") else None
    plain_id = rev["contracts"]["poolIds"]["plain"].lower()
    pm = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
    rcs = [raw["receipts"][tx["hash"]] for blk in raw["blocks"] for tx in blk["transactions"]]
    res = dict(token=tok, day=day, transactions=len(rcs), blocks=len(raw["blocks"]))

    # transfer moves per tx
    def moves(rc):
        return [(lg["address"].lower(), addr(lg["topics"][1]), addr(lg["topics"][2]), int(lg["data"], 16))
                for lg in rc["logs"] if lg["topics"] and lg["topics"][0] == TRANSFER and len(lg["topics"]) == 3
                and lg["address"].lower() in (stock, usdg)]

    def flows(who, rc_list):
        net = [0, 0]
        for rc in rc_list:
            for t, f, to, v in moves(rc):
                k = 0 if t == stock else 1
                if to == who:
                    net[k] += v
                if f == who:
                    net[k] -= v
        return net

    # ---- conservation: each block's balance change equals its Transfer logs, for every tracked address -----------
    bal = raw["balances"]
    bad_blocks, sum_nonzero = [], []
    for blk in raw["blocks"]:
        b = int(blk["number"], 16)
        brcs = [raw["receipts"][tx["hash"]] for tx in blk["transactions"]]
        mv = [m for rc in brcs for m in moves(rc)]
        for a in bal:
            for k, t in enumerate((stock, usdg)):
                d = bal[a][str(b)][k] - bal[a][str(b - 1)][k]
                n = sum(v for tt, f, to, v in mv if tt == t and to == a) - sum(v for tt, f, to, v in mv if tt == t and f == a)
                if d != n:
                    bad_blocks.append(dict(block=b, address=a, token=k, delta=d, logs=n,
                                           txs=[tx["hash"] for tx in blk["transactions"]]))
        for k, t in enumerate((stock, usdg)):
            mint_burn = sum(v for tt, f, to, v in mv if tt == t and f == ZERO) - sum(v for tt, f, to, v in mv if tt == t and to == ZERO)
            s = sum(bal[a][str(b)][k] - bal[a][str(b - 1)][k] for a in bal)
            if s != mint_burn and brcs:
                sum_nonzero.append(dict(block=b, token=k, sumOfDeltas=s))
    res["conservation"] = dict(blocksChecked=len(raw["blocks"]), addressesTracked=len(bal),
                               blocksWhereBalanceChangeDiffersFromLogs=bad_blocks[:20], count=len(bad_blocks),
                               blocksWhereTrackedSumIsNotZero=sum_nonzero[:20])
    # lifecycle (from the first block after the last balance change without a log, i.e. after funding)
    last_unlogged = max([x["block"] for x in bad_blocks], default=raw["forkBlock"])
    start, end = last_unlogged, raw["head"]
    life_rcs = [raw["receipts"][tx["hash"]] for blk in raw["blocks"] if int(blk["number"], 16) > start for tx in blk["transactions"]]
    life_bad = []
    for a in bal:
        for k in (0, 1):
            d = bal[a][str(end)][k] - bal[a][str(start)][k]
            f = flows(a, life_rcs)[k]
            if d != f:
                life_bad.append(a)
    res["lifecycle"] = dict(fromBlock=start + 1, toBlock=end, holds=not life_bad, failing=life_bad,
                            sumOfDeltas=[sum(bal[a][str(end)][k] - bal[a][str(start)][k] for a in bal) for k in (0, 1)])

    # ---- premium -----------------------------------------------------------------------------------------------
    sold = {lg["address"].lower(): words(lg["data"]) for rc in rcs for lg in rc["logs"] if lg["topics"][0] == SOLD}
    prem = {h: (sold[h][0] if h in sold else 0) for h in (hA, hB)}
    res["premium"] = dict(A=prem[hA], B=prem[hB], run1A=run1["summaryRow"]["premiumA"], run1B=run1["summaryRow"]["premiumB"])
    if sold:
        (bid_rc,) = [rc for rc in rcs if any(lg["topics"][0] == SOLD for lg in rc["logs"])]
        res["premium"]["safeUsdgOutflowInBidTx"] = -flows(safe, [bid_rc])[1]
        res["premium"]["outflowEqualsSum"] = res["premium"]["safeUsdgOutflowInBidTx"] == prem[hA] + prem[hB]
        res["premium"]["bpOfNotional"] = [r6(Decimal(sold[h][0]) * 10000 / sold[h][2]) for h in (hA, hB)]
    # ---- mark: last v4 Swap on the plain pool; archive slot0 at the 23:59 block ----------------------------------
    plain_swaps = [lg for rc in rcs for lg in rc["logs"] if lg["topics"][0] == SWAP4 and lg["topics"][1].lower() == plain_id]
    local_mark = words(plain_swaps[-1]["data"])[2]
    bd = run1["pricePath"]["boundaries"]
    pool = PRE["pools"][tok]["pool"]
    arch_mark, arch_open = slot0(pool, bd["decision"]), slot0(pool, bd["opening"])
    mark = price(arch_mark, b0)
    res["mark"] = dict(localEqualsArchive=local_mark == arch_mark, usdg=r6(mark))
    # ---- lot value at open: writer B's stock deposit (the range base) times the archive opening price -------------
    wb = act["writerB"]
    dep = [v for rc in rcs for t, f, to, v in moves(rc) if t == stock and f == wb and to == pm]
    range_base = dep[0]
    lot_value = Decimal(range_base) / 10**18 * price(arch_open, b0)
    res["lotValueAtOpen"] = dict(rangeBase=range_base, usdg=r6(lot_value), run1=run1["summaryRow"]["lotValueAtOpenUSDG"])

    # ---- holder (the Safe), per hook, after the bid ------------------------------------------------------------
    def val(v):
        return Decimal(v[0]) / 10**18 * mark + Decimal(v[1]) / 10**6

    hold = {}
    for h, nm in ((hA, "A"), (hB, "B")):
        txs = [rc for rc in rcs if safe and rc["to"] and rc["to"].lower() == safe
               and any(lg["address"].lower() == h and lg["topics"][0] in (EXERCISED, CLAIM_PAID) for lg in rc["logs"])]
        f = flows(safe, txs) if safe else [0, 0]
        net = val(f) - Decimal(prem[h]) / 10**6
        hold[nm] = dict(transactions=[rc["transactionHash"] for rc in txs], stock=f[0], usdg=f[1], netUSDG=r6(net),
                        netBp=r6(net * 10000 / lot_value),
                        exercised=[words(lg["data"]) for rc in txs for lg in rc["logs"] if lg["address"].lower() == h and lg["topics"][0] == EXERCISED],
                        claimPaid=[words(lg["data"]) for rc in txs for lg in rc["logs"] if lg["address"].lower() == h and lg["topics"][0] == CLAIM_PAID])
    res["holder"] = hold
    # ---- writers and plain LP over the whole chain ---------------------------------------------------------------
    nets = {k: flows(act[k], rcs) for k in ("writerA", "writerB", "plainLP")}
    res["writers"] = dict(nets=nets, writerA_vsPlain=r6(val(nets["writerA"]) - val(nets["plainLP"])),
                          writerB_vsPlain=r6(val(nets["writerB"]) - val(nets["plainLP"])),
                          writerAminusB=r6(val(nets["writerA"]) - val(nets["writerB"])),
                          holderAminusB=r6(Decimal(hold["A"]["netUSDG"]) - Decimal(hold["B"]["netUSDG"])))
    # ---- compare with run1 -----------------------------------------------------------------------------------
    s = run1["summaryRow"]
    cmp = dict(premiumA=prem[hA] == s["premiumA"], premiumB=prem[hB] == s["premiumB"],
               holderA=hold["A"]["netUSDG"] == s["holderA_USDG"], holderB=hold["B"]["netUSDG"] == s["holderB_USDG"],
               holderA_bp=hold["A"]["netBp"] == s["holderA_bp"], holderB_bp=hold["B"]["netBp"] == s["holderB_bp"],
               writerA=res["writers"]["writerA_vsPlain"] == s["writerA_vsPlain_USDG"],
               writerB=res["writers"]["writerB_vsPlain"] == s["writerB_vsPlain_USDG"],
               markUSDG=r6(mark) == s["markUSDG"], lotValue=r6(lot_value) == s["lotValueAtOpenUSDG"],
               outcome=rev["outcome"] == run1["outcome"])
    res["equalsRun1"] = cmp
    res["run1"] = {k: s[k] for k in ("holderA_USDG", "holderB_USDG", "writerA_vsPlain_USDG", "writerB_vsPlain_USDG", "markUSDG")}
    # lens = execution on this chain: Exercised log values against the run1 lens quote
    if run1["outcome"] in ("liveExercise", "knockOut"):
        rat = run1["rational"]
        quotes = [rat["exerciseHookA"]["lensQuote"], rat["exerciseTwinB"]["lensQuote"]] if run1["outcome"] == "liveExercise" \
            else [run1["knockOutProof"]["focal"]["lensQuote"]]
        exs = hold["A"]["exercised"] + (hold["B"]["exercised"] if run1["outcome"] == "liveExercise" else [])
        res["lens"] = [dict(quote=[q["baseBought"], q["strikePaid"], q["claimAmount"]], executed=e[:3],
                            equal=[q["baseBought"], q["strikePaid"], q["claimAmount"]] == e[:3]) for q, e in zip(quotes, exs)]
    # tx hashes: every final-chain transaction of the re-run appears in run1's receipts
    run1_hashes = {v["hash"] for v in run1["receipts"].values() if isinstance(v, dict) and "hash" in v}
    res["finalChainTxHashesInRun1"] = dict(total=len(rcs), found=sum(1 for rc in rcs if rc["transactionHash"] in run1_hashes))
    return res


def diff(a, b, path, out):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) | set(b):
            if k in ("blockHash", "parentBlockHash", "runSeconds"):
                continue
            diff(a.get(k), b.get(k), f"{path}.{k}", out)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{path}[{i}]", out)
    elif a != b:
        out.append(path)


def main():
    rows = []
    for tok_dir in sorted(RAWD.iterdir()):
        for f in sorted(tok_dir.glob("*.json.gz")):
            day = f.name[:10]
            r = derive(tok_dir.name, day)
            d = []
            diff(json.loads((RUN1 / tok_dir.name / f"{day}.json").read_text()),
                 json.loads((REV / tok_dir.name / f"{day}.json").read_text()), "", d)
            r["rerunRecordVsRun1"] = dict(fieldsDifferingOtherThanLocalBlockHashes=d)
            rows.append(r)
            print(tok_dir.name, day, all(r["equalsRun1"].values()), r["premium"].get("outflowEqualsSum"),
                  r["mark"]["localEqualsArchive"], r["conservation"]["count"], r["lifecycle"]["holds"],
                  r.get("lens") and all(x["equal"] for x in r["lens"]), r["finalChainTxHashesInRun1"], len(d))
    out = dict(days=rows, allEqualRun1=all(all(r["equalsRun1"].values()) for r in rows),
               allLifecycleHold=all(r["lifecycle"]["holds"] for r in rows),
               allRecordsEqualRun1=all(not r["rerunRecordVsRun1"]["fieldsDifferingOtherThanLocalBlockHashes"] for r in rows))
    (HERE / "out/derive.json").write_text(json.dumps(out, indent=1) + "\n")
    print({k: v for k, v in out.items() if k != "days"})


if __name__ == "__main__":
    main()
