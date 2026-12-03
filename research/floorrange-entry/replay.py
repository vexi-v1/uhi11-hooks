#!/usr/bin/env python3
"""Reprice two fixed FloorRange entry limits on the original 28 offered terms."""

import argparse
import json
import math
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
STUDIES = HERE.parent
ORIGINAL = STUDIES / 'v4-term-replay'
sys.dont_write_bytecode = True
sys.path.insert(0, str(ORIGINAL))
from price_gas import transaction_cost
from replay import Chain, SHARE, SWAP, TICK, fee, gather

SIZE_USDC = 1_000
Q96 = 1 << 96
POLICIES = ('all', 'floor', 'opening')


def load(path):
    return json.loads(path.read_text())


def quote_per_base(sqrt):
    # FloorMath's raw quote-per-base for WETH as currency1.
    return (1 << 288) // int(sqrt) // int(sqrt)


def verify_chain(chain, rows, marks, digest):
    events, checked_digest = gather(chain, [rows[0]['opening'], rows[-1]['terminal']])
    if checked_digest != digest:
        raise ValueError('Pool event digest differs from the original study')
    for r in rows:
        mark = marks[r['day']]
        h = r['funded'] + 1
        opening, before, at = (chain.view('0xc815641c', b)[0] for b in (r['opening'], h - 1, h))
        swaps = [data[2] for topic, data in events[h] if topic == SWAP]
        if (str(opening) != mark['openingSqrt'] or str(at) != mark['fundingSqrt']
                or str(before) != mark.get('beforeSwapSqrt', mark['fundingSqrt'])
                or swaps != ([at] if 'beforeSwapSqrt' in mark else [])):
            raise ValueError(f"Funding-block states or swaps differ on {r['day']}")


def observe(r, gas, marks, measured, rejected_gas):
    day = r['day']
    if (day != gas['day'] or r['trigger'] != gas['exercised']
            or r['funded'] + 1 != gas['funding']['height'] or r['exit'] + 1 != gas['settlement']['height']):
        raise ValueError(f'Market and gas rows disagree on {day}')
    m = marks[day]
    opening, at = (quote_per_base(m[key]) for key in ('openingSqrt', 'fundingSqrt'))
    before = quote_per_base(m.get('beforeSwapSqrt', m['fundingSqrt']))
    floor_price = int(m['floorX96'])
    # The recorded raw floor was evaluated with the pinned v4 TickMath and FloorMath.
    # The real-valued tick formula independently agrees at Q96 quote precision for these 28 ticks.
    if floor_price != int(Decimal(Q96) / TICK ** r['range'][1]):
        raise ValueError(f'Floor mismatch on {day}')
    limits = {'all': 0, 'floor': floor_price, 'opening': opening}
    fills = {policy: at >= limit for policy, limit in limits.items()}
    if any((before >= limit) != fills[policy] for policy, limit in limits.items()):
        raise ValueError(f'Inclusion ordering changes the modeled acceptance on {day}')
    for value, usd in [(opening, r['marked_eth_open']), (at, gas['funding']['eth_usdc'])]:
        if not math.isclose(value * 1e12 / Q96, usd, rel_tol=1e-14):
            raise ValueError(f'Slot0 mark disagrees with upstream pool price on {day}')
    depth = r['active_liquidity_equivalent_usdc']
    dollars_per_bp = SIZE_USDC / 10_000
    diluted_fee = [r[key] * dollars_per_bp * float(SHARE) * depth / (depth + SIZE_USDC)
                   for key in ('fees_low_bp', 'fees_high_bp')]
    path = 'full_exercise' if r['trigger'] else 'no_exercise'

    def price(label, units):
        return transaction_cost(gas[label], units, 'block-median')

    return {
        'day': day, 'fills': fills, 'exerciseIfFunded': r['trigger'],
        'writerFeeUSDC': diluted_fee, 'grossLPProtectionUSDC': r['protection_bp'] * dollars_per_bp,
        'carryUSDC': r['carry_bp'] * dollars_per_bp,
        'fundAndCloseGasUSDC': price('funding', measured['guarded_funding']['gas_used'])
            + price('settlement', measured['closes'][path]['combined']['gas_used']),
        'declinedTransactionGasIfSentUSDC': price('funding', rejected_gas),
        'standingApprovalUSDC': price('approval', measured['approval']['gas_used'])
            if day in ('2026-11-05', '2026-11-19') else 0.0,
    }


