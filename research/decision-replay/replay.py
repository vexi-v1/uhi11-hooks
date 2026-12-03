#!/usr/bin/env python3
"""Study conditional payoffs on ETHUSDT spot paths. Requires only Python 3.9+."""
import argparse
import csv
import hashlib
import io
from collections import namedtuple
import math
import statistics
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen

ARCHIVE = 'https://data.binance.vision/data/spot/daily/klines/ETHUSDT/1m/'
TICK = 1.0001
STRIKE, CAP = TICK**200, TICK**690
FLOOR, UPPER = TICK**-840, TICK**840
FEE_SHARE = 0.265
BID_MINUTE = 90
FLOOR_FILL = 93
BPS = 10_000
Bar = namedtuple('Bar', 'open high low close')
MANIFESTS = {
    2026: '8e6610329d82691887cc1de2211491659db3eed24e6a63c7be76e573f38926d1',
    2024: '10d80d0faf882242a373cd1d78d6e2ec0d8ab3d9f40a1604bf362bb0f743502a',
}


def load_day(day, cache):
    name = f'ETHUSDT-1m-{day.isoformat()}.zip'
    file = cache / name
    checksum = cache / (name + '.CHECKSUM')
    for path in (file, checksum):
        if not path.exists():
            with urlopen(ARCHIVE + path.name, timeout=45) as response:
                path.write_bytes(response.read())
    raw = file.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if checksum.read_text().split() != [digest, name]:
        raise ValueError(f'{name}: incorrect SHA-256 or filename')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        bars = list(csv.reader(io.StringIO(z.read(name.replace('.zip', '.csv')).decode())))
    if len(bars) != 1440:
        raise ValueError(f'{name}: expected a complete UTC day')
    midnight = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())
    prices = []
    for i, row in enumerate(bars):
        units = 1_000_000 if day.year >= 2025 else 1_000
        if int(row[0]) != (midnight + i * 60) * units:
            raise ValueError(f'{name}: unexpected timestamp in row {i}')
        op, hi, lo, cl = map(float, row[1:5])
        if not (0 < lo <= min(op, cl) <= max(op, cl) <= hi and math.isfinite(hi)):
            raise ValueError(f'{name}: invalid prices in row {i}')
        prices.append(Bar(op, hi, lo, cl))
    start = prices[0].open
    return [Bar(*(price / start for price in bar)) for bar in prices], digest


def range_amounts(spot, lower, upper, liquidity):
    root = math.sqrt(max(lower, min(upper, spot)))
    return (liquidity * (1 / root - 1 / math.sqrt(upper)),
            liquidity * (root - math.sqrt(lower)))


def range_call(bars):
    # Prices are quote per base divided by the initial spot. Start with one base.
    bid_price = bars[BID_MINUTE].open
    # floor(log_TICK(price)) <= strikeTick - 50, so the next tick is excluded.
    if max(b.high for b in bars[:BID_MINUTE]) >= STRIKE or bid_price >= TICK**151:
        return None
    liquidity = 1 / (1 / math.sqrt(STRIKE) - 1 / math.sqrt(CAP))
    cap_cash = math.sqrt(STRIKE * CAP) - STRIKE
    reserve = STRIKE * 20 / BPS
    premium = (reserve + max(reserve, min(cap_cash, 4 * reserve))) / 2

    def claim_at(spot):
        x, y = range_amounts(spot, STRIKE, CAP, liquidity)
        return x, max(0., min(cap_cash, y - STRIKE * (1 - x)))

    last = bars[-1]
    earlier_cap = max(b.high for b in bars[BID_MINUTE:-1]) >= CAP or last.open >= CAP
    latched = earlier_cap or last.high >= CAP
    passive = cap_cash if latched else 0.
    terminal = cap_cash if latched else claim_at(last.close)[1]
    # Signal at 23:58 close, guarded fill at 23:59 open. A subsequent cap hit matters
    # only if the position is still live. No price after the order informs the decision.
    exercised = not earlier_cap and bars[-2].close > STRIKE and last.open > STRIKE
    managed = passive
    if exercised:
        x, cash = claim_at(last.open)
        managed = cash + x * (last.open - STRIKE)
    return {'legacy': terminal, 'passive': passive, 'managed': managed,
            'exercise': exercised, 'latched': latched, 'premium': premium,
            'live_itm_lapse': not latched and last.close > STRIKE}


