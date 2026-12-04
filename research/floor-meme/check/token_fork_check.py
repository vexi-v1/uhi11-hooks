#!/usr/bin/env python3
"""Transfer-tax / rebase check of the selected tokens on a private Anvil fork, done differently from the builder:
no anvil_dealERC20; a real holder (the selected pool itself) is impersonated and moves the lot with transfer and
with approve + transferFrom; balances of sender and receiver and totalSupply are compared; then the clock is moved
by one day and a block is mined and balances are read again. Also reads the EIP-1967 implementation slot.

  CHAINSTACK_RPC_4663=... python3 -B research/floor-meme/check/token_fork_check.py <4663|1> --port 18656 --out <json>

The archive URL reaches Anvil only through Foundry's environment interpolation in a temporary foundry.toml.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ck  # noqa: E402

CFG = {4663: dict(env="CHAINSTACK_RPC_4663", block=117797234, token="0x020bfc650a365f8bb26819deaabf3e21291018b4",
                  holder="0xd42a491087a15e5afd51feb3606066cc152d2b09", lot=220_000 * 10**18),
       1: dict(env="CHAINSTACK_RPC_1", block=26445399, token="0x6982508145454ce325ddbe47a25d4ec3d2311933",
               holder="0x11950d141ecb863f01007add7d1a342041227b58", lot=2_600_000_000 * 10**18)}
IMPL = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"


def bal(r, t, a):
    return ck.word(r.call(t, "0x70a08231" + a[2:].rjust(64, "0"), "latest"), 0)


def supply(r, t):
    return ck.word(r.call(t, "0x18160ddd", "latest"), 0)


def send(r, frm, to, data):
    h = r.rpc("eth_sendTransaction", {"from": frm, "to": to, "data": data, "gas": hex(500000)})
    rc = None
    for _ in range(500):
        rc = r.rpc("eth_getTransactionReceipt", h)
        if rc:
            break
        time.sleep(0.05)
    return int(rc["status"], 16), rc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("chain", type=int)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    c = CFG[a.chain]
    with tempfile.TemporaryDirectory(prefix="vmeme-tok-") as wd:
        Path(wd, "foundry.toml").write_text('[rpc_endpoints]\nsrc = "${VMEME_ARCHIVE}"\n')
        env = {**os.environ, "VMEME_ARCHIVE": os.environ[c["env"]]}
        p = subprocess.Popen([shutil.which("anvil"), "--fork-url", "src", "--fork-block-number", str(c["block"]),
                              "--port", str(a.port), "--host", "127.0.0.1", "--quiet", "--chain-id", "31337"],
                             cwd=wd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            r = ck.Rpc(port=a.port)
            for _ in range(300):
                try:
                    r.rpc("eth_chainId")
                    break
                except Exception:
                    time.sleep(0.2)
            assert int(r.rpc("eth_chainId"), 16) == 31337
            t, h, lot = c["token"], c["holder"], c["lot"]
            x, y = "0x" + "11" * 20, "0x" + "22" * 20
            for acct in (h, x):
                r.rpc("anvil_impersonateAccount", acct)
                r.rpc("anvil_setBalance", acct, hex(10**20))
            out = dict(chain=a.chain, forkBlock=c["block"], token=t,
                       codeBytes=len(r.rpc("eth_getCode", t, "latest")) // 2 - 1,
                       eip1967Impl=r.rpc("eth_getStorageAt", t, IMPL, "latest"))
            s0, bh0, bx0 = supply(r, t), bal(r, t, h), bal(r, t, x)
            st, _ = send(r, h, t, "0xa9059cbb" + x[2:].rjust(64, "0") + hex(lot)[2:].rjust(64, "0"))
            s1, bh1, bx1 = supply(r, t), bal(r, t, h), bal(r, t, x)
            out["transfer"] = dict(status=st, senderDebit=bh0 - bh1, receiverCredit=bx1 - bx0, supplyDelta=s1 - s0,
                                   exact=(st == 1 and bh0 - bh1 == lot and bx1 - bx0 == lot and s1 == s0))
            st2, _ = send(r, x, t, "0x095ea7b3" + h[2:].rjust(64, "0") + hex(lot)[2:].rjust(64, "0"))
            by0 = bal(r, t, y)
            st3, _ = send(r, h, t, "0x23b872dd" + x[2:].rjust(64, "0") + y[2:].rjust(64, "0") + hex(lot)[2:].rjust(64, "0"))
            s2, bx2, by1 = supply(r, t), bal(r, t, x), bal(r, t, y)
            out["transferFrom"] = dict(status=[st2, st3], senderDebit=bx1 - bx2, receiverCredit=by1 - by0, supplyDelta=s2 - s1,
                                       exact=(st3 == 1 and bx1 - bx2 == lot and by1 - by0 == lot and s2 == s1))
            r.rpc("evm_increaseTime", 86400)
            r.rpc("evm_mine")
            out["afterOneDay"] = dict(receiver=bal(r, t, y), supply=supply(r, t),
                                      unchanged=(bal(r, t, y) == by1 and supply(r, t) == s2))
        finally:
            p.terminate()
            p.wait(timeout=10)
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
