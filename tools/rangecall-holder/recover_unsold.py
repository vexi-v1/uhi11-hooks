#!/usr/bin/env python3
"""Prepare an unsigned Safe transaction to recover an LP's unsold RangeCall shares."""

import argparse
import json
import os
import re
import sys

from compare import PHASES, ZERO, address, calldata, cast, rpc_transport, words
from run import RECEIPT_WORDS, SERIES_SLOTS, read_receipt, receipt_from_slots
from safe_prepare import HASH_TX, MANAGER, MULTISEND, PROXY_HASH, RUNTIMES, SAFE, multisend, simulate

# Used only inside eth_call to read the receipt immediately after a permissionless close.
MULTICALL = "0xca11bde05977b3631167028862be2a173976ca11"
MULTICALL_HASH = "0xd5c15df687b16f2ff992fc8d767b4216323184a2bbc6ee2f9c398c318e770891"


def payout(receipt, shares, claimed):
    if len(receipt) != RECEIPT_WORDS or receipt[0] != 6 or not 0 < shares <= receipt[5] < 2**128:
        raise ValueError("Invalid closed Unsold receipt or LP share count")
    amount = [receipt[i] * shares // receipt[5] for i in (13, 14)]
    if not claimed:
        amount[1] += receipt[8] * shares // receipt[5]
    return amount


def preview_close(rpc, safe, hook, series, pin, height):
    """Return the receipt after close, from close followed by seriesSlots in one rolled-back call."""
    if cast("keccak", rpc("eth_getCode", MULTICALL, pin)) != MULTICALL_HASH:
        raise ValueError("The supported Multicall3 runtime is unavailable")
    close, slots = calldata("close(uint256)", series), calldata(SERIES_SLOTS, series)
    data = calldata("aggregate((address,bytes)[])", f"[({hook},{close}),({hook},{slots})]")
    answer = words(rpc("eth_call", {"from": safe, "to": MULTICALL, "data": data}, pin))
    # (blockNumber, bytes[]) holding one empty close result and the 14 static raw series slots.
    if len(answer) != 21 or answer[:7] != [height, 64, 2, 64, 96, 0, 448]:
        raise ValueError("The close preview returned an unexpected ABI result")
    # A closed Unsold series bought no base, so the decoder never needs the token order.
    return receipt_from_slots(answer[7:])


def prepare_recovery(rpc, safe, hook, series, block="latest"):
    safe, hook = address(safe), address(hook)
    if not isinstance(series, int) or not 0 < series < 2**256:
        raise ValueError("Enter a positive uint256 series ID")
    if block == "latest":
        head = rpc("eth_getBlockByNumber", "latest", False)
    elif isinstance(block, str) and re.fullmatch(r"0x[0-9a-fA-F]{64}", block):
        head = rpc("eth_getBlockByHash", block, False)
        if head and head["hash"].lower() != block.lower():
            raise ValueError("The RPC returned a different block hash")
    else:
        raise ValueError("Specify latest or a 32-byte canonical block hash")
    if not head:
        raise ValueError("The requested block is unavailable")
    pin = {"blockHash": head["hash"], "requireCanonical": True}
    number = int(head["number"], 16)
    chain_id = int(rpc("eth_chainId"), 16)
    out = dict(
        status="unavailable",
        chainId=chain_id,
        safe=safe,
        hook=hook,
        series=str(series),
        block=dict(hash=head["hash"], number=number, timestamp=int(head["timestamp"], 16)),
        expectedPayout=dict(baseRaw=None, quoteRaw=None, source="unavailable"),
    )

    def read(to, sig, *args):
        return words(rpc("eth_call", {"from": safe, "to": to, "data": calldata(sig, *args)}, pin))

    def uint(to, sig, *args):
        values = read(to, sig, *args)
        if len(values) != 1:
            raise ValueError(f"Malformed result for {sig}")
        return values[0]

    if chain_id not in (1, 31337):
        return dict(out, reason="Requires Ethereum or a chain-31337 Ethereum fork")
    for target, expected in [(safe, PROXY_HASH)] + [(t, RUNTIMES[t]) for t in (MANAGER, SAFE, MULTISEND)]:
        if cast("keccak", rpc("eth_getCode", target, pin)) != expected:
            return dict(out, reason=f"Unsupported deployed runtime at {target}")
    if uint(safe, "masterCopy()") != int(SAFE, 16) or uint(hook, "poolManager()") != int(MANAGER, 16):
        return dict(out, reason="Unexpected Safe singleton or hook PoolManager")
    key = read(hook, "poolKey()")
    direction = uint(hook, "baseIsCurrency0()")
    if (
        len(key) != 5
        or not 0 < key[0] < key[1] < 2**160
        or key[4] != int(hook, 16)
        or not 0 < key[2] < 10**6
        or not 0 < key[3] <= 32767
        or direction not in (0, 1)
    ):
        return dict(out, reason="Unsupported RangeCall pool key or base currency order")
    base, quote = (key[0], key[1]) if direction else (key[1], key[0])
    owners = read(safe, "getOwners()")
    threshold = uint(safe, "getThreshold()")
    if len(owners) < 3 or owners[:2] != [32, len(owners) - 2] or not 0 < threshold <= len(owners) - 2:
        return dict(out, reason="Invalid Safe owner threshold")
    nonce = uint(safe, "nonce()")
    phase = uint(hook, "phase(uint256)", series)
    account = read(hook, "sharesOf(uint256,address)", series, safe)
    if len(account) != 2 or account[1] not in (0, 1) or not 0 <= account[0] < 2**128:
        return dict(out, reason="Malformed LP account")
    shares, claimed = account
    out.update(
        phase=PHASES[phase] if phase < len(PHASES) else str(phase),
        sharesRaw=str(shares),
        baseToken=f"0x{base:040x}",
        quoteToken=f"0x{quote:040x}",
        baseIsCurrency0=bool(direction),
        safeNonce=str(nonce),
        threshold=threshold,
        singleton=SAFE,
        safeVersion="1.4.1",
        multiSendCallOnly=MULTISEND,
        poolManager=MANAGER,
    )
    if not shares:
        out["expectedPayout"] = dict(baseRaw="0", quoteRaw="0", source="no remaining LP shares")
        return dict(out, reason="The Safe has no remaining shares in this series")
    if phase not in (3, 9):
        return dict(out, reason="Recovery requires an unfilled Void series or a closed Unsold series")
    receipt = read_receipt(read, hook, series)
    if (
        len(receipt) != RECEIPT_WORDS
        or receipt[0] != (1 if phase == 3 else 6)
        or not 0 < shares <= receipt[5] < 2**128
    ):
        return dict(out, reason="Inconsistent series receipt, phase or share supply")
    if phase == 3:
        try:
            amounts = payout(preview_close(rpc, safe, hook, series, pin, number), shares, claimed)
            source = "simulated close receipt"
        except (RuntimeError, ValueError):
            amounts = None
            source = (
                "The pre-close receipt has no settled balances and the post-close preview is unavailable"
            )
    else:
        amounts = payout(receipt, shares, claimed)
        if read(hook, "redeem(uint256)", series) != amounts:
            return dict(out, reason="Pinned redeem return differs from the pro-rata receipt")
        source = "settled receipt and simulated redeem"
    out["expectedPayout"] = dict(
        baseRaw=None if amounts is None else str(amounts[0]),
        quoteRaw=None if amounts is None else str(amounts[1]),
        source=source,
    )
    names = ("close", "redeem") if phase == 3 else ("redeem",)
    calls = [
        dict(action=name, to=hook, operation=0, value="0", data=calldata(f"{name}(uint256)", series))
        for name in names
    ]
    data = multisend(calls)
    out["simulation"] = simulate(rpc, safe, data, pin)
    if out["simulation"]["status"] != "succeeded":
        return dict(out, reason="The exact Safe batch did not have a confirmed successful simulation")
    digest = uint(safe, HASH_TX, MULTISEND, 0, data, 1, 0, 0, 0, ZERO, ZERO, nonce)
    tx = dict(
        to=MULTISEND,
        value="0",
        data=data,
        operation=1,
        safeTxGas="0",
        baseGas="0",
        gasPrice="0",
        gasToken=ZERO,
        refundReceiver=ZERO,
        nonce=str(nonce),
    )
    return dict(
        out, status="prepared", innerCalls=calls, safeTransaction=tx, safeTransactionHash=f"0x{digest:064x}"
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rpc", default=os.getenv("ETH_RPC_URL"), help="read-only Ethereum HTTP RPC")
    p.add_argument("--safe", required=True)
    p.add_argument("--hook", required=True, help="trusted RangeCall hook address")
    p.add_argument("--series", type=int, required=True)
    p.add_argument("--block", default="latest", help="32-byte canonical hash or latest, resolved once")
    p.add_argument("--json", action="store_true", help="emit the complete unsigned payload")
    args = p.parse_args()
    if not args.rpc:
        p.error("Provide --rpc or ETH_RPC_URL")
    try:
        out = prepare_recovery(rpc_transport(args.rpc), args.safe, args.hook, args.series, args.block)
    except (RuntimeError, ValueError) as exc:
        p.exit(2, f"Recovery unavailable: {exc}\n")
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print(
            f"Unsigned recovery  {out['status']}  |  {out.get('phase', 'unknown phase')}  |  {out['block']['hash']}"
        )
        estimate = out["expectedPayout"]
        if estimate["baseRaw"] is None:
            print(estimate["source"])
        else:
            print(f"Expected BASE {estimate['baseRaw']} raw  |  QUOTE {estimate['quoteRaw']} raw")
        if out["status"] == "prepared":
            print("Actions  " + " + ".join(call["action"] for call in out["innerCalls"]))
            print(f"Safe transaction hash  {out['safeTransactionHash']}")
            print("Use --json for the unsigned payload.")
        else:
            print(out["reason"])
    return 0 if out["status"] == "prepared" else 1


if __name__ == "__main__":
    sys.exit(main())
