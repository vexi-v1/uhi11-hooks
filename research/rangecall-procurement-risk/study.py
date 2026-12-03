"""Compare exposure to late procurement cost using each offer's bid-time budget."""
import argparse
from decimal import Decimal as D
import json
from statistics import mean

from capture import FULL, HERE, QUOTES, RESEARCH, best, read

BPS = D(10000)
USDC = D(10**6)
METHODS = ("early", "wait", "capped", "right20", "right134")


def records():
    terms = QUOTES["terms"]()
    late_quotes = read(RESEARCH / "rangecall-reserve/finite/quotes.json")
    close_cost = QUOTES["reconcile"](terms, late_quotes, QUOTES["VENUES"])
    closing = {(row["date"], row["bps"]): row for row in close_cost}
    marks = {day["date"]: day for day in read(RESEARCH / "rangecall-distance/market.json")["days"]}
    gas_units = read(RESEARCH / "rangecall-fork/safe-entry-example.json")["receipts"]["safe.bid"]["gasUsed"]
    samples = read(HERE / "quotes.json")
    assert len(samples) == len(terms)
    rows = []
    for (mark, policies), sample in zip(terms, samples):
        date = mark[0]
        day = marks[date]
        for part in ("bid", "late"):
            record, state = sample[part], day[part]
            assert record["date"] == date
            assert all(record[key] == state[key] for key in ("block", "hash", "timestamp"))
        assert sample["late"]["hash"] == mark[2]
        bid = sample["bid"]["orders"]
        rest = sample["late"]["orders"]["residual"]
        original, fitted = policies
        assert original["reserveBps"] == 20 and fitted["reserveBps"] == 134
        assert sample["bid"]["block"] == original["bidBlock"]
        assert (bid["full"]["method"], bid["full"]["amount"]) == ("quoteExactOutputSingle", FULL)
        assert (bid["capped"]["method"], bid["capped"]["amount"]) == (
            "quoteExactInputSingle", original["premiumUSDC6"])
        budget, full_venue = best(bid["full"])
        entry, tiny_venue = best(bid["capped"])
        assert 0 < entry < FULL and (rest["method"], rest["amount"]) == ("quoteExactOutputSingle", FULL-entry)
        remainder, rest_venue = best(rest)
        bid_mark = D(10**12) * D(2**192) / D(day["bid"]["sqrt"])**2
        bid_gas = D(gas_units) * bid_mark / D(10**9)
        cost = {"early": budget, "wait": closing[(date, 20)]["lateSpotUSDC6"],
                "capped": original["premiumUSDC6"] + remainder}
        assert cost["wait"] == closing[(date, 134)]["lateSpotUSDC6"]
        for p in policies:
            cost[f"right{p['reserveBps']}"] = closing[(date, p["reserveBps"])]["optionTotalUSDC6"]
        rows.append(dict(date=date, openingBudgetUSDC=D(budget)/USDC, outcome=original["outcome"],
                         entryPhysicalWETH=D(entry)/10**18, bestVenues=[full_venue, tiny_venue, rest_venue],
                         premiumUSDC={p["reserveBps"]: D(p["premiumUSDC6"])/USDC for p in policies},
                         bidGasUSDC=bid_gas, bidGasBps=BPS*bid_gas/(D(budget)/USDC),
                         writerUSDC={p["reserveBps"]: p["writerVsPlainUSDC"] for p in policies},
                         costUSDC={method: D(raw)/USDC for method, raw in cost.items()},
                         overrunBps={method: BPS*D(raw-budget)/budget for method, raw in cost.items()}))
    return rows


def stats(rows, worst_count):
    result = {}
    for method in METHODS:
        by_overrun = sorted(rows, key=lambda r: r["overrunBps"][method], reverse=True)
        worst = by_overrun[:worst_count]
        result[method] = dict(mean=mean(r["overrunBps"][method] for r in rows),
                              tail=mean(r["overrunBps"][method] for r in worst),
                              dates=[r["date"] for r in worst], cost=mean(r["costUSDC"][method] for r in rows))
    return result


