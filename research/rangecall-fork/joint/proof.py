"""Offline signature and mined gas evidence for the joint-premium fork samples."""

from replay import core
from safe_batch import MULTI, ROUTER, SAFE_FIELDS, SAFE_TX

SAFE_NONCES = {
    "safe.approvals": 0,
    "joint.approveSpot": 0,
    "safe.bid": 1,
    "joint.buyerFirst.spot": 1,
    "joint.writerFirst.spot": 1,
    "safe.twin.split": 2,
    "joint.splitOnBackground": 2,
}
COST_LABELS = {
    "approval.writer",
    "approval.plainLP",
    "writer.deposit",
    "plain.deposit",
    "safe.approvals",
    "joint.approveSpot",
    "safe.bid",
    "safe.twin.split",
    "writer.redeem.twin",
    "joint.buyerFirst.spot",
    "joint.writerFirst.spot",
    "joint.buyerFirst.withdraw",
    "joint.writerFirst.withdraw",
}


def dynamic_bytes(body, offset):
    size = int.from_bytes(body[offset : offset + 32], "big")
    assert offset + 32 + size <= len(body)
    return "0x" + body[offset + 32 : offset + 32 + size].hex()


def verify_signed(sample):
    d = core.demo
    rs = sample["receipts"]
    safe, owner, hook = (sample[k].lower() for k in ("safe", "owner", "hook"))
    assert sample["chainId"] == 31337
    missing = (COST_LABELS | set(SAFE_NONCES)) - rs.keys()
    if missing:
        raise ValueError(f"Missing required evidence for {sorted(missing)}")
    assert sample["safeSignatures"].keys() == SAFE_NONCES.keys()
    domain_type = d.cast("keccak", "EIP712Domain(uint256 chainId,address verifyingContract)")
    domain = d.cast("keccak", d.cast("abi-encode", "d(bytes32,uint256,address)", domain_type, 31337, safe))
    safe_type = d.cast("keccak", "SafeTx(" + ",".join(f"{kind} {name}" for name, kind in SAFE_FIELDS) + ")")
    success = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
    decoded = {}
    with d.fresh_node() as evm:  # No fork or archive. Only the local ecrecover precompile is called.
        for label, item in rs.items():
            if not item.get("rawSigned") or not item.get("receipt"):
                raise ValueError(f"Missing signed envelope or receipt for {label}")
            tx = core.verify_envelope(item)
            decoded[label] = tx
            receipt = item["receipt"]
            assert tx["hash"] == receipt["transactionHash"]
            assert (
                tx["signer"].lower() == receipt["from"].lower() and tx["to"].lower() == receipt["to"].lower()
            )
            assert (
                receipt["type"] == tx["type"] == "0x0" and item["status"] == int(receipt["status"], 16) == 1
            )
            assert item["blockHash"] == receipt["blockHash"] and item["block"] == int(
                receipt["blockNumber"], 16
            )
            assert int(receipt["transactionIndex"], 16) == 0
            limit = int(tx["gas"], 16)
            used = int(receipt["gasUsed"], 16)
            assert item["gasLimit"] == limit and item["gasUsed"] == used == int(
                receipt["cumulativeGasUsed"], 16
            )
            assert 0 < used <= limit
            assert (
                item["gasPriceWei"]
                == int(tx["gasPrice"], 16)
                == int(receipt["effectiveGasPrice"], 16)
                == core.GAS_PRICE
            )
            if label not in SAFE_NONCES:
                assert tx["to"].lower() != safe
                continue
            assert tx["signer"].lower() == owner and tx["to"].lower() == safe
            assert tx["input"][:10] == d.cast("sig", SAFE_TX)
            body = bytes.fromhex(tx["input"][10:])
            words = [int.from_bytes(body[i : i + 32], "big") for i in range(0, 320, 32)]
            target = f"0x{words[0]:040x}"
            call, signature = dynamic_bytes(body, words[2]), dynamic_bytes(body, words[9])
            signed = sample["safeSignatures"][label]
            assert signed["nonce"] == SAFE_NONCES[label] and signature == signed["signature"]
            assert all(words[i] == 0 for i in (1, 4, 5, 6, 7, 8))
            encoded = d.cast(
                "abi-encode",
                "s(bytes32,address,uint256,bytes32,uint8,uint256,uint256,uint256,address,address,uint256)",
                safe_type,
                target,
                0,
                d.cast("keccak", call),
                words[3],
                0,
                0,
                0,
                d.ZERO,
                d.ZERO,
                signed["nonce"],
            )
            digest = d.cast("keccak", "0x1901" + domain[2:] + d.cast("keccak", encoded)[2:])
            assert digest == signed["innerHash"]
            assert len(signature) == 132 and int(signature[-2:], 16) in (27, 28)
            preimage = digest + f"{int(signature[-2:], 16):064x}" + signature[2:130]
            recovered = evm.rpc("eth_call", {"to": "0x" + "00" * 19 + "01", "data": preimage}, "latest")
            assert int(recovered, 16) == int(owner, 16)
            assert any(
                l["address"].lower() == safe and l["topics"] == [success, digest] and int(l["data"], 16) == 0
                for l in receipt["logs"]
            )
            if label == "safe.bid":
                assert target == hook and words[3] == 0
                assert call == d.calldata(
                    "bid(uint256,uint256,address)", 1, sample["joint"]["bidMaxUSDC"], safe
                )
            elif label.endswith(".spot"):
                assert (
                    target == ROUTER.lower()
                    and words[3] == 0
                    and call[:10] == d.cast("sig", "execute(bytes,bytes[],uint256)")
                )
            else:
                assert (
                    target == MULTI.lower()
                    and words[3] == 1
                    and call[:10] == d.cast("sig", "multiSend(bytes)")
                )
    # Bind the setup charges to the two LPs and actual destinations used for their positions.
    for role, close in [("writer", "writer.redeem.twin"), ("plainLP", "joint.buyerFirst.withdraw")]:
        deposit = decoded["writer.deposit" if role == "writer" else "plain.deposit"]
        approval = decoded["approval." + role]
        assert approval["signer"].lower() == deposit["signer"].lower() == decoded[close]["signer"].lower()
        assert (
            approval["to"].lower() == core.WETH.lower()
            and deposit["to"].lower() == decoded[close]["to"].lower()
        )
        assert approval["input"] == d.calldata("approve(address,uint256)", deposit["to"], d.MAX)
        token_logs = rs["writer.deposit" if role == "writer" else "plain.deposit"]["receipt"]["logs"]
        transfer = d.cast("keccak", "Transfer(address,address,uint256)")
        assert any(
            l["address"].lower() == core.WETH.lower()
            and len(l["topics"]) == 3
            and l["topics"][0] == transfer
            and int(l["topics"][1], 16) == int(deposit["signer"], 16)
            and int(l["topics"][2], 16) == int(core.MANAGER, 16)
            and int(l["data"], 16) == 999999999999999644
            for l in token_logs
        )
