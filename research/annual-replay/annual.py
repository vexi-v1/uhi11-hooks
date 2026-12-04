#!/usr/bin/env python3
"""Replay the fixed 2025 ETHUSDT challenge using the existing hook payoff models."""
import argparse
import calendar
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timedelta, timezone
import hashlib
import runpy
import io
import math
from pathlib import Path
from statistics import mean, median
import tempfile
from types import SimpleNamespace
from urllib.request import urlopen
import zipfile

HERE = Path(__file__).resolve().parent
URL = 'https://data.binance.vision/data/spot/monthly/klines/ETHUSDT/1m/'
YEAR = 2025
BPS = 10000


def load_model():
    source = HERE.parent / 'decision-replay' / 'replay.py'
    return SimpleNamespace(**runpy.run_path(str(source)))


def verified_archive(item, cache):
    filename, expected = item
    file = cache / filename
    if not file.is_file():
        with urlopen(URL + filename, timeout=90) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f'Download failed checksum: {filename}')
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
            tmp.write(data)
        Path(tmp.name).replace(file)
    if hashlib.sha256(file.read_bytes()).hexdigest() != expected:
        raise ValueError(f'Cached archive failed checksum: {filename}')
    return file


def month_rows(file, month, model):
    start = datetime(YEAR, month, 1, tzinfo=timezone.utc)
    first_us = int(start.timestamp()) * 1000000
    expected_minutes = 1440 * calendar.monthrange(YEAR, month)[1]
    out, bars = [], []
    seen = 0
    with zipfile.ZipFile(file) as archive:
        with archive.open(file.stem + '.csv') as zipped, io.TextIOWrapper(zipped, encoding='ascii') as stream:
            for i, row in enumerate(csv.reader(stream)):
                expected = first_us + i * 60_000_000
                if int(row[0]) != expected or int(row[6]) != expected + 59_999_999:
                    raise ValueError(f'Timestamp mismatch in {file.name}, minute {i}')
                op, hi, lo, close = map(float, row[1:5])
                if not (0 < lo <= min(op, close) <= max(op, close) <= hi and math.isfinite(hi)):
                    raise ValueError(f'Invalid prices in {file.name}, minute {i}')
                if not bars:
                    opening = op
                bars.append(model.Bar(op / opening, hi / opening, lo / opening, close / opening))
                seen += 1
                if len(bars) == 1440:
                    day = start.date() + timedelta(days=i // 1440)
                    out.append((day, model.range_call(bars), model.floor_range(bars)))
                    bars = []
    if seen != expected_minutes or bars:
        raise ValueError(f'Incomplete coverage in {file.name}: {seen} minutes')
    return out


def fixed(value):
    return f'{value:.2f}'


def ratio(count, total):
    return f'{count}/{total} ({100 * count / total:.1f}%)'


def summary(rows):
    calls = [c for _, c, _ in rows if c is not None]
    premiums = {c['premium'] for c in calls}
    if len(premiums) != 1:
        raise ValueError('Expected the same curve and midpoint premium across all eligible terms')
    ask = premiums.pop() * BPS
    managed = [c['managed'] * BPS for c in calls]
    passive = [c['passive'] * BPS for c in calls]
    holder_net = [v - ask for v in managed]
    transfers = [floor[0] * BPS for _, _, floor in rows]
    bounds = [floor[1] * BPS for _, _, floor in rows]
    exercises = [v for v in transfers if v > 0]
    escrow = rows[0][2][2]
    return dict(
        offered=len(rows), eligible=len(calls), ask=ask, passive=mean(passive), managed=mean(managed),
        passive_wins=sum(v > ask for v in passive), managed_wins=sum(v > 0 for v in holder_net),
        median_buyer=median(holder_net), worst_buyer=min(holder_net),
        median_writer=median(-v for v in holder_net), worst_writer=-max(holder_net),
        latches=sum(c['latched'] for c in calls), manual=sum(c['exercise'] for c in calls),
        frequency=len(exercises), loss=mean(transfers), conditional_median=median(exercises) if exercises else None,
        worst=max(transfers), worst_pct=max(transfers) / escrow / 100,
        bound=mean(bounds), worst_bound_pct=max(bounds) / escrow / 100, escrow=escrow,
    )


def print_table(headers, data):
    print('| ' + ' | '.join(headers) + ' |')
    print('| ' + ' | '.join('---' for _ in headers) + ' |')
    for values in data:
        print('| ' + ' | '.join(map(str, values)) + ' |')
    print()


def report(samples, model):
    print('RangeCall buyer outcomes (bp of opening base value; wins require gross payoff above the ask)\n')
    print_table(['Period', 'Eligible/offered', 'Passive gross', 'Scheduled gross', 'Passive net',
                 'Scheduled net', 'Passive wins', 'Scheduled wins'],
                ([label, f"{s['eligible']}/{s['offered']}", fixed(s['passive']), fixed(s['managed']),
                  fixed(s['passive'] - s['ask']), fixed(s['managed'] - s['ask']),
                  ratio(s['passive_wins'], s['eligible']), ratio(s['managed_wins'], s['eligible'])]
                 for label, s in samples))
    print('RangeCall distribution (scheduled policy, bp of opening base value)\n')
    print_table(['Period', 'Unattended latches', 'Scheduled manual exercises', 'Median holder net',
                 'Worst holder net', 'Median seller vs plain', 'Worst seller vs plain'],
                ([label, s['latches'], s['manual'], fixed(s['median_buyer']), fixed(s['worst_buyer']),
                  fixed(s['median_writer']), fixed(s['worst_writer'])] for label, s in samples))
    print('FloorRange first-below-close policy (bp of opening LP deposit unless stated)\n')
    print_table(['Period', 'Exercises/funded', 'Mean transfer', 'Median if exercised', 'Worst if exercised',
                 'Worst / initial escrow', 'Mean fees required'],
                ([label,ratio(s['frequency'], s['offered']), fixed(s['loss']),
                  fixed(s['conditional_median']) if s['frequency'] else '—',
                  fixed(s['worst']) if s['frequency'] else '—',f"{s['worst_pct']:.3f}%",
                  fixed(s['loss']/model.FEE_SHARE)] for label, s in samples))
    print('FloorRange oracle hindsight bound (same units; hindsight choices are unavailable to a holder)\n')
    print_table(['Period', 'Mean bound', 'Gross fees at the bound', 'Worst bound / initial escrow'],
                ([label, fixed(s['bound']), fixed(s['bound']/model.FEE_SHARE),f"{s['worst_bound_pct']:.3f}%"]
                 for label, s in samples))


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--cache', type=Path, default=Path.home() / '.cache' / 'uhi11-annual-replay')
    cache = args.parse_args().cache
    cache.mkdir(parents=True, exist_ok=True)
    checks = {name: digest for digest, name in
              (line.split() for line in (HERE / 'SHA256SUMS').read_text().splitlines())}
    months = [f'ETHUSDT-1m-{YEAR}-{month:02d}.zip' for month in range(1, 13)]
    if set(checks) != set(months):
        raise ValueError('Expected all twelve monthly digests')
    model = load_model()
    with ThreadPoolExecutor(max_workers=4) as pool:
        archives = list(pool.map(lambda filename: verified_archive((filename, checks[filename]), cache), months))
    rows = [row for month, file in enumerate(archives, 1) for row in month_rows(file, month, model)]
    expected_dates = [date(YEAR, 1, 1) + timedelta(days=i) for i in range(365)]
    if [day for day, _, _ in rows] != expected_dates:
        raise ValueError('Calendar coverage mismatch')
    samples = [(f'Q{quarter}', summary([r for r in rows if (r[0].month - 1) // 3 + 1 == quarter]))
               for quarter in range(1, 5)]
    samples.append(('2025', summary(rows)))
    print(f"Coverage: {len(rows)} UTC days, {len(rows)*1440:,} one-minute bars. "
          f"Assumed ask: {samples[-1][1]['ask']:.8f} bp. Initial escrow: {samples[-1][1]['escrow']:.6%}.\n")
    report(samples, model)


if __name__ == '__main__':
    main()
