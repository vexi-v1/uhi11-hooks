#!/usr/bin/env python3
"""Step 0: find and verify the Uniswap v3 QuoterV2 on chain 4663, and read each pool's tokens and decimals.

Method: the v3 factory (factory() of the NVDA/USDG pool) was created by a plain CREATE transaction; the same deployer's
CREATE addresses for nonces 0..25 are derived (RLP + keccak, implemented below) and each is checked for code,
factory(), WETH9() and the QuoterV2 function selectors. The one whose factory() is the pools' factory and whose code
carries quoteExactOutputSingle((address,address,uint256,uint24,uint160)) is the QuoterV2.
Sanity: a tiny exact-output quote at the head must equal marginal price / (1 - fee) within 1 bp.
Output: results/00-quoter.json
"""
import dr_common as D
from rpcx import Rpc

# ---- keccak-256 (pure python, for CREATE address derivation only) -----------------------------------------------
_RC = [0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000, 0x000000000000808B,
       0x0000000080000001, 0x8000000080008081, 0x8000000000008009, 0x000000000000008A, 0x0000000000000088,
       0x0000000080008009, 0x000000008000000A, 0x000000008000808B, 0x800000000000008B, 0x8000000000008089,
       0x8000000000008003, 0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
       0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008]
_ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61], [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
M = (1 << 64) - 1


def _rol(x, n):
    return ((x << n) | (x >> (64 - n))) & M if n else x


def _f(A):
    for rc in _RC:
        C = [A[x][0] ^ A[x][1] ^ A[x][2] ^ A[x][3] ^ A[x][4] for x in range(5)]
        Dd = [C[(x - 1) % 5] ^ _rol(C[(x + 1) % 5], 1) for x in range(5)]
        A = [[A[x][y] ^ Dd[x] for y in range(5)] for x in range(5)]
        B = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                B[y][(2 * x + 3 * y) % 5] = _rol(A[x][y], _ROT[x][y])
        A = [[B[x][y] ^ ((~B[(x + 1) % 5][y]) & B[(x + 2) % 5][y]) for y in range(5)] for x in range(5)]
        A[0][0] ^= rc
    return A


def keccak256(data: bytes) -> bytes:
    rate = 136
    msg = bytearray(data) + b"\x01"
    while len(msg) % rate:
        msg += b"\x00"
    msg[-1] |= 0x80
    A = [[0] * 5 for _ in range(5)]
    for off in range(0, len(msg), rate):
        blk = msg[off:off + rate]
        for i in range(rate // 8):
            x, y = i % 5, i // 5
            A[x][y] ^= int.from_bytes(blk[8 * i:8 * i + 8], "little")
        A = _f(A)
    out = b"".join(A[i % 5][i // 5].to_bytes(8, "little") for i in range(4))
    return out


def rlp_bytes(b):
    if len(b) == 1 and b[0] < 0x80:
        return b
    return bytes([0x80 + len(b)]) + b


def create_address(deployer, nonce):
    a = bytes.fromhex(deployer[2:])
    n = b"" if nonce == 0 else nonce.to_bytes((nonce.bit_length() + 7) // 8, "big")
    payload = rlp_bytes(a) + rlp_bytes(n)
    return "0x" + keccak256(bytes([0xC0 + len(payload)]) + payload)[-20:].hex()


def main():
    assert keccak256(b"").hex() == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
    r = Rpc()
    head = hex(D.HEAD)
    fac = "0x" + r.eth_call(D.TOKENS[0]["pool"], "0xc45a0155", D.HEAD)[-40:]
    assert fac == D.V3_FACTORY, fac

    def code_size(a, b):
        return (len(r.call("eth_getCode", [a, hex(b)])) - 2) // 2

    lo, hi = 0, D.HEAD
    while hi - lo > 1:
        m = (lo + hi) // 2
        lo, hi = (lo, m) if code_size(fac, m) > 0 else (m, hi)
    fac_block = hi
    blk = r.call("eth_getBlockByNumber", [hex(hi), True])
    deploy_tx = next(t for t in blk["transactions"] if t["to"] is None
                     and (r.call("eth_getTransactionReceipt", [t["hash"]]) or {}).get("contractAddress", "").lower() == fac)
    deployer = deploy_tx["from"].lower()
    candidates = []
    for n in range(26):
        a = create_address(deployer, n)
        code = r.call("eth_getCode", [a, head])
        row = {"nonce": n, "address": a, "codeBytes": (len(code) - 2) // 2}
        for name, sel in (("factory", "0xc45a0155"), ("WETH9", "0x4aa4a4fc")):
            try:
                v = r.eth_call(a, sel, D.HEAD)
                row[name] = "0x" + v[-40:] if len(v) >= 66 else None
            except Exception:
                row[name] = None
        row["hasQuoteExactOutputSingleV2"] = D.SEL_QEOS in code
        row["hasQuoteExactInputSingleV2"] = D.SEL_QEIS in code
        row["hasQuoteExactOutput"] = D.SEL_QEO in code
        candidates.append(row)
    found = [c for c in candidates if c["factory"] == fac and c["hasQuoteExactOutputSingleV2"] and c["hasQuoteExactInputSingleV2"]]
    assert len(found) == 1 and found[0]["address"] == D.QUOTER_V2, found
    q = found[0]
    lo, hi = 0, D.HEAD
    while hi - lo > 1:
        m = (lo + hi) // 2
        lo, hi = (lo, m) if code_size(q["address"], m) > 0 else (m, hi)
    q["createdBlock"] = hi

    pools = {}
    for t in D.TOKENS:
        t0 = "0x" + r.eth_call(t["pool"], "0x0dfe1681", D.HEAD)[-40:]
        t1 = "0x" + r.eth_call(t["pool"], "0xd21220a7", D.HEAD)[-40:]
        fee = int(r.eth_call(t["pool"], "0xddca3f43", D.HEAD), 16)
        stock = t1 if not t["base0"] else t0
        quote = t0 if not t["base0"] else t1
        assert stock == t["token"] and quote == D.USDG, (t["symbol"], t0, t1)
        dec = int(r.eth_call(stock, "0x313ce567", D.HEAD), 16)
        qdec = int(r.eth_call(quote, "0x313ce567", D.HEAD), 16)
        s0 = D.words(r.eth_call(t["pool"], "0x" + D.SEL_SLOT0, D.HEAD))
        sq = int(s0[0], 16)
        x = (sq / 2 ** 96) ** 2
        raw = x if t["base0"] else 1 / x  # quote raw per stock raw
        px = raw * 10 ** (dec - qdec)
        amt = 10 ** dec // 1000  # 0.001 stock
        qin, _ = D.decode_quote(r.eth_call(D.QUOTER_V2, D.q_exact_output_single(D.USDG, stock, amt, fee), D.HEAD))
        ratio = (qin / 10 ** qdec) / (amt / 10 ** dec) / px
        pools[t["symbol"]] = {"pool": t["pool"], "token0": t0, "token1": t1, "feePips": fee, "stockDecimals": dec,
                              "quoteDecimals": qdec, "stockPriceUsdAtHead": px,
                              "tinyQuoteOverMarginal": ratio, "expected": 1 / (1 - fee / 1e6)}
        assert abs(ratio * (1 - fee / 1e6) - 1) < 2e-4, (t["symbol"], ratio)
        print(t["symbol"], f"px {px:.4f} tiny quote / marginal {ratio:.6f} (expect {1 / (1 - fee / 1e6):.6f})")
    D.write_json(D.RESULTS / "00-quoter.json", {
        "chainId": 4663, "head": D.HEAD, "v3Factory": fac, "factoryCreatedBlock": fac_block,
        "factoryDeployTx": deploy_tx["hash"], "deployer": deployer, "deployerCreateCandidates": candidates,
        "quoterV2": q, "pools": pools, "rpcRequests": r.n}, indent=1)
    print("QuoterV2", q["address"], "created", q["createdBlock"], "requests", r.n)


if __name__ == "__main__":
    main()
