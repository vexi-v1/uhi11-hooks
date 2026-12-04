"""Independent integer math for the verifier (no import from the builder's scripts).

sqrt_at_tick: Uniswap TickMath.getSqrtPriceAtTick, re-implemented from the published constants.
strike_quote / cap_quote: the RangeCallMath formulas of docs/rangecall/SPEC.md (strike rounded up, cap rounded down).
"""
Q96 = 2**96
_C = [0xfffcb933bd6fad37aa2d162d1a594001, 0xfff97272373d413259a46990580e213a, 0xfff2e50f5f656932ef12357cf3c7fdcc,
      0xffe5caca7e10e4e61c3624eaa0941cd0, 0xffcb9843d60f6159c9db58835c926644, 0xff973b41fa98c081472e6896dfb254c0,
      0xff2ea16466c96a3843ec78b326b52861, 0xfe5dee046a99a2a811c461f1969c3053, 0xfcbe86c7900a88aedcffc83b479aa3a4,
      0xf987a7253ac413176f2b074cf7815e54, 0xf3392b0822b70005940c7a398e4b70f3, 0xe7159475a2c29b7443b29c7fa6e889d9,
      0xd097f3bdfd2022b8845ad8f792aa5825, 0xa9f746462d870fdf8a65dc1f90e061e5, 0x70d869a156d2a1b890bb3df62baf32f7,
      0x31be135f97d08fd981231505542fcfa6, 0x9aa508b5b7a84e1c677de54f3e99bc9, 0x5d6af8dedb81196699c329225ee604,
      0x2216e584f5fa1ea926041bedfe98, 0x48a170391f7dc42444e8fa2]


def sqrt_at_tick(tick):
    a = abs(tick)
    assert a <= 887272
    price = _C[0] if a & 1 else 1 << 128
    for i in range(1, 20):
        if a & (1 << i):
            price = (price * _C[i]) >> 128
    if tick > 0:
        price = (2**256 - 1) // price
    return (price >> 32) + (1 if price % (1 << 32) else 0)


def div_up(a, b):
    return -(-a // b)


def strike_quote(n, sL, sU, base0):
    if base0:
        return div_up(div_up(n * sL, Q96) * sL, Q96)
    return div_up(div_up(n * Q96, sU) * Q96, sU)


def cap_quote(b, sL, sU, base0):
    if base0:
        return (b * sL // Q96) * (sU - sL) // Q96
    return ((b * Q96 // sU) * Q96 // sL) * (sU - sL) // sU


def value_at(sP, n, base0):
    if base0:
        return (n * sP // Q96) * sP // Q96
    return (n * Q96 // sP) * Q96 // sP


def auction_price(notional, cap, reserve_bps, mult, a0, a1, t):
    reserve = div_up(notional * reserve_bps, 10_000)
    m = mult * reserve
    start = cap if cap < m else m
    if start < reserve:
        start = reserve
    return start - (start - reserve) * (t - a0) // (a1 - a0)
