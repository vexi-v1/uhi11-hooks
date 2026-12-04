#!/usr/bin/env python3
"""Read the last completed UTC day chosen for the 2026-12-03 study. Standard library only."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from datetime import datetime, timezone
from decimal import Decimal as D, getcontext
from urllib.request import Request, urlopen

getcontext().prec = 75
MANAGER = '0x000000000004444c5dc75cb358380d2e3de08a90'
STATE_VIEW = '0x7ffe42c4a5deea5b0fec41c94c136cf115597227'
# keccak256(abi.encode(USDC, WETH, uint24(500), int24(10), address(0)))
POOL = '0x4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7'
SWAP = '0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f'
DONATE = '0x29ef05caaff9404b7cb6d1c0e9bbae9eaa7ab2541feba1a9c4248594c08156cb'
MODIFY = '0xf208f4912782fd25c7f114ca3723a2d5dd6f3bcc3ac8db5af63baa85f711d5ec'
SWAP_DIGEST = '9dddbfcd289baf6e389339fdfe92ef1a212e1d20734e4b78b09a95006ac1af86'
Q96, Q128 = D(2)**96, D(2)**128
SHARE = D('0.265')
RPC = 'https://gateway.tenderly.co/public/mainnet'
# Last canonical block before each UTC boundary on 2026-12-02 (or the following midnight).
BOUNDARIES = [
    ('open', 26538707, '0xbc17e6f6135b707b5d4cd96288ddcaf353393c008be364e0017979e5d8f051a8'),
    ('funded', 26539169, '0x986ca0436ccae70d7392f2152b1eaacfe79633b7f2f92a8038e529579e9b9133'),
    ('terminal', 26545881, '0xebd758f30972acbac259ecd93c7008e23fd626cb34be55f6e5607c2a9ba5d6d1'),
]


def rpc(method, params):
    data = json.dumps({'jsonrpc':'2.0', 'id':1, 'method':method, 'params':params}).encode()
    req = Request(RPC, data=data, headers={'Content-Type':'application/json'})
    with urlopen(req, timeout=30) as response:
        result = json.load(response)
    if 'error' in result:
        raise RuntimeError(f'{method}: {result["error"]}')
    return result['result']


def block(number):
    return rpc('eth_getBlockByNumber', [hex(number), False])


def words(data):
    body = data.removeprefix('0x')
    if not body or len(body) % 64:
        raise ValueError('invalid ABI result')
    return [int(body[i:i+64], 16) for i in range(0, len(body), 64)]


def state_view(selector, height, *arguments):
    data = selector + POOL[2:] + ''.join(f'{value % (2**256):064x}' for value in arguments)
    return words(rpc('eth_call', [{'to': STATE_VIEW, 'data': data}, hex(height)]))


def swaps_between(first, last):
    result = []
    for start in range(first, last+1, 1000):
        result.extend(rpc('eth_getLogs', [{
            'address':MANAGER, 'topics': [[SWAP, DONATE], POOL],
            'fromBlock':hex(start), 'toBlock':hex(min(last,start+999)),
        }]))
    if any(log['topics'][0] == DONATE for log in result):
        raise ValueError('LP fee growth includes a donation on this day')
    seen = {(log['blockHash'], log['logIndex']) for log in result}
    if len(seen) != len(result) or any(log['removed'] for log in result):
        raise ValueError('duplicate or removed swap')
    return sorted(result, key=lambda log:(int(log['blockNumber'],16),int(log['logIndex'],16)))


def measure():
    if int(rpc('eth_chainId', []),16) != 1:
        raise ValueError('expected Ethereum mainnet')
    opening, funded, terminal = (height for _,height,_ in BOUNDARIES)
    for label, height, expected_hash in BOUNDARIES:
        record = block(height)
        if record['hash'] != expected_hash:
            raise ValueError(f'{label}: unexpected block hash')
        print(f'{label}: {height} {record["hash"]} {datetime.fromtimestamp(int(record["timestamp"],16),timezone.utc).isoformat()}')
    open_sqrt, open_tick, _, fee = state_view('0xc815641c',opening)
    if open_sqrt <= 0 or fee != 500:
        raise ValueError('expected an initialized static 0.05% pool')
    funded_sqrt, funded_tick, _, _ = state_view('0xc815641c',funded)
    end_sqrt, end_tick, _, _ = state_view('0xc815641c',terminal)
    center_tick = (open_tick//10)*10
    lo, hi = center_tick-840, center_tick+840
    logs = swaps_between(funded+1, terminal)
    events = [words(log['data']) for log in logs]
    ticks = [funded_tick, end_tick] + [event[4] for event in events]
    if (events[-1][2] if events else funded_sqrt) != end_sqrt:
        raise ValueError('swap log sequence does not reconcile with end slot0')
    if not lo <= funded_tick < hi:
        raise ValueError('position must begin funded interval in range')
    by_block = defaultdict(list)
    for log, event in zip(logs, events):
        by_block[int(log['blockNumber'], 16)].append(event[4])
    crossing = []
    for height, end_ticks in by_block.items():
        if not lo <= end_ticks[-1] < hi:
            raise ValueError('this day requires a different exercise policy: a block ended outside the range')
        if min(end_ticks) < lo or max(end_ticks) >= hi:
            crossing.append(height)

    def growth(from_block, to_block, selector='0x9ec538c8', *args):
        # Accumulators are per unit of active liquidity, and wrap modulo 2^256.
        a, b = (state_view(selector, h, *args) for h in (from_block, to_block))
        return [(y-x) % (2**256) for x,y in zip(a,b)]

    all_growth = growth(funded, terminal)
    lower, upper = all_growth.copy(), all_growth.copy()
    for height in crossing:
        in_block = by_block[height]
        if min(in_block) < lo:
            raise ValueError('a lower-boundary excursion requires a different bracketing range')
        # At the start of this block these two initialized upper ticks bracket the
        # uninitialized virtual boundary. No LP modification may reset their counters.
        narrow, wide = 202770, 203070
        if not lo < narrow <= hi <= wide:
            raise ValueError('specified boundaries do not enclose the target')
        changes = rpc('eth_getLogs', [{
            'address': MANAGER, 'fromBlock': hex(height), 'toBlock': hex(height),
            'topics': [MODIFY, POOL],
        }])
        if changes or not all(state_view('0xcaedab54', height-1, t)[0] for t in (narrow, wide)):
            raise ValueError('boundary liquidity changed or a bracket is uninitialized')
        total = growth(height-1, height)
        lesser = growth(height-1, height, '0x53e9c1fb', lo, narrow)
        greater = growth(height-1, height, '0x53e9c1fb', lo, wide)
        for i in range(2):
            if not 0 <= lesser[i] <= greater[i] <= total[i]:
                raise ValueError('nested fee-growth counters did not reconcile')
            lower[i] -= total[i] - lesser[i]
            upper[i] -= total[i] - greater[i]
    # Unit liquidity, raw token balances. Terminal USDC per raw WETH = 1/(sqrtP^2).
    sqrt = D(open_sqrt)/Q96
    low, high = (D('1.0001')**(D(t)/2) for t in (lo,hi))
    weth_to_usdc = (Q96/D(end_sqrt))**2
    deposit = (1/sqrt-1/high) + (sqrt-low)/sqrt**2
    # currency1 = WETH. Holding only WETH at the higher raw tick receives the floor
    # price in USDC: 1 / high^2. This quantity sets required quote escrow per unit L.
    escrow = (high-low)/high**2
    print(f'pool {POOL} | ticks [{lo}, {hi}) | observed funded ticks {min(ticks)}..{max(ticks)} | {len(events)} swaps')
    print(f'opening ETH {D(10)**12/sqrt**2:.2f}, terminal ETH {weth_to_usdc*D(10)**12:.2f} USDC')
    print('blocks crossing and returning inside:', crossing)
    digest = sha256()
    for log in logs:
        digest.update(f"{log['blockHash']} {log['logIndex']} {log['data']}\n".encode())
    if digest.hexdigest() != SWAP_DIGEST:
        raise ValueError('swap log sequence differs from the verified input')
    print('ordered swap digest:', digest.hexdigest())
    print(f'escrow {escrow/deposit:.4%} of deposit')
    for label, amounts in [('lower', lower), ('upper', upper)]:
        f0, f1 = (D(amount)/Q128 for amount in amounts)
        fee = f0 + f1*weth_to_usdc
        print(f'{label} bound for 1,000 USDC opening LP value: {1000*f0/deposit:.8f} USDC and {1000*f1/deposit/D(10)**12:.8f} WETH')
        print(f'  Gross fees {10000*fee/deposit:.4f} bp of deposit, fee share {10000*SHARE*fee/deposit:.4f} bp of deposit'
              f' or {10000*SHARE*fee/escrow:.4f} bp of escrow')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rpc', default=RPC, help='public, archive-capable Ethereum JSON-RPC URL')
    RPC = parser.parse_args().rpc
    measure()
