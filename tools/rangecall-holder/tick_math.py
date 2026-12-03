"""v4 TickMath Q96 boundaries and the inverse of the rounded RangeCall strike."""

from functools import cache


def ceiling(a, b):
    return (a + b - 1) // b


# The twenty Q128 multipliers and rounding order from v4-core TickMath.getSqrtPriceAtTick.
MULTIPLIERS = (
    0xFFFCB933BD6FAD37AA2D162D1A594001,
    0xFFF97272373D413259A46990580E213A,
    0xFFF2E50F5F656932EF12357CF3C7FDCC,
    0xFFE5CACA7E10E4E61C3624EAA0941CD0,
    0xFFCB9843D60F6159C9DB58835C926644,
    0xFF973B41FA98C081472E6896DFB254C0,
    0xFF2EA16466C96A3843EC78B326B52861,
    0xFE5DEE046A99A2A811C461F1969C3053,
    0xFCBE86C7900A88AEDCFFC83B479AA3A4,
    0xF987A7253AC413176F2B074CF7815E54,
    0xF3392B0822B70005940C7A398E4B70F3,
    0xE7159475A2C29B7443B29C7FA6E889D9,
    0xD097F3BDFD2022B8845AD8F792AA5825,
    0xA9F746462D870FDF8A65DC1F90E061E5,
    0x70D869A156D2A1B890BB3DF62BAF32F7,
    0x31BE135F97D08FD981231505542FCFA6,
    0x9AA508B5B7A84E1C677DE54F3E99BC9,
    0x5D6AF8DEDB81196699C329225EE604,
    0x2216E584F5FA1EA926041BEDFE98,
    0x48A170391F7DC42444E8FA2,
)


@cache
def sqrt_tick(tick):
    price = 1 << 128
    for i, factor in enumerate(MULTIPLIERS):
        if abs(tick) & (1 << i):
            price = price * factor >> 128
    if tick > 0:
        price = (2**256 - 1) // price
    return ceiling(price, 2**32)


def inventory_size(inventory, max_gross, receipt, base_is_zero):
    # RangeCallMath.strikeQuote rounds up twice. Inverting each ceiling in reverse
    # order gives the largest BASE quantity with gross strike <= max_gross.
    tick = receipt[2 if base_is_zero else 3]
    tick = tick - (1 << 256) if tick >= 1 << 255 else tick
    if not -887272 <= tick <= 887272:
        raise ValueError("Invalid strike tick in RangeCall receipt")
    sqrt, q96 = sqrt_tick(tick), 1 << 96
    numerator, denominator = (sqrt, q96) if base_is_zero else (q96, sqrt)
    return min(inventory, (1 << 128) - 1, (max_gross * denominator // numerator) * denominator // numerator)
