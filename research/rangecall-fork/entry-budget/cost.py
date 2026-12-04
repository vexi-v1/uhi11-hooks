"""Exact USDC/WETH cost for a single constant-liquidity v4 swap step on the filmed twin."""

from functools import cache

Q96 = 1 << 96
FEE_UNIT = 1_000_000


def ceil(n, d):
    return -(-n // d)


def exact_output(state, amount):
    sqrt = state["slot0"][0]
    fee = state["slot0"][3]
    liquidity = state["liquidity"]
    after = sqrt - ceil(amount * Q96, liquidity)
    raw = ceil(ceil(liquidity * Q96 * (sqrt - after), sqrt), after)
    return raw + ceil(raw * fee, FEE_UNIT - fee), after


def exact_input(state, budget):
    sqrt = state["slot0"][0]
    fee = state["slot0"][3]
    liquidity = state["liquidity"]
    usable = budget * (FEE_UNIT - fee) // FEE_UNIT
    after = ceil(liquidity * Q96 * sqrt, liquidity * Q96 + usable * sqrt)
    return liquidity * (sqrt - after) // Q96


def allocation(entry, close, target, budget):
    full_cost = exact_output(entry, target)[0]
    units = target if budget >= full_cost else exact_input(entry, budget)
    first = exact_output(entry, units)[0]
    last = exact_output(close, target - units)[0]
    assert 0 <= units <= target and first <= budget
    return first, units, last


def earliest(entry, close, target, limit):
    """Find the first strictly cheaper raw budget; skip intervals using a rigorous lower cost bound."""

    @cache
    def legs(b):
        return allocation(entry, close, target, b)

    checked = 0

    def search(left, right):
        nonlocal checked
        checked += 1
        # Early cost is nondecreasing; remaining quantity and late cost are nonincreasing.
        if legs(left)[0] + legs(right)[2] >= limit:
            return None
        if left == right:
            return left
        mid = (left + right) // 2
        first = search(left, mid)
        return first if first is not None else search(mid + 1, right)

    value = search(0, exact_output(entry, target)[0])
    return {"firstStrictlyCheaperBudgetRaw": value, "intervalsChecked": checked, "earlierBudgetCount": value}
