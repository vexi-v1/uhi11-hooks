"""Sign an ordinary disposable CoW order and settle it through official GPv2 bytecode on Anvil only."""

import argparse
import gzip
import json
import sys
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import signed as sample

f, d = sample.f, sample.d
C = json.loads((HERE / "results.json").read_text())
M = C["market"]
BUDGET, TARGET, FEE = M["spentUsdc6"], M["filledWethWei"], M["protocolFeeWethWei"]
FULL, TAIL = (C["priceTest"][k] for k in ("feeInclusiveFullUsdc6", "feeInclusiveTailUsdc6"))
VAULT = "0xba12222222228d8ba445958a75a0704d566bf2c8"
DEPLOYMENT = "https://raw.githubusercontent.com/cowprotocol/contracts/53cc6b74d455d09d73dd8ae57e06d2a557d8000b/deployments/mainnet/"
CODE = {
    "GPv2AllowListAuthentication_Implementation": "6cc600fb0e50f8d53b49e456cb4ccaad20b2b777ee5694844ff35f95b6d90fee",
    "GPv2Settlement": "54cce8f47a776248b74640284876a1748f44509b18528c2b7d9150efdbead6d4",
}
SETTLE = "settle(address[],uint256[],(uint256,uint256,address,uint256,uint256,uint32,bytes32,uint256,uint256,uint256,bytes)[],(address,uint256,bytes)[][3])"
FIELDS = "address sellToken,address buyToken,address receiver,uint256 sellAmount,uint256 buyAmount,uint32 validTo,bytes32 appData,uint256 feeAmount,string kind,bool partiallyFillable,string sellTokenBalance,string buyTokenBalance"
DOMAIN = "string name,string version,uint256 chainId,address verifyingContract"


def typed_fields(fields):
    return [dict(zip(("type", "name"), spec.split())) for spec in fields.split(",")]


def creation(name):
    with urlopen(DEPLOYMENT + name + ".json", timeout=25) as r:
        code = json.load(r)["bytecode"]
    assert sha256(bytes.fromhex(code[2:])).hexdigest() == CODE[name]
    return code


def order(settlement, customer, expiry):
    message = dict(
        zip(
            [i["name"] for i in typed_fields(FIELDS)],
            (
                f.USDC,
                f.WETH,
                customer,
                BUDGET,
                M["signedBuyMinimum"],
                expiry,
                d.cast("keccak", "uhi-cow-local"),
                0,
                "sell",
                False,
                "erc20",
                "erc20",
            ),
        )
    )
    return {
        "types": {"Order": typed_fields(FIELDS), "EIP712Domain": typed_fields(DOMAIN)},
        "primaryType": "Order",
        "domain": {
            "name": "Gnosis Protocol",
            "version": "v2",
            "chainId": 31337,
            "verifyingContract": settlement,
        },
        "message": message,
    }


