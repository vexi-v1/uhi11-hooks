"""Privately sign the prespecified cancellation exits against the five ordinary close markets."""

import argparse
from contextlib import contextmanager
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
evening = runpy.run_path(str(HERE.parent / "evening.py"))
f, d, v3, FORK, EX, LENS, PERMIT2, ROUTER = (
    evening[k] for k in ("f", "d", "v3", "FORK", "EX", "LENS", "PERMIT2", "ROUTER")
)
from market import states, best
from safe_prepare import sale_call
from safe_order_proof import topic, recover_signed_call

load = evening["load"]
Q = load(HERE.parent / "quotes.json")
B = Q["budgets"]["25"]
ANCHOR = Q["anchors"]["close"]
VENUES = load(HERE.parent.parent / "market.json")["venueStates"]["close"]
FEES = load(FORK / "fees/results.json")["blocks"]["close"]
RATE = FEES["baseFeeWei"] + FEES["effectivePriorityWei"][1]
INVENTORY = Q["lot"]["inventory"]
CLAIM = Q["lot"]["cashClaim"]
ATOMIC = load(HERE.parent / "entry-batch/receipts.json.gz")["20"]["branches"]["atomic"][0]
ATOMIC_POLICY = dict(
    morningWETH=ATOMIC["after"]["wallet"][0],
    morningSpend=25_000_000 - ATOMIC["after"]["wallet"][1],
    spotSpend=2_000_000_000 - ATOMIC["after"]["tokenGrant"],
)
BUDGET = 25_000_000
RELEASE = 1_975_000_000


@contextmanager
def sibling(n):
    snap, timestamp = n.rpc("evm_snapshot"), n.timestamp
    head = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    try:
        yield
    finally:
        assert n.rpc("evm_revert", snap)
        n.timestamp = timestamp
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == head


def quote_sales(read, amount):
    # Token0 is USDC, token1 WETH in the unhooked v4 pool and all four v3 tiers.
    result = []
    for venue in VENUES:
        if venue["protocol"] == "v4":
            value = read(
                f.QUOTER,
                f"quoteExactInputSingle(({d.KEY},bool,uint128,bytes))",
                f"({f.key(10, d.ZERO)},false,{amount},0x)",
            )
        else:
            value = read(
                v3.QUOTER,
                "quoteExactInputSingle((address,address,uint256,uint24,uint160))",
                f"({f.WETH},{f.USDC},{amount},{venue['fee']},0)",
            )
        assert value[0] > 0
        result.append(value[0])
    return result


def sale_data(who, venue, amount, minimum, deadline):
    if venue["protocol"] == "v4":
        return sale_call(f.key(10, d.ZERO), False, f.WETH, f.USDC, amount, minimum, deadline)
    path = f.WETH.lower() + f"{venue['fee']:06x}" + f.USDC[2:].lower()
    encoded = d.cast(
        "abi-encode", "p(address,uint256,uint256,bytes,bool)", who, amount, minimum, path, "false"
    )
    return d.calldata("execute(bytes,bytes[],uint256)", "0x00", f"[{encoded}]", deadline)


def calls(case, row):
    items = []
    if row["hasRight"]:
        q = row["physical"]
        items.append((case["hook"], d.calldata(EX, 1, q, q, row["claim"], row["strike"], "0x")))
    if row["saleInput"]:
        # Transfers exactly this order's WETH. Existing permit/allowance balances are untouched.
        items.extend(
            [
                (f.WETH, d.calldata("transfer(address,uint256)", ROUTER, row["saleInput"])),
                (
                    ROUTER,
                    sale_data(
                        case["safe"],
                        row["venue"],
                        row["saleInput"],
                        row["minimumSaleOutput"],
                        row["deadline"],
                    ),
                ),
            ]
        )
    return items


