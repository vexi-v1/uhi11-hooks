"""Reproduce the December 1 ETH call fill census from Deribit's production trade archive."""
import json
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlencode
from urllib.request import urlopen

ARCHIVE = 'https://history.deribit.com/api/v2/public/'
LIVE = 'https://www.deribit.com/api/v2/public/'
START = 1796083200000  # Dec 1 00:00:00 UTC
END = START + 86_400_000  # exclusive


def get(method, params, host=ARCHIVE):
    with urlopen(host + method + '?' + urlencode(params), timeout=25) as resp:
        reply = json.load(resp)
    if reply.get('testnet') is not False or 'result' not in reply:
        raise ValueError(f'Expected a production response from {method}')
    return reply['result']


def trades(start, end):
    # Bisect saturated millisecond windows rather than paging past trades at a shared timestamp.
    params = {
        'currency': 'ETH', 'kind': 'option', 'start_timestamp': start, 'end_timestamp': end - 1,
        'sorting': 'asc', 'count': 1000, 'include_old': 'true',
    }
    r = get('get_last_trades_by_currency_and_time', params)
    if not r['has_more']:
        if any(not start <= t['timestamp'] < end for t in r['trades']):
            raise ValueError('Archive returned a trade outside the requested interval')
        return r['trades']
    if end - start == 1:
        raise ValueError('Archive is saturated in one millisecond')
    mid = (start + end) // 2
    return trades(start, mid) + trades(mid, end)


def utc(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def delivery_price(date):
    offset = 0
    while True:
        result = get('get_delivery_prices', {'index_name': 'eth_usd', 'offset': offset, 'count': 100}, LIVE)
        for item in result['data']:
            if item['date'] == date:
                return item['delivery_price']
        offset += len(result['data'])
        if not result['data'] or offset >= result['records_total']:
            raise ValueError(f'Missing ETH delivery price for {date}')


def main():
    tape = trades(START, END)
    if len({t['trade_id'] for t in tape}) != len(tape):
        raise ValueError('Duplicate archive trade IDs')
    plain_calls = 0
    hits = []
    for t in tape:
        parts = t['instrument_name'].split('-')
        if len(parts) != 4 or parts[0] != 'ETH' or parts[-1] != 'C':
            continue
        if any(t.get(key) for key in ('combo_id', 'combo_trade_id', 'block_trade_id', 'block_rfq_id', 'liquidation')):
            continue
        plain_calls += 1
        strike = Decimal(parts[2])
        index = Decimal(str(t['index_price']))
        expiry = datetime.strptime(parts[1], '%d%b%y').replace(hour=8, tzinfo=timezone.utc)
        hours = Decimal(int(expiry.timestamp() * 1000) - t['timestamp']) / 3_600_000
        otm = 100 * (strike / index - 1)
        if not (18 <= hours <= 30 and 1 <= otm <= 3):
            continue
        fill = {
            'instrument': t['instrument_name'], 'trade_id': t['trade_id'], 'utc': utc(t['timestamp']),
            'taker': t['direction'], 'size_eth': t['amount'], 'premium_eth_per_eth': t['price'],
            'index_usd': t['index_price'], 'strike_usd': int(strike), 'otm_pct': round(float(otm), 5),
            'hours_left': round(float(hours), 5),
        }
        hits.append((abs(otm - 2), abs(hours - 24), fill))
    hits.sort(key=lambda h: (h[0], h[1], h[2]['utc'], h[2]['trade_id']))
    fills = [h[2] for h in hits]
    examples = {}
    for fill in fills:
        examples.setdefault(fill['instrument'], fill['trade_id'])
    instruments = {}
    for name in sorted(examples):
        meta = get('get_instrument', {'instrument_name': name})
        assert meta['settlement_currency'] == 'ETH' and meta['option_type'] == 'call'
        assert meta['expiration_timestamp'] == int(datetime.strptime(name.split('-')[1], '%d%b%y').replace(hour=8, tzinfo=timezone.utc).timestamp() * 1000)
        assert meta['strike'] == float(name.split('-')[2])
        instruments[name] = {k: meta[k] for k in ('strike','contract_size','expiration_timestamp','settlement_currency','price_index')}
    buys = [fill for fill in fills if fill['taker'] == 'buy']
    sells = [fill for fill in fills if fill['taker'] == 'sell']
    if len(buys) + len(sells) != len(fills):
        raise ValueError('Unknown taker side')
    result = {
        'window_start': utc(START),
        'window_end_exclusive': utc(END),
        'option_prints': len(tape),
        'outright_call_prints': plain_calls,
        'matching_prints': len(fills),
        'matching_instruments': len(instruments),
        'taker_buys': len(buys),
        'taker_sells': len(sells),
        'total_size_eth': str(sum(Decimal(str(f['size_eth'])) for f in fills)),
        'taker_buy_size_eth': str(sum(Decimal(str(f['size_eth'])) for f in buys)),
        'delivery_price_usd_2026_12_02': delivery_price('2026-12-02'),
        'representative_trade_ids': list(examples.values())[:5],
        'instrument_metadata': instruments,
        'fills_chronological': sorted(fills, key=lambda f: (f['utc'], f['trade_id'])),
    }
    print(json.dumps(result,indent=2))


if __name__ == '__main__':
    main()