class GPv2(sample.Order):
    def compare(
        self,
        safe,
        hook,
        lens,
        plain,
        wallet,
        quote,
        close_twins,
        withdraw_plain,
        writer,
        plain_lp,
        anchors,
        epoch,
        *,
        include_standalone=True,
    ):
        n = safe.n
        assert n.rpc("eth_chainId") == "0x7a69" and n.rpc("eth_accounts")[:4] == n.actors
        customer = n.rpc("eth_accounts")[5]
        admin, solver = n.actors[0], safe.address
        assert (
            customer.lower() not in {s.lower() for s in n.actors + [solver]}
            and customer[2:].lower() != M["uid"][66:106]
        )
        n.actors.append(customer)
        codes = {name: creation(name) for name in CODE}
        before, stamp = n.rpc("evm_snapshot"), n.timestamp
        branches = {}
        for label in ("spot", "right"):
            if label == "right":
                assert n.rpc("evm_revert", before)
                n.timestamp = stamp
                safe.execute("solver.bid", hook, d.calldata(sample.BID, 1, 10_000_000, solver))
            auth = n.mine(
                "test.auth",
                admin,
                None,
                codes["GPv2AllowListAuthentication_Implementation"],
            )["contractAddress"]
            n.invoke("test.manager", admin, auth, "initializeManager(address)", admin)
            assert safe.read(auth, "isSolver(address)", solver) == [0]
            n.invoke("test.authorize", admin, auth, "addSolver(address)", solver)
            args = d.cast("abi-encode", "constructor(address,address)", auth, VAULT)
            gp = n.mine("test.settlement", admin, None, codes["GPv2Settlement"] + args[2:])["contractAddress"]
            relayer = f"0x{safe.read(gp, 'vaultRelayer()')[0]:040x}"
            assert safe.read(gp, "authenticator()") == [int(auth, 16)] and safe.read(gp, "vault()") == [
                int(VAULT, 16)
            ]
            assert safe.read(auth, "isSolver(address)", solver) == [1] and safe.read(
                auth, "isSolver(address)", customer
            ) == [0]
            n.invoke(
                "test.walletFunding",
                admin,
                f.USDC,
                "transfer(address,uint256)",
                customer,
                BUDGET,
            )
            n.invoke(
                "test.relayerApproval",
                customer,
                f.USDC,
                "approve(address,uint256)",
                relayer,
                BUDGET,
            )
            close_twins(label)
            due = epoch + 39911
            typed = order(gp, customer, due + (1794742483 - 1794740711))
            assert (
                n.rpc("eth_chainId") == "0x7a69"
                and customer in n.actors
                and gp.lower() != "0x9008d19f58aabd9ed0d60971565aa8510560ab41"
            )
            sig = n.rpc("eth_signTypedData_v4", customer, json.dumps(typed))
            if int(sig[-2:], 16) < 2:
                sig = sig[:-2] + f"{27 + int(sig[-2:], 16):02x}"
            o = typed["message"]
            trade = (
                f"(2,3,{customer},{BUDGET},{o['buyAmount']},{o['validTo']},{o['appData']},0,0,{BUDGET},{sig})"
            )
            pay_solver = d.calldata("transfer(address,uint256)", solver, BUDGET)
            prices = "[" + ",".join(map(str, M["historicClearingPrices"])) + "]"
            settle = d.calldata(
                SETTLE,
                f"[{f.USDC},{f.WETH},{f.USDC},{f.WETH}]",
                prices,
                f"[{trade}]",
                f"[[],[({f.USDC},0,{pay_solver})],[]]",
            )

            def balances(gp=gp, relayer=relayer):
                return {
                    "buyer": wallet(customer),
                    "solver": wallet(solver),
                    "settlement": wallet(gp),
                    "right": safe.read(hook, "balanceOf(address,uint256)", solver, 1)[0],
                    "allowance": safe.read(f.USDC, "allowance(address,address)", customer, relayer)[0],
                }

            initial = balances()
            assert initial["settlement"] == [0, 0] and initial["buyer"] == [0, BUDGET]
            legs = []
            if label == "right":
                claim, inv = safe.read(hook, "quote(uint256)", 1)[1:3]
                q, c, strike = safe.read(
                    lens,
                    "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                    hook,
                    1,
                    inv,
                    inv,
                    0,
                    "0x",
                )[:3]
                assert (q, c, strike) == (
                    inv,
                    claim,
                    C["priceTest"]["feeInclusiveStrikeNetPlusTailUsdc6"] - TAIL + claim,
                )
                legs.append(
                    (
                        hook,
                        d.calldata(sample.EXERCISE, 1, inv, inv, claim, strike, "0x"),
                    )
                )
            else:
                inv = 0
            size, cap = TARGET + FEE - inv, (TAIL if inv else FULL)
            assert M["quoteUsdc6"]["buyTailWithFee" if inv else "buyFullWithFee"]["v3-100"] == cap
            legs.extend(
                [
                    (
                        sample.ROUTER,
                        sample.swap("v3.100", solver, size, cap, due + 120),
                    ),
                    (f.WETH, d.calldata("transfer(address,uint256)", gp, TARGET + FEE)),
                    (gp, settle),
                ]
            )
            n.timestamp = due - 1
            saved = n.rpc("evm_snapshot") if label == "right" and include_standalone else None
            safe.batch(label, legs)
            final = balances()
            exp = BUDGET - (C["priceTest"]["feeInclusiveStrikeNetPlusTailUsdc6"] if inv else FULL)
            assert final == {
                "buyer": [TARGET, 0],
                "solver": [0, initial["solver"][1] + exp],
                "settlement": [FEE, 0],
                "right": 0,
                "allowance": 0,
            }
            receipt = n.receipts[label]
            topic = d.cast("keccak", "Trade(address,address,address,uint256,uint256,uint256,bytes)")
            (trade_log,) = [
                e
                for e in receipt["receipt"]["logs"]
                if e["address"].lower() == gp and e["topics"][0] == topic
            ]
            uid = "0x" + trade_log["data"][2 + 32 * 7 * 2 : 2 + (32 * 7 + 56) * 2]
            assert uid[66:106] == customer[2:].lower() and uid != M["uid"]
            assert safe.read(gp, "filledAmount(bytes)", uid) == [BUDGET]
            branches[label] = {
                "initial": initial,
                "final": final,
                "solverReceipt": receipt,
                "customerOrder": typed,
                "customerSignature": sig,
                "uid": uid,
                "testAuth": auth,
                "testSettlement": gp,
                "testRelayer": relayer,
                "solver": solver,
                "owner": safe.owner,
                "customer": customer,
                "legs": legs,
                "solverSafeAuthorization": safe.envelopes[label],
                "signedBid": n.receipts.get("solver.bid") if label == "right" else None,
            }
            if saved is not None:
                assert n.rpc("evm_revert", saved)
                n.timestamp = due - 1
                assert balances() == initial
                sale = max(M["quoteUsdc6"]["sellInventory"].values())
                assert sale == M["quoteUsdc6"]["sellInventory"]["v3-100"]
                standalone = [
                    legs[0],
                    (f.WETH, d.calldata("approve(address,uint256)", f.V3_ROUTER, inv)),
                    (
                        f.V3_ROUTER,
                        d.calldata(
                            "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))",
                            f"({f.WETH},{f.USDC},100,{solver},{inv},{sale},0)",
                        ),
                    ),
                ]
                safe.batch("noOrder", standalone)
                no_fill = balances()
                assert no_fill == {
                    **initial,
                    "right": 0,
                    "solver": [0, initial["solver"][1] + sale - strike + claim],
                }
                assert safe.read(f.WETH, "allowance(address,address)", solver, f.V3_ROUTER) == [0]
                branches["noOrder"] = {
                    "initial": initial,
                    "final": no_fill,
                    "solverReceipt": n.receipts["noOrder"],
                    "legs": standalone,
                    "solverSafeAuthorization": safe.envelopes["noOrder"],
                    "solver": solver,
                    "owner": safe.owner,
                    "testSettlement": gp,
                    "customer": customer,
                }
        return branches