class Cancellation(v3.VenueStudy):
    def compare(
        self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
    ):
        n, who, sponsor = safe.n, safe.address, safe.n.actors[0]
        head = lambda: n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        balance = lambda token, address: safe.read(token, "balanceOf(address)", address)[0]
        right = lambda: safe.read(hook, "balanceOf(address,uint256)", who, 1)[0]
        term = B["terms"][str(self.reserve_bps)]
        case = dict(
            safe=who,
            owner=safe.owner,
            hook=hook,
            lens=lens,
            anchor=anchors["close"],
            rows={},
            seed=self.funding,
        )
        assert case["anchor"] == ANCHOR and wallet(who) == [0, BUDGET] and safe.nonce() == 1
        cache = {}

        def branch(policy_name, has_right, release):
            atomic = policy_name == "atomic"
            policy = (
                ATOMIC_POLICY if atomic else (term["policies"][policy_name] if has_right else B["ordinary"])
            )
            if has_right and not atomic:
                safe.execute("bid", hook, d.calldata("bid(uint256,uint256,address)", 1, term["ask"], who))
                assert right() == 1 and wallet(who) == [0, BUDGET - term["premium"]]
            early, spent = policy["morningWETH"], policy["spotSpend"]
            if early:
                # Reconstruct this exact already-signed morning without moving an evening venue.
                grant = 2_000_000_000 - spent
                exp = safe.read(PERMIT2, "allowance(address,address,address)", who, f.USDC, ROUTER)[1]
                if atomic:
                    exp = ATOMIC["after"]["routerGrant"][1]
                carry_calls = [
                    (f.USDC, d.calldata("transfer(address,uint256)", sponsor, spent)),
                    (f.USDC, d.calldata("approve(address,uint256)", PERMIT2, grant)),
                    (
                        PERMIT2,
                        d.calldata("approve(address,address,uint160,uint48)", f.USDC, ROUTER, grant, exp),
                    ),
                ]
                if atomic:
                    # Place the bid on the same next auction second, while reproducing the
                    # single Safe nonce and allowance effects of the signed historical-price spot buy.
                    carry_calls.insert(
                        0, (hook, d.calldata("bid(uint256,uint256,address)", 1, term["ask"], who))
                    )
                if not atomic:
                    n.invoke("fixture.carryWETH", sponsor, f.WETH, "transfer(address,uint256)", who, early)
                safe.batch("fixture.carryCash", carry_calls)
                if atomic:
                    n.invoke("fixture.carryWETH", sponsor, f.WETH, "transfer(address,uint256)", who, early)
                    grants = dict(
                        hookGrant=safe.read(f.USDC, "allowance(address,address)", who, hook)[0],
                        tokenGrant=safe.read(f.USDC, "allowance(address,address)", who, PERMIT2)[0],
                        routerGrant=safe.read(
                            PERMIT2, "allowance(address,address,address)", who, f.USDC, ROUTER
                        ),
                    )
                    assert all(ATOMIC["after"][k] == v for k, v in grants.items())
                    case["morning"] = dict(txHash=ATOMIC["tx"]["hash"], grants=grants)
            early_cash = BUDGET - policy["morningSpend"]
            assert wallet(who) == [early, early_cash] and safe.nonce() == 1 + int(has_right) + int(
                early > 0
            ) - int(atomic)
            if release:
                n.invoke("fixture.release", sponsor, f.USDC, "transfer(address,uint256)", who, release)
            close_twins("fixture.close")
            assert states(safe.read, ANCHOR) == VENUES
            parent = head()

            def measure(label, quantity, reject=False):
                before = wallet(who)
                nonce = safe.nonce()
                assert before == [early, early_cash + release]
                if has_right:
                    bought, claim, strike = d.words(
                        n.call(who, lens, LENS, hook, 1, quantity, quantity, 0, "0x")
                    )[:3]
                    assert bought == quantity and claim == CLAIM
                else:
                    claim = strike = 0
                amount = quantity + early
                if amount and amount not in cache:
                    cache[amount] = quote_sales(safe.read, amount)
                quotes = cache.get(amount, [])
                output, venue = best(VENUES, quotes, exact_input=True) if quotes else (0, None)
                row = dict(
                    hasRight=has_right,
                    earlyWETH=early,
                    earlyCash=early_cash,
                    release=release,
                    physical=quantity,
                    claim=claim,
                    strike=strike,
                    minimumWorkingCash=max(0, strike - claim),
                    saleInput=amount,
                    minimumSaleOutput=output,
                    saleOutput=0 if reject else output,
                    fiveQuotes=quotes,
                    venue=venue,
                    deadline=n.timestamp + 120,
                    parent=parent,
                    walletBefore=before,
                    nonceBefore=nonce,
                    beforeRight=right(),
                    routerBefore=balance(f.WETH, ROUTER),
                )
                target, data, op = evening["signed_payload"](calls(case, row))
                owner_before = int(n.rpc("eth_getBalance", safe.owner, "latest"), 16)
                if reject:
                    tx, frames = safe.execute(label, target, data, op, reject=True)
                    auth = tx.pop("safeSignature")
                    pay = d.calldata("transferFrom(address,address,uint256)", who, f.MANAGER, strike - claim)
                    (leaf,) = (
                        x
                        for x in frames
                        if x.get("to", "").lower() == f.USDC.lower()
                        and x.get("input") == pay
                        and x.get("error")
                    )
                    row["failure"] = {k: leaf[k] for k in ("from", "to", "input", "output", "error")}
                else:
                    safe.execute(label, target, data, op)
                    tx, auth = n.receipts[label], safe.envelopes[label]
                after = wallet(who)
                row.update(
                    tx=tx,
                    auth=auth,
                    walletAfter=after,
                    nonceAfter=safe.nonce(),
                    afterRight=right(),
                    routerAfter=balance(f.WETH, ROUTER),
                    ownerCostWei=owner_before - int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
                )
                assert tx["parentHash"] == parent and row["ownerCostWei"] == tx["gasUsed"] * RATE
                assert row["routerAfter"] == row["routerBefore"]
                assert after == (before if reject else [0, before[1] + claim - strike + output])
                return row

            exits = [("cash", 0)] if has_right else [("ordinary", 0)]
            if has_right and (release or (self.reserve_bps == 20 and policy_name == "spend")):
                exits.append(("physical", INVENTORY))
            for opt, qty in exits:
                with sibling(n):
                    key = f"{policy_name}.{opt}"
                    if not release:
                        key = "unfunded." + key
                    item = measure(key, qty, not release and qty > 0)
                    if has_right:
                        case["rows"][key] = item
                    else:
                        case["ordinary" if release else "unfundedOrdinary"] = item

        if self.atomic_only:
            with sibling(n):
                branch("atomic", True, 0)
            return case
        if self.reserve_bps == 20:
            with sibling(n):
                branch("ordinary", False, RELEASE)
            with sibling(n):
                branch("ordinary", False, 0)
        for name in ("hold", "spend"):
            with sibling(n):
                branch(name, True, RELEASE)
            with sibling(n):
                branch(name, True, 0)
        return case


