"""Patch the scratch copies of run_stock.py / run_eth.py: add verifier dumps only (no change to what the driver does).

1. After the background + series block is mined (before the lot deposit): local tick map of each pool read from the
   PoolManager storage (bitmap words over the span, TickInfo of every initialized tick) -> rec["verifierLocalMap"].
2. Before Anvil stops: every ERC20 Transfer log of the two tokens in all local blocks -> rec["verifierTransfers"],
   plus the raw holder exercise receipts' logs -> rec["verifierHolderReceipts"].
"""
import sys

DUMP = r'''
        # ---- verifier dump: local tick map after background seeding (before the lot) ----
        def _vf_pid(key):
            return keccak("0x" + enc(key))
        def _vf_slot(hexkey_words):
            return keccak("0x" + hexkey_words)
        def _vf_sload(slot_int):
            return int(ch.rpc("eth_getStorageAt", [PM, "0x" + format(slot_int, "064x"), "latest"]), 16)
        _vf = {}
        _vf_lo = min(ticks + [lo, hi]) - 4100
        _vf_hi = max(ticks + [lo, hi]) + 4100
        for _n, _k in (("A", keyA), ("B", keyB), ("plain", keyP)):
            _pid = _vf_pid(_k)
            _st = int(_vf_slot(_pid[2:] + format(6, "064x")), 16)
            _ticks_slot = _st + 4
            _bm_slot = _st + 5
            _sp = _k[3]
            _inited = []
            _w0 = (_vf_lo // _sp) >> 8
            _w1 = (_vf_hi // _sp) >> 8
            for _wd in range(_w0, _w1 + 1):
                _v = _vf_sload(int(_vf_slot(format(_wd & MAXU, "064x") + format(_bm_slot, "064x")), 16))
                while _v:
                    _b = (_v & -_v).bit_length() - 1
                    _inited.append((_wd * 256 + _b) * _sp)
                    _v &= _v - 1
            _nets = {}
            for _t in sorted(_inited):
                _x = _vf_sload(int(_vf_slot(format(_t & MAXU, "064x") + format(_ticks_slot, "064x")), 16))
                _net = _x >> 128
                if _net >> 127:
                    _net -= 1 << 128
                _nets[str(_t)] = str(_net)
            _liq = _vf_sload(_st + 3) & ((1 << 128) - 1)
            _s0 = _vf_sload(_st)
            _tk = (_s0 >> 160) & 0xFFFFFF
            if _tk >> 23:
                _tk -= 1 << 24
            _vf[_n] = {"poolId": _pid, "liquidity": str(_liq), "tick": _tk, "scanLo": _vf_lo, "scanHi": _vf_hi, "liquidityNet": _nets}
        rec["verifierLocalMap"] = _vf
'''

RAW = r'''
        # ---- verifier dump: raw Transfer logs of the two tokens over every local block ----
        _TR = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
        _latest = int(ch.rpc("eth_blockNumber", []), 16)
        _logs = ch.rpc("eth_getLogs", [{"fromBlock": hex(b["opening"] + 1), "toBlock": hex(_latest), "address": [stock, USDG], "topics": [_TR]}])
        rec["verifierTransfers"] = [{"block": int(x["blockNumber"], 16), "tx": x["transactionHash"], "token": x["address"],
                                     "from": "0x" + x["topics"][1][-40:], "to": "0x" + x["topics"][2][-40:], "value": str(int(x["data"], 16))} for x in _logs]
        rec["verifierHolderReceipts"] = {n: ch.receipt(v["tx"]) for n, v in rec.get("holderTx", {}).items()}
        rec["verifierTracked"] = tracked
        rec["verifierTokens"] = {"stock": stock, "quote": USDG}
'''

for fn, quote_var in (("run_stock.py", "USDG"), ("run_eth.py", None)):
    p = sys.argv[1] + "/" + fn
    s = open(p).read()
    anchor = "        mine_all(hs, t_setup + 3)\n"
    assert s.count(anchor) == 1, fn
    s = s.replace(anchor, anchor + DUMP)
    anchor2 = "        end = snap()\n"
    assert s.count(anchor2) == 1, fn
    raw = RAW if quote_var else RAW.replace("[stock, USDG]", "[stock, USDC]").replace('"quote": USDG', '"quote": USDC')
    s = s.replace(anchor2, anchor2 + raw)
    open(p, "w").write(s)
print("patched")
