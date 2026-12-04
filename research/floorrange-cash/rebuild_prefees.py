#!/usr/bin/env python3
"""Rebuild the 28 pre-funding range fee observations from the original pinned v4 event cohorts."""

import argparse
import json
import runpy
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, default=HERE.parents[1])
    p.add_argument(
        "--cache", type=Path, default=Path.home() / ".cache/uhi11-v4-term-replay"
    )
    p.add_argument("--holdout-cache", type=Path)
    p.add_argument(
        "--rpc",
        help="archive-capable Ethereum RPC, if the original event cache is unavailable",
    )
    args = p.parse_args()
    original = args.repo / "research/v4-term-replay"
    historical = runpy.run_path(str(original / "replay.py"))
    pinned = json.loads((HERE / "pinned-missing-reads.json").read_text())
    extra = {
        (r["height"], r["selector"]): r for r in pinned if r["canonicalHashConfirmed"]
    }

    class Archive(historical["Chain"]):
        def rpc(self, method, params):
            name = (
                sha256(
                    json.dumps([method, params], sort_keys=True).encode()
                ).hexdigest()
                + ".json"
            )
            for directory in [self.cache, args.cache, args.holdout_cache or args.cache]:
                path = directory / name
                if path.exists():
                    return json.loads(path.read_text())
            if method == "eth_call":
                call, block = params
                record = extra.get((int(block, 16), call["data"][:10]))
                if (
                    record
                    and call["to"] == historical["STATE"]
                    and call["data"][10:] == historical["POOL"][2:]
                    and self.block(int(block, 16))[1] == record["hash"]
                ):
                    return record["result"]
            if not args.rpc:
                raise ValueError(
                    f"{method} {params} absent from cache. Supply an archive with --rpc."
                )
            return super().rpc(method, params)

    def observation(chain, term, events):
        opening, funded, exit_block = (term[k] for k in ("opening", "funded", "exit"))
        lo, hi = term["range"]
        sqrt, tick, _, fee = chain.view("0xc815641c", opening)
        assert fee == 500 and (lo, hi) == (tick // 10 * 10 - 840, tick // 10 * 10 + 840)
        low, high, crossings, coarse, swaps, zero_swaps, donations = historical[
            "fee_bounds"
        ](chain, events, opening, funded, lo, hi)
        zero, donated = historical["liquidity_and_donations"](
            chain, events, opening, funded, lo, hi
        )
        assert not (
            crossings or coarse or zero_swaps or donations or zero or any(donated)
        )
        q96 = historical["Q96"]
        q128 = historical["Q128"]
        tick_unit = historical["TICK"]
        sp = Decimal(sqrt) / q96
        sl, sh = (tick_unit ** (Decimal(t) / 2) for t in (lo, hi))
        deposit = 1 / sp - 1 / sh + (sp - sl) / sp**2
        mark = (q96 / Decimal(chain.view("0xc815641c", exit_block)[0])) ** 2

        def fee_bp(g):
            return float((g[0] + g[1] * mark) * 10000 / (q128 * deposit))

        def depth(h):
            return float(Decimal(chain.view("0xfa6793d5", h)[0]) * deposit / 10**6)

        assert abs(depth(funded) - term["active_liquidity_equivalent_usdc"]) < 1e-8
        return {
            "day": term["day"],
            "openBlock": opening,
            "fundingBeforeBlock": funded,
            "exitBlock": exit_block,
            "openingDepthUSDC": depth(opening),
            "fundingDepthUSDC": depth(funded),
            "preFeeLowBp": fee_bp(low),
            "preFeeHighBp": fee_bp(high),
            "feeGrowthLowX128": [str(v) for v in low],
            "feeGrowthHighX128": [str(v) for v in high],
            "crossingBlocks": crossings,
            "coarseBlocks": coarse,
            "swaps": swaps,
            "donations": donations,
        }

    early = json.loads((args.repo / "research/v4-holdout/results.json").read_text())
    late = json.loads((original / "results.json").read_text())
    output = []
    for terms, digest, cache in [
        (
            [r["floor"] for r in early["daily"]],
            early["eventDigest"],
            args.holdout_cache or args.cache,
        ),
        (late["daily"], late["event_digest"], args.cache),
    ]:
        chain = Archive(args.rpc, cache)
        events, found = historical["gather"](
            chain, [t["opening"] for t in terms] + [terms[-1]["terminal"]]
        )
        assert found == digest
        output.extend(observation(chain, term, events) for term in terms)
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
