"""Verify the first preselected Stryke call against its Arbitrum receipt and the full daily option-open set."""

from collections import Counter
import json
from pathlib import Path

from probe import MARKET, DEPLOY, EVENT, sig

HERE = Path(__file__).resolve().parent
WETH = "0x82af49447d8a07e3bd95bd0d56f35241523fbab1"
MANAGER = "0xe4ba6740af4c666325d49b3112e4758371386adc"
ZERO = "0x" + "00" * 20
FEE = "0x5674ce0dbb2b5973ab768fb40938524da927a459"


def words(text):
    return [int(text[i : i + 64], 16) for i in range(2, len(text), 64)]


def address(value):
    return f"0x{value:040x}"


def observed():
    events_record = json.loads((HERE / "observations.json").read_text())
    events = events_record["events"]
    deploy = events_record["deployment"]
    assert (
        deploy["transactionHash"] == DEPLOY
        and deploy["contractAddress"].lower() == MARKET
        and int(deploy["status"], 16) == 1
    )
    h = events_record["headers"]
    first, last = int(h["first"]["number"], 16), int(h["last"]["number"], 16)
    assert int(h["before"]["number"], 16) + 1 == first and int(h["after"]["number"], 16) - 1 == last
    assert int(h["before"]["timestamp"], 16) < 1719792000 <= int(h["first"]["timestamp"], 16)
    assert int(h["last"]["timestamp"], 16) < 1719878400 <= int(h["after"]["timestamp"], 16)
    keys = [(e["block"], e["index"]) for e in events]
    assert keys == sorted(set(keys)) and all(first <= e["block"] <= last for e in events)
    chosen = next(e for e in events if e["call"] and int(e["premium"]) > 0)
    assert chosen == events_record["chosen"]
    r = json.loads((HERE / "receipt.json").read_text())
    assert (
        r["transactionHash"] == chosen["tx"]
        and r["blockHash"] == chosen["blockHash"]
        and int(r["blockNumber"], 16) == chosen["block"]
    )
    assert int(r["status"], 16) == 1 and all(
        l["blockHash"] == r["blockHash"] and l["transactionHash"] == r["transactionHash"] and not l["removed"]
        for l in r["logs"]
    )
    # Cache hashes to keep the whole verifier offline and fast.
    topics = {
        name: sig(name)
        for name in [
            EVENT,
            "Transfer(address,address,uint256)",
            "Burn(address,int24,int24,uint128,uint256,uint256)",
            "Mint(address,address,int24,int24,uint128,uint256,uint256)",
            "LogUsePosition(uint256,uint128)",
            "LogDonation(uint256,uint128)",
            "LogUsePosition(address,uint256)",
            "LogDonation(address,uint256)",
        ]
    }
    log = lambda s: [l for l in r["logs"] if l["topics"][0] == topics[s]]
    market_logs = [l for l in r["logs"] if l["address"].lower() == MARKET]
    assert [l["topics"][0] for l in market_logs] == [
        topics["Transfer(address,address,uint256)"],
        topics[EVENT],
        topics["Transfer(address,address,uint256)"],
    ]
    origin = r["from"].lower()
    router = r["to"].lower()
    assert chosen["buyer"] == router
    [mint] = [l for l in log(EVENT) if l["address"].lower() == MARKET]
    assert int(mint["logIndex"], 16) == chosen["index"]
    buyer, token_id, is_call, premium, withdrawn, fee = words(mint["data"])
    assert [address(buyer), token_id, is_call, premium, withdrawn, fee] == [
        router,
        chosen["tokenId"],
        1,
        int(chosen["premium"]),
        int(chosen["withdrawn"]),
        int(chosen["protocolFee"]),
    ]
    transfers = log("Transfer(address,address,uint256)")
    cash = Counter()
    for l in transfers:
        if l["address"].lower() == WETH:
            sender, to = [address(int(i, 16)) for i in l["topics"][1:]]
            cash[sender, to] += words(l["data"])[0]
    assert cash[origin, router] - cash[router, origin] == fee + premium
    assert cash[router, MARKET] == premium and cash[router, FEE] == fee
    minted_nft = [
        (address(int(l["topics"][1], 16)), address(int(l["topics"][2], 16)), int(l["topics"][3], 16))
        for l in transfers
        if l["address"].lower() == MARKET
    ]
    assert minted_nft == [(ZERO, router, token_id), (router, origin, token_id)]
    use = log("LogUsePosition(uint256,uint128)")
    donate = log("LogDonation(uint256,uint128)")
    positions = lambda seq: {(l["address"].lower(), words(l["data"])[0]): words(l["data"])[1] for l in seq}
    used, received = positions(use), positions(donate)
    assert (
        len(used) == len(use)
        and len(received) == len(donate)
        and used.keys() == received.keys()
        and all(v > 0 for v in [*used.values(), *received.values()])
    )
    keys_by_burn = []
    donated_in_weth = 0
    burns = log("Burn(address,int24,int24,uint128,uint256,uint256)")
    adds = log("Mint(address,address,int24,int24,uint128,uint256,uint256)")
    assert len(burns) == len(adds) == len(used)
    assert max(int(l["logIndex"], 16) for l in burns) < min(int(l["logIndex"], 16) for l in adds)

    def owner_ticks(l):
        return (l["address"].lower(), *[int(t, 16) for t in l["topics"][1:]])

    lp_principal = 0
    for burn, add, u, d in zip(burns, adds, use, donate):
        pool, owner, lo, hi = owner_ticks(burn)
        assert (pool, owner, lo, hi) == owner_ticks(add) and address(owner) == u["address"].lower() == d[
            "address"
        ].lower()
        lb, amount0, amount1 = words(burn["data"])
        _, lm, premium0, premium1 = words(add["data"])
        key0, used_liq = words(u["data"])
        key1, donated_liq = words(d["data"])
        assert (
            key0 == key1
            and (lb, lm) == (used_liq, donated_liq)
            and amount0 > 0
            and premium0 > 0
            and (amount1, premium1) == (0, 0)
        )
        keys_by_burn.append(
            dict(
                handler=address(owner),
                pool=pool,
                positionKey=str(key0),
                withdrawnWETHwei=str(amount0),
                donatedWETHwei=str(premium0),
                liquidityUsed=str(lb),
                liquidityAdded=str(lm),
            )
        )
        lp_principal += amount0
        donated_in_weth += premium0
    assert (
        lp_principal == withdrawn == cash[MANAGER, MARKET]
        and donated_in_weth == sum(cash[MANAGER, p] for p in {i["pool"] for i in keys_by_burn}) <= premium
    )
    for name, ls in [("LogUsePosition(address,uint256)", use), ("LogDonation(address,uint256)", donate)]:
        assert [(l["address"].lower(), *words(l["data"])) for l in log(name)] == [
            (MANAGER, int(l["address"], 16), words(l["data"])[1]) for l in ls
        ]
    summary = {}
    for category, rows in [
        ("call", [e for e in events if e["call"]]),
        ("put", [e for e in events if not e["call"]]),
        ("all", events),
    ]:
        summary[category] = dict(
            mints=len(rows),
            transactions=len({e["tx"] for e in rows}),
            immediateBuyers=len({e["buyer"] for e in rows}),
            positivePremia=sum(int(e["premium"]) > 0 for e in rows),
        )
        if category != "all":
            summary[category].update(
                premiaRaw=str(sum(int(e["premium"]) for e in rows)),
                withdrawnRaw=str(sum(int(e["withdrawn"]) for e in rows)),
            )
    return dict(
        chainId=42161,
        market=MARKET,
        firstBlock=first,
        lastBlock=last,
        rangeBlocks=last - first + 1,
        counts=summary,
        option=chosen,
        transactionSigner=origin,
        recipientAtTransactionEnd=origin,
        router=router,
        upfrontWETHwei=str(premium),
        protocolFeeWETHwei=str(fee),
        netWalletCostWETHwei=str(fee + premium),
        totalPrincipalWETHwei=str(lp_principal),
        remintedWETHwei=str(donated_in_weth),
        premiumLessActualPoolMintsWei=str(premium - donated_in_weth),
        positions=keys_by_burn,
    )


if __name__ == "__main__":
    print(json.dumps(observed(), indent=2))