def h(value):
    return d.cast("keccak", value)


def struct_hash(name, fields, values):
    types, args = ["bytes32"], [h(name + "(" + fields + ")")]
    for spec, value in zip(typed_fields(fields), values):
        t = spec["type"]
        types.append("bytes32" if t == "string" else t)
        args.append(h(value) if t == "string" else str(value).lower() if t == "bool" else value)
    return h(d.cast("abi-encode", "s(" + ",".join(types) + ")", *args))


def verify(paths):
    from safe_batch import MULTI
    from safe_order_proof import recover_signed_call

    with d.fresh_node() as evm:
        for name, a in paths.items():
            tx, who, owner, gp = (
                a["solverReceipt"],
                a["solver"],
                a["customer"],
                a["testSettlement"],
            )
            raw = f.verify_envelope(tx)
            assert tx["gasUsed"] == int(tx["receipt"]["gasUsed"], 16) and tx["receipt"]["status"] == "0x1"
            assert raw["to"].lower() == who.lower() and raw["signer"].lower() == a["owner"].lower()
            auth = a["solverSafeAuthorization"]
            recover_signed_call(
                evm,
                who,
                a["owner"],
                auth,
                MULTI,
                sample.packed(a["legs"]),
                1,
                raw["input"],
            )
            actor = {"buyer": owner, "solver": who, "settlement": gp}
            for role, account in actor.items():
                diff = [b - c for b, c in zip(a["final"][role], a["initial"][role])]
                assert diff == [sample.moves(tx, t, account) for t in (f.WETH, f.USDC)]
            logs = tx["receipt"]["logs"]
            trades = [
                e
                for e in logs
                if e["address"].lower() == gp
                and e["topics"][0]
                == d.cast(
                    "keccak",
                    "Trade(address,address,address,uint256,uint256,uint256,bytes)",
                )
            ]
            if name == "noOrder":
                assert (
                    not trades and a["final"]["buyer"] == a["initial"]["buyer"] and a["final"]["right"] == 0
                )
                assert a["final"]["solver"][1] - a["initial"]["solver"][1] == int(
                    Decimal(C["priceTest"]["currentStandaloneLiquidationBeforePremiumUSDC"]) * 10**6
                )
                continue
            (tr,) = trades
            (settled,) = [
                e
                for e in logs
                if e["address"].lower() == gp and e["topics"][0] == d.cast("keccak", "Settlement(address)")
            ]
            assert (
                tr["topics"][1][-40:] == owner[2:].lower() and settled["topics"][1][-40:] == who[2:].lower()
            )
            typed, sig = a["customerOrder"], a["customerSignature"]
            msg = typed["message"]
            assert (
                typed == order(gp, owner, msg["validTo"])
                and msg["validTo"] - tx["timestamp"] == 1794742483 - 1794740711
            )
            domain = struct_hash("EIP712Domain", DOMAIN, typed["domain"].values())
            digest = h("0x1901" + domain[2:] + struct_hash("Order", FIELDS, msg.values())[2:])
            uid = digest + owner[2:].lower() + f"{msg['validTo']:08x}"
            assert uid == a["uid"] and uid[2:] in tr["data"] and sig[2:] in a["legs"][-1][1]
            recovery = digest + f"{int(sig[-2:], 16):064x}" + sig[2:130]
            assert int(
                evm.rpc(
                    "eth_call",
                    {"to": "0x" + "00" * 19 + "01", "data": recovery},
                    "latest",
                ),
                16,
            ) == int(owner, 16)
            assert d.words(tr["data"])[:5] == [
                int(f.USDC, 16),
                int(f.WETH, 16),
                BUDGET,
                TARGET,
                0,
            ]
            assert a["final"]["buyer"] == [TARGET, 0] and a["final"]["settlement"] == [
                FEE,
                0,
            ]
            assert a["initial"]["buyer"] == [0, BUDGET] and a["initial"]["settlement"] == [0, 0]
            cost = FULL if name == "spot" else C["priceTest"]["feeInclusiveStrikeNetPlusTailUsdc6"]
            assert a["final"]["solver"][1] - a["initial"]["solver"][1] == BUDGET - cost
            if name == "right":
                bid = a["signedBid"]
                assert (
                    f.verify_envelope(bid)["to"].lower() == who.lower()
                    and sample.moves(bid, f.USDC, who) == -3_760_085
                )
                assert a["initial"]["right"] == 1 and a["final"]["right"] == 0
    assert set(paths) == {"spot", "right", "noOrder"}
    assert paths["right"]["solverReceipt"]["parentHash"] == paths["noOrder"]["solverReceipt"]["parentHash"]
    assert (
        paths["right"]["uid"] == paths["spot"]["uid"]
        and paths["right"]["testSettlement"] == paths["spot"]["testSettlement"]
    )
    return {key: entry["solverReceipt"]["gasUsed"] for key, entry in paths.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.verify:
        print(verify(json.loads(gzip.decompress(args.verify.read_bytes()))))
        return
    terms = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(x["call"]["119"] for x in terms["daily"] if x["call"]["119"]["date"] == "2026-11-15")
    row = {**row, "closeBlock": sample.BLOCK}
    with f.fork(sample.BLOCK) as n:
        study = GPv2(n, row)
        paths = f.run(
            n,
            row,
            True,
            study=study,
            fund_setup=study.seed,
            safe_funding=FULL,
            expected_fork_hash=sample.BLOCK_HASH,
        )
    args.out.write_bytes(gzip.compress(json.dumps(paths, separators=(",", ":")).encode(), mtime=0))
    print(verify(paths))


if __name__ == "__main__":
    main()