def mine(only_atomic=False):
    source = load(FORK.parent / "v4-holdout/results.json")["daily"]
    day = next(row["call"]["119"] for row in source if row["call"]["119"]["date"] == "2026-11-15")
    f.GAS_PRICE = RATE
    result = dict(cases={})
    groups = [] if only_atomic else [("20", "original"), ("134", "repriced")]
    for bps, name in [*groups, ("atomic20", "original")]:
        study = Cancellation(None, name)
        study.atomic_only = bps == "atomic20"
        with f.fork(ANCHOR["block"]) as n:
            sample = f.run(
                n,
                day,
                safe_batch=True,
                study=study,
                fund_setup=study.seed,
                safe_funding=BUDGET,
                expected_fork_hash=ANCHOR["hash"],
            )
            if study.atomic_only:
                result["atomic20"] = sample
            else:
                result["cases"][bps] = sample
            print("Mined", bps, flush=True)
    return result


def verify(sample):
    def keccak(name):
        return d.cast("keccak", name)

    swap_v3 = keccak("Swap(address,address,int256,int256,uint160,uint128,int24)")
    swap_v4 = keccak("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    ex = keccak("Exercised(uint256,address,uint256,uint256,uint256,uint160)")
    transfer = keccak("Transfer(address,address,uint256)")
    success = keccak("ExecutionSuccess(bytes32,uint256)")
    assert set(sample["cases"]) == {"20", "134"}
    with d.fresh_node() as vm:
        for bps, case in [*sample["cases"].items(), ("atomic20", sample["atomic20"])]:
            who, owner = case["safe"], case["owner"]
            assert case["anchor"] == ANCHOR and FEES["hash"] == ANCHOR["hash"]
            atomic = bps == "atomic20"
            if atomic:
                assert case["morning"]["txHash"] == ATOMIC["tx"]["hash"]
                assert all(ATOMIC["after"][k] == v for k, v in case["morning"]["grants"].items())
                assert set(case["rows"]) == {"unfunded.atomic.cash"}
            else:
                assert set(case["rows"]) == {
                    p + "." + m for p in ("spend", "hold") for m in ("cash", "physical")
                } | {"unfunded.hold.cash", "unfunded.spend.cash"} | (
                    {"unfunded.spend.physical"} if bps == "20" else set()
                )
            rows = dict(case["rows"])
            if bps == "20":
                rows["ordinary"] = case["ordinary"]
                rows["unfunded.ordinary"] = case["unfundedOrdinary"]
            for label, r in rows.items():
                ordinary = label in ("ordinary", "unfunded.ordinary")
                early_policy = (
                    ATOMIC_POLICY
                    if atomic
                    else (B["ordinary"] if ordinary else B["terms"][bps]["policies"][label.split(".")[-2]])
                )
                unfunded = label.startswith("unfunded.")
                failed = unfunded and label.endswith("physical")
                assert r["hasRight"] == int(not ordinary)
                assert r["physical"] == (INVENTORY if label.endswith("physical") else 0)
                assert r["claim"] == (0 if ordinary else CLAIM)
                assert (
                    r["earlyWETH"] == early_policy["morningWETH"]
                    and r["earlyCash"] == BUDGET - early_policy["morningSpend"]
                )
                assert r["release"] == (0 if unfunded else RELEASE)
                assert r["saleInput"] == r["physical"] + r["earlyWETH"]
                assert r["minimumWorkingCash"] == max(0, r["strike"] - r["claim"])
                if r["saleInput"]:
                    assert len(r["fiveQuotes"]) == 5 and all(x > 0 for x in r["fiveQuotes"])
                    quoted, venue = best(VENUES, r["fiveQuotes"], exact_input=True)
                    assert r["venue"] == venue and r["minimumSaleOutput"] == quoted
                else:
                    assert not r["fiveQuotes"] and r["venue"] is None and r["minimumSaleOutput"] == 0
                assert r["saleOutput"] == (0 if failed else r["minimumSaleOutput"])
                tx, auth = r["tx"], r["auth"]
                rc = tx["receipt"]
                logs = rc["logs"]
                outer = f.verify_envelope(tx)
                assert tx["hash"] == rc["transactionHash"] and tx["blockHash"] == rc["blockHash"]
                assert tx["parentHash"] == r["parent"] and tx["timestamp"] == r["deadline"] - 119
                assert tx["gasUsed"] == int(rc["gasUsed"], 16) and int(rc["effectiveGasPrice"], 16) == RATE
                assert tx["gasUsed"] * RATE == r["ownerCostWei"]
                assert outer["signer"].lower() == owner.lower() and outer["to"].lower() == who.lower()
                assert (
                    auth["nonce"]
                    == r["nonceBefore"]
                    == 1 + int(r["hasRight"]) + int(r["earlyWETH"] > 0) - int(atomic)
                )
                target, data, op = evening["signed_payload"](calls(case, r))
                digest = recover_signed_call(vm, who, owner, auth, target, data, op, outer["input"])
                assert r["beforeRight"] == r["hasRight"] and r["routerBefore"] == r["routerAfter"]
                assert r["walletBefore"] == [r["earlyWETH"], r["earlyCash"] + r["release"]]
                assert (tx["status"], int(rc["status"], 16)) == (int(not failed), int(not failed))
                if failed:
                    assert not logs and r["walletBefore"] == r["walletAfter"] and r["afterRight"] == 1
                    assert (
                        r["nonceBefore"] == r["nonceAfter"] and r["walletBefore"][1] < r["minimumWorkingCash"]
                    )
                    leaf = r["failure"]
                    assert (
                        leaf["from"].lower() == case["hook"].lower() and leaf["to"].lower() == f.USDC.lower()
                    )
                    assert leaf["input"] == d.calldata(
                        "transferFrom(address,address,uint256)", who, f.MANAGER, r["minimumWorkingCash"]
                    )
                    assert leaf["output"] == d.calldata(
                        "Error(string)", "ERC20: transfer amount exceeds balance"
                    )
                    continue
                assert any(
                    l["address"].lower() == who.lower() and l["topics"] == [success, digest] for l in logs
                )
                assert r["afterRight"] == 0 and r["nonceAfter"] == r["nonceBefore"] + 1
                assert r["walletAfter"] == [
                    0,
                    r["walletBefore"][1] + r["claim"] - r["strike"] + r["saleOutput"],
                ]
                for idx, token in enumerate((f.WETH, f.USDC)):
                    flow = sum(
                        int(l["data"], 16)
                        * (int(l["topics"][2] == topic(who)) - int(l["topics"][1] == topic(who)))
                        for l in logs
                        if l["address"].lower() == token.lower()
                        and len(l["topics"]) == 3
                        and l["topics"][0] == transfer
                    )
                    assert flow == r["walletAfter"][idx] - r["walletBefore"][idx]
                if r["hasRight"]:
                    (event,) = (
                        l
                        for l in logs
                        if l["address"].lower() == case["hook"].lower()
                        and l["topics"] == [ex, topic(1), topic(who)]
                    )
                    assert d.words(event["data"]) == [
                        r["physical"],
                        r["strike"],
                        r["claim"],
                        ANCHOR["slot0"][0],
                    ]
                if r["saleInput"]:
                    (prefund,) = (
                        l
                        for l in logs
                        if l["address"].lower() == f.WETH.lower()
                        and l["topics"] == [transfer, topic(who), topic(ROUTER)]
                    )
                    assert int(prefund["data"], 16) == r["saleInput"]
                    pool = r["venue"]["pool"]
                    if r["venue"]["protocol"] == "v3":
                        (event,) = (
                            l
                            for l in logs
                            if l["address"].lower() == pool
                            and l["topics"] == [swap_v3, topic(ROUTER), topic(who)]
                        )
                        assert d.words(event["data"])[:2] == [2**256 - r["saleOutput"], r["saleInput"]]
                    else:
                        (event,) = (
                            l
                            for l in logs
                            if l["address"].lower() == f.MANAGER.lower()
                            and l["topics"] == [swap_v4, pool, topic(ROUTER)]
                        )
                        assert d.words(event["data"])[:2] == [r["saleOutput"], 2**256 - r["saleInput"]]
            for policy in () if atomic else ("hold", "spend"):
                assert rows[policy + ".cash"]["parent"] == rows[policy + ".physical"]["parent"]
    print("Verified nine funded exits and seven unfunded controls, signed calls, WETH, USDC, spot and gas.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path, nargs="?", default=HERE / "sales.json.gz")
    parser.add_argument("--mine", action="store_true")
    args = parser.parse_args()
    if args.mine:
        result = mine()
        verify(result)
        args.sample.write_bytes(gzip.compress(json.dumps(result, separators=(",", ":")).encode(), mtime=0))
    else:
        verify(load(args.sample))
