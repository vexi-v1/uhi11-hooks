import json, urllib.request, urllib.error, concurrent.futures, subprocess, pathlib, os
from time import sleep

P = pathlib.Path(__file__).parent
DEFAULT = "https://arbitrum.gateway.tenderly.co"
URL = os.getenv("UHI_ARBITRUM_RPC", DEFAULT)
MARKET = "0x501b03bdb431154b8df17bf1c00756e3a8f21744"
EVENT = "LogMintOption(address,uint256,bool,uint256,uint256,uint256)"
DEPLOY = "0x58fd7f75e868f7b277a7c537be8664e304b8dbb24b07f12bd669210c027e3ad9"


def rpc(m, *p):
    for i in range(3):
        try:
            x = json.loads(
                urllib.request.urlopen(
                    urllib.request.Request(
                        URL,
                        data=json.dumps(dict(id=1, jsonrpc="2.0", method=m, params=list(p))).encode(),
                        headers={"Content-Type": "application/json"},
                    ),
                    timeout=20,
                ).read()
            )
            if x.get("error"):
                raise ValueError((m, x["error"]))
            return x["result"]
        except (urllib.error.URLError, TimeoutError):
            if i == 2:
                raise
            sleep(0.5)


def block(n):
    return rpc("eth_getBlockByNumber", hex(n), False)


def boundary(timestamp):
    a, b = 190_000_000, 250_000_000
    assert int(block(a)["timestamp"], 16) < timestamp <= int(block(b)["timestamp"], 16)
    while a + 1 < b:
        mid = (a + b) // 2
        if int(block(mid)["timestamp"], 16) < timestamp:
            a = mid
        else:
            b = mid
    return b


def sig(s):
    return subprocess.check_output(["cast", "keccak", s], text=True).strip()


def collect():
    assert int(rpc("eth_chainId"), 16) == 42161
    deploy = rpc("eth_getTransactionReceipt", DEPLOY)
    assert int(deploy["status"], 16) == 1 and deploy["contractAddress"].lower() == MARKET
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as es:
        start, end = es.map(boundary, [1719792000, 1719878400])
    heads = {
        n: block(v) for n, v in {"before": start - 1, "first": start, "last": end - 1, "after": end}.items()
    }
    print(f"Covered {end - start} blocks from {start} through {end - 1}")
    topic = sig(EVENT)

    def chunk(a):
        return rpc(
            "eth_getLogs",
            {
                "address": MARKET,
                "fromBlock": hex(a),
                "toBlock": hex(min(a + 9999, end - 1)),
                "topics": [topic],
            },
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as es:
        results = list(es.map(chunk, range(start, end, 10000)))
    logs = sorted(
        [l for rows in results for l in rows],
        key=lambda l: (int(l["blockNumber"], 16), int(l["logIndex"], 16)),
    )
    assert len(logs) == len({(l["blockHash"], l["logIndex"]) for l in logs})
    events = []
    for l in logs:
        d = l["data"][2:]
        assert (
            len(d) == 6 * 64
            and l["address"].lower() == MARKET
            and l["topics"] == [topic]
            and not l["removed"]
        )
        w = [int(d[i : i + 64], 16) for i in range(0, len(d), 64)]
        e = dict(
            block=int(l["blockNumber"], 16),
            blockHash=l["blockHash"],
            tx=l["transactionHash"],
            index=int(l["logIndex"], 16),
            buyer="0x" + f"{w[0]:040x}",
            tokenId=w[1],
            call=bool(w[2]),
            premium=str(w[3]),
            withdrawn=str(w[4]),
            protocolFee=str(w[5]),
        )
        events.append(e)
    chosen = next((e for e in events if e["call"] and int(e["premium"]) > 0), None)
    report = {
        "headers": {n: {k: b[k] for k in ("number", "hash", "timestamp")} for n, b in heads.items()},
        "deployment": {
            k: deploy[k] for k in ("blockNumber", "blockHash", "transactionHash", "contractAddress", "status")
        },
        "events": events,
        "chosen": chosen,
    }
    (P / "observations.json").write_text(json.dumps(report, indent=2) + "\n")
    print(len(events), sum(x["call"] for x in events), chosen, flush=True)
    if chosen:
        rec = rpc("eth_getTransactionReceipt", chosen["tx"])
        (P / "receipt.json").write_text(json.dumps(rec, indent=2) + "\n")


if __name__ == "__main__":
    collect()