def floor_range(bars):
    # Choose L so the initial balanced LP position (base at starting spot + quote) is one.
    base, quote = range_amounts(1., FLOOR, UPPER, 1.)
    liquidity = 1 / (base + quote)
    max_base, _ = range_amounts(FLOOR, FLOOR, UPPER, liquidity)
    escrow = FLOOR * max_base
    # Favorable hindsight bound on a single exercise, marked at the same removal price.
    trough = min(b.low for b in bars[FLOOR_FILL:])
    hindsight = max_base * max(0., FLOOR - trough)
    for minute in range(FLOOR_FILL + 1, len(bars)):
        spot = bars[minute].open
        if bars[minute - 1].close < FLOOR and spot < FLOOR:
            return max_base * (FLOOR - spot), hindsight, escrow
    return 0., hindsight, escrow


def summarize(year, cache, verbose):
    days = [date(year, 11, 19) + timedelta(days=i) for i in range(14)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        daily = list(pool.map(lambda d: load_day(d, cache), days))
    rows, floors, bounds = [], [], []
    manifest = hashlib.sha256()
    for day, (bars, digest) in zip(days, daily):
        manifest.update(f'{day} {digest}\n'.encode())
        call = range_call(bars)
        loss, bound, escrow = floor_range(bars)
        bounds.append(bound)
        floors.append(loss)
        if call is not None:
            rows.append(call)
        if verbose:
            values = 'auction screened out' if call is None else ' '.join(
                f'{key}={BPS*call[key]:.2f}' for key in ('legacy', 'passive', 'managed'))
            print(f'{day} {values} floor_transfer={BPS*loss:.2f} bp')
    if manifest.hexdigest() != MANIFESTS[year]:
        raise ValueError(f'{year}: archives differ from the published replay')
    print(f'{year} ({days[0]} to {days[-1]}) | {len(rows)}/{len(days)} RangeCall auctions pass the proxy screen')
    print('  SHA-256 of ordered input manifest:', manifest.hexdigest())
    if rows:
        print('  Passive cap latches:', sum(r['latched'] for r in rows),
              '| passive ITM lapses:', sum(r['live_itm_lapse'] for r in rows),
              '| managed manual exercises:', sum(r['exercise'] for r in rows))
        premium = BPS * rows[0]['premium']
        print(f'  Hypothetical half-auction quote: {premium:.2f} bp of opening base value')
        for key in ('legacy', 'passive', 'managed'):
            gross = statistics.mean(r[key] for r in rows) * BPS
            print(f'  {key:7}: gross {gross:.2f} bp | buyer net {gross-premium:+.2f} bp | seller vs plain {premium-gross:+.2f} bp')
    else:
        print('  No eligible auctions. Conditional RangeCall results are undefined.')
    loss = statistics.mean(floors)
    print(f'  FloorRange exercises: {sum(v > 0 for v in floors)}/{len(floors)} | mean gross LP protection {BPS*loss:.2f} bp of deposit')
    print(f'  Mean gross underwriter loss: {BPS*loss/escrow:.2f} bp of escrow | range fees required: {BPS*loss/FEE_SHARE:.2f} bp of deposit')
    print(f'  Escrow: {escrow:.2%} of deposit | largest single loss: {BPS*max(floors)/escrow:.2f} bp of escrow')
    print(f'  Hindsight bound: mean gross protection {BPS*statistics.mean(bounds):.2f} bp of deposit'
          f' | corresponding fees {BPS*statistics.mean(bounds)/FEE_SHARE:.2f} bp of deposit'
          f' | worst single transfer {BPS*max(bounds)/escrow:.2f} bp of escrow')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=Path.home() / '.cache' / 'uhi11-decision-replay')
    parser.add_argument('--daily', action='store_true', help='include daily payoffs in basis points')
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    for year in (2026, 2024):
        summarize(year, args.cache, args.daily)


if __name__ == '__main__':
    main()
