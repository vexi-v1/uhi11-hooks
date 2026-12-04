#!/usr/bin/env python3
"""Re-check a RangeCall live run from the chain.

Reads an evidence file written by run.py, then asks the chain for every transaction in it and derives the
result again from the receipts and from contract state. Nothing is taken on the evidence file's word except
which transaction hashes and addresses to look at.

  python3 tools/rangecall-live/verify.py --evidence <file.json> --build <forge out> [--out <file.json>]

The RPC URL is read from the environment variable named by RL_RPC_VAR (default CHAINSTACK_RPC_4663); any
endpoint for chain 4663 that serves receipts works. It is never printed or written. This script sends nothing.
"""
import argparse, importlib.util, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("rangecall_live_run", os.path.join(HERE, "run.py"))
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

TRANSFER = R.keccak("Transfer(address,address,uint256)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--build", required=True, help="forge output directory holding the hook artifact")
    ap.add_argument("--out", help="where to write the verification (JSON)")
    a = ap.parse_args()
    url = os.environ.get(R.URL_VAR)
    if not url:
        raise SystemExit(f"set {R.URL_VAR} to a chain {R.CHAIN_ID} endpoint")
    ev = json.load(open(a.evidence))
    net = R.Net(url, True, {}, {})
    art = json.load(open(os.path.join(a.build, "RangeCallHook.sol", "RangeCallHook.json")))
    table = R.event_table(art["abi"])
    A, M = ev["addresses"], ev["market"]
    hook, stock, usdg, W, B = A["hook"], A["stock"], A["usdg"], A["writer"], A["buyer"]
    sid = int(ev["series"]["id"])
    txs = {t["label"]: t for t in ev["transactions"]}
    low = lambda x: (x or "").lower()

    client = net.rpc("web3_clientVersion", [])
    out = {"tool": "tools/rangecall-live/verify.py", "evidence": os.path.basename(a.evidence),
           "chainId": int(net.rpc("eth_chainId", []), 16), "localAnvilFork": client.lower().startswith("anvil"),
           "headBlock": int(net.rpc("eth_blockNumber", []), 16), "hook": hook, "seriesId": sid}
    C = {}
    C["chainIs4663"] = out["chainId"] == R.CHAIN_ID

    # every transaction of the run is mined, succeeded and was sent by the stated account
    rc, bad = {}, []
    for t in ev["transactions"]:
        r = net.rpc("eth_getTransactionReceipt", [t["tx"]])
        if not r or int(r["status"], 16) != 1 or low(r["from"]) != low(t["from"]) or int(r["blockNumber"], 16) != t["block"]:
            bad.append(t["label"])
        rc[t["tx"]] = r
    C["everyTransactionMinedAndSucceeded"] = not bad and len(ev["transactions"]) > 0
    out["transactions"] = len(ev["transactions"])
    out["failedOrMissing"] = bad
    receipt = lambda label: rc.get(txs[label]["tx"]) if label in txs else None
    logs = lambda label: R.decode_logs(receipt(label), hook, table) if receipt(label) else []
    one = lambda evs, name: next((e for e in evs if e["event"] == name), None)

    # the hook on chain is this repository's build with the recorded constructor arguments
    c0, c1 = (stock, usdg) if M["stockIsCurrency0"] else (usdg, stock)
    init = art["bytecode"]["object"] + R.enc(R.PM, c0, c1, R.FEE, R.SPACING, int(M["sqrtPriceX96"]), M["stockIsCurrency0"], W,
                                             R.MIN_LOT_QUOTE, R.FLOOR_BPS)
    salt = ev["hook"]["salt"]
    derived = "0x" + R.keccak("0xff" + R.CREATE2[2:] + salt[2:] + R.keccak(init)[2:])[-40:]
    dep = net.rpc("eth_getTransactionByHash", [txs["deploy hook (CREATE2)"]["tx"]]) if "deploy hook (CREATE2)" in txs else None
    code = net.rpc("eth_getCode", [hook, "latest"])
    out["hookRuntimeBytes"] = len(code) // 2 - 1
    C["hookAddressIsCreate2OfThisBuild"] = low(derived) == low(hook)
    C["hookDeployedByThatTransaction"] = bool(dep) and low(dep["to"]) == low(R.CREATE2) and low(dep["input"]) == low(salt + init[2:])
    C["hookFlags0x2040"] = int(hook, 16) & 0x3FFF == 0x2040
    C["hookFitsEip170"] = 0 < out["hookRuntimeBytes"] <= 24576

    # the lifecycle, read from the hook's own events in each receipt
    sold = one(logs("bid"), "Sold")
    ko = one(logs("swap through the range"), "KnockedOut")
    ex = one(logs("exercise the floor"), "Exercised")
    rd = one(logs("redeem"), "Redeemed")
    out["events"] = {"Sold": sold, "KnockedOut": ko, "Exercised": ex, "Redeemed": rd}
    C["soldInAuctionToTheBuyer"] = bool(sold) and int(sold["id"]) == sid and low(sold["bidder"]) == low(B) and int(sold["premium"]) > 0
    swap_tx = receipt("swap through the range")
    C["knockedOutInsideASwapSentToTheSwapper"] = (bool(ko) and int(ko["id"]) == sid and int(ko["claimFunded"]) > 0
                                                  and bool(swap_tx) and low(swap_tx["to"]) == low(A["swapper"]))
    moved = 0
    if receipt("exercise the floor"):
        for lg in receipt("exercise the floor")["logs"]:
            if low(lg["address"]) == low(stock) and lg["topics"][0] == TRANSFER and int(lg["topics"][2], 16) == int(B, 16):
                moved += int(lg["data"], 16)
    out["stockTransferredToBuyerInExerciseWei"] = str(moved)
    C["floorDeliveredToTheBuyerAfterTheKnockOut"] = (bool(ex) and bool(ko) and int(ex["baseBought"]) > 0 and moved == int(ex["baseBought"])
                                                     and txs["exercise the floor"]["block"] > txs["swap through the range"]["block"])
    C["claimPaidEqualsClaimFunded"] = bool(ex) and bool(ko) and int(ex["claimAmount"]) == int(ko["claimFunded"])
    C["writerRedeemed"] = bool(rd) and low(rd["lp"]) == low(W)
    if ko and ex:
        t = {k: int(net.rpc("eth_getBlockByNumber", [hex(txs[k]["block"]), False])["timestamp"], 16)
             for k in ("swap through the range", "exercise the floor")}
        out["secondsFromKnockOutToExercise"] = t["exercise the floor"] - t["swap through the range"]

    if "buyStock" in ev:
        got = 0
        r = receipt("buy stock from the real pool")
        for lg in (r["logs"] if r else []):
            if (low(lg["address"]) == low(stock) and lg["topics"][0] == TRANSFER
                    and int(lg["topics"][1], 16) == int(ev["buyStock"]["pool"], 16) and int(lg["topics"][2], 16) == int(W, 16)):
                got += int(lg["data"], 16)
        out["stockBoughtFromTheRealPoolWei"] = str(got)
        C["stockBoughtFromTheRealPool"] = got > 0 and got == int(ev["buyStock"]["stockBoughtWei"])

    # state now
    out["phaseNow"] = R.PHASES[int(net.call(hook, R.cd("phase(uint256)", sid)), 16)] if len(code) > 2 else "no contract at the hook address"
    held = {n: R.bal(net, tok, x) for n, tok, x in (("hookStock", stock, hook), ("hookUsdg", usdg, hook),
                                                     ("swapperStock", stock, A["swapper"]), ("swapperUsdg", usdg, A["swapper"]))}
    out["tokensLeftInOurContracts"] = {k: str(v) for k, v in held.items()}
    C["seriesIsKnockedOutAndSettled"] = out["phaseNow"] == "KnockedOut"
    C["ourContractsHoldNoTokens"] = all(v == 0 for v in held.values())

    out["checks"] = C
    out["verdict"] = "PASS" if all(C.values()) else "FAIL"
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        json.dump(out, open(a.out, "w"), indent=1)
    print(json.dumps(C, indent=1))
    if out["localAnvilFork"]:
        print("NOTE: this endpoint is a local Anvil fork, not the real network.")
    print(f"{out['verdict']}: {sum(C.values())} of {len(C)} checks, chain {out['chainId']}, hook {hook}")
    sys.exit(0 if out["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