def score_range(a, b):
    """Return strict preference region for linear savings interpolated between a and b."""
    if a == b:
        return "all" if a > 0 else "none"
    if min(a, b) > 0:
        return "all"
    if max(a, b) <= 0:
        return "none"
    threshold = -a/(b-a)
    return f"w {'>' if b > a else '<'} {threshold:.6f}"


def print_window(name, group, worst):
    summary = stats(group, worst)
    budgets = [r["openingBudgetUSDC"] for r in group]
    print(f"{name}: {len(group)} offers; entry budgets {min(budgets):.6f}–{max(budgets):.6f}, mean {mean(budgets):.6f}")
    tiny = [r["entryPhysicalWETH"] for r in group]
    print(f"  premium-budget spot bought {min(tiny):.8f}–{max(tiny):.8f} WETH at entry")
    for method, s in summary.items():
        print(f"  {method:9} mean {s['mean']:+.6f} bp; worst {worst} {s['tail']:+.6f} bp; "
              f"cost {s['cost']:.6f} USDC; worst dates {', '.join(s['dates'])}")
    print(f"  bid gas only {mean(r['bidGasUSDC'] for r in group):.6f} USDC / "
          f"{mean(r['bidGasBps'] for r in group):.6f} bp at 1 gwei")
    for bps in (20, 134):
        right = summary[f"right{bps}"]
        writer = mean(r["writerUSDC"][bps] for r in group)
        floor = -writer / mean(budgets) * BPS
        prem = [r["premiumUSDC"][bps] for r in group]
        print(f"  {bps}bps auction premium {min(prem):.6f}–{max(prem):.6f}; matched writer {writer:+.6f} USDC; "
              f"writer surcharge floor {floor:+.6f} bp of budget")
        for other in (("wait", "early", "capped") if bps == 20 else ("wait", "early")):
            reference = summary[other]
            a, b = reference["mean"] - right["mean"], reference["tail"] - right["tail"]
            print(f"    vs {other}: buyer surcharge ceiling mean {a:+.6f}, tail {b:+.6f} bp; "
                  f"prefers actual ask {score_range(a, b)}; possible writer overlap {score_range(a-floor,b-floor)}; "
                  f"at pure tail gross overhead headroom {writer+mean(budgets)*b/BPS:+.6f} USDC")


def common_weights(groups, reserve, alternatives, surcharge):
    """Intersect strict buyer preferences over both windows for one budget-proportional surcharge."""
    low, high = D(0), D(1)
    lines = []
    for group in groups:
        scores = stats(group, 3)
        r = scores[f"right{reserve}"]
        for other in alternatives:
            a = scores[other]["mean"] - r["mean"] - surcharge
            b = scores[other]["tail"] - r["tail"] - surcharge
            lines.append((a, b))
            if b > a:
                low = max(low, -a / (b-a))
            elif b < a:
                high = min(high, -a / (b-a))
            elif a <= 0:
                return "none"
    if low >= high:
        return "none"
    left = "[" if all(a + low*(b-a) > 0 for a, b in lines) and low == 0 else "("
    right = "]" if all(a + high*(b-a) > 0 for a, b in lines) and high == 1 else ")"
    return f"{left}{low:.6f}, {high:.6f}{right}"


def print_common(groups):
    for reserve in (20, 134):
        floor = max(-mean(r["writerUSDC"][reserve] for r in group) * BPS /
                    mean(r["openingBudgetUSDC"] for r in group) for group in groups)
        controls = ["wait", "capped"] if reserve == 20 else ["wait"]
        for alternatives in (controls, controls + ["early"]):
            print(f"Both windows {reserve} bps vs {alternatives}: weight at actual asks "
                  f"{common_weights(groups, reserve, alternatives, D(0))}; weight permitting a common "
                  f"writer-recoverable surcharge strictly above {floor:+.6f} budget bps "
                  f"{common_weights(groups, reserve, alternatives, floor)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = records()
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
    else:
        for name, group, k in (("Nov 5–18 ex Nov 15", rows[:13], 3), ("Nov 19–Dec 2", rows[13:], 3),
                                ("All terms ex Nov 15", rows, 6)):
            print_window(name, group, k)
        print_common((rows[:13], rows[13:]))