def summarize(rows, policy):
    fills = [r for r in rows if r['fills'][policy]]
    skipped = [r for r in rows if not r['fills'][policy]]
    fee_bounds = [sum(r['writerFeeUSDC'][i] for r in fills) for i in (0, 1)]
    benefit = sum(r['grossLPProtectionUSDC'] for r in fills)
    carry = sum(r['carryUSDC'] for r in fills)
    gas = sum(r['fundAndCloseGasUSDC'] for r in fills) + sum(r['standingApprovalUSDC'] for r in rows)

    def means(n):
        return {'writerNet': [(f - benefit - carry - gas) / n for f in fee_bounds],
                'lpVsPlain': [(benefit - f) / n for f in reversed(fee_bounds)],
                'writerFee': [f / n for f in fee_bounds], 'grossLPProtection': benefit / n,
                'carry': carry / n, 'writerGas': gas / n}

    return {'offered': len(rows), 'filled': len(fills), 'declined': len(skipped),
            'paidExerciseDates': [r['day'] for r in fills if r['exerciseIfFunded']],
            'skippedExerciseDates': [r['day'] for r in skipped if r['exerciseIfFunded']],
            'declinesWithNetLPBenefitFromCoverage': [r['day'] for r in skipped
                if r['grossLPProtectionUSDC'] > r['writerFeeUSDC'][1]],
            'declinesWithNetLPLossFromCoverage': [r['day'] for r in skipped
                if r['grossLPProtectionUSDC'] < r['writerFeeUSDC'][0]],
            'extraGasPerOfferIfEveryDeclineIsSent': sum(r['declinedTransactionGasIfSentUSDC'] for r in skipped) / len(rows),
            'perOfferUSDC': means(len(rows)), 'perFillUSDC': means(len(fills))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='include individual decisions and the cost breakdown')
    parser.add_argument('--verify-chain', action='store_true', help='verify compact marks and swap ordering using pinned archive inputs')
    parser.add_argument('--rpc', default=fee['RPC'])
    default_cache = Path.home() / '.cache/uhi11-v4-term-replay'
    parser.add_argument('--original-cache', type=Path, default=default_cache)
    parser.add_argument('--holdout-cache', type=Path, default=default_cache)
    args = parser.parse_args()
    holdout = load(STUDIES / 'v4-holdout/results.json')
    original = load(ORIGINAL / 'results.json')
    markers = load(HERE / 'marks.json')
    measured = load(ORIGINAL / 'atomic-writer-gas.json')
    daily = []
    summary = {}
    groups = [
        ('Nov 5–18', [r['floor'] for r in holdout['daily']], [r['writerRates'] for r in holdout['daily']],
         args.holdout_cache, holdout['eventDigest']),
        ('Nov 19–Dec 2', original['daily'], load(ORIGINAL / 'gas-marks.json')['daily'],
         args.original_cache, original['event_digest']),
    ]
    for label, rows, rates, cache, digest in groups:
        if len(rows) != 14 or len(rates) != 14:
            raise ValueError('Each published window must have 14 offers')
        if args.verify_chain:
            verify_chain(Chain(args.rpc, cache), rows, markers['daily'], digest)
        terms = [observe(r, g, markers['daily'], measured, markers['rejectedFundingReceipt']['gasUsed'])
                 for r, g in zip(rows, rates)]
        daily.extend(terms)
        summary[label] = {p: summarize(terms, p) for p in POLICIES}
    expected = [str(date(2026, 11, 5) + timedelta(days=i)) for i in range(28)]
    if [r['day'] for r in daily] != expected or sorted(markers['daily']) != expected:
        raise ValueError('Study must cover all 28 original offers in order')
    summary['All 28'] = {p: summarize(daily, p) for p in POLICIES}
    if args.json:
        print(json.dumps({'sizeUSDC': SIZE_USDC, 'summary': summary, 'daily': daily}, indent=2))
        return
    print('USDC, writer after costs, LP relative to matched plain before LP expenses')
    for label, policies in summary.items():
        for policy, record in policies.items():
            print(f"{label:14} {policy:7} {record['filled']:2}/{record['offered']:2} filled")
            for k in ('perOfferUSDC', 'perFillUSDC'):
                w, lp = record[k]['writerNet'], record[k]['lpVsPlain']
                print(f'  {k:12} writer {w[0]:+.5f} .. {w[1]:+.5f} | LP {lp[0]:+.5f} .. {lp[1]:+.5f}')


if __name__ == '__main__':
    main()
