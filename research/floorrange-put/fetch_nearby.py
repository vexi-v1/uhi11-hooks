"""Retrieve the three dated Deribit trade records used in the report."""

from decimal import Decimal
import json
from urllib.parse import urlencode
from urllib.request import urlopen

root = "https://history.deribit.com/api/v2/public/"
for instrument, timestamp, trade_id in [
    ("ETH-21NOV26-1600-P", 1795138111795, "ETH-319607574"),
    ("ETH-21NOV26-1600-P", 1795200511641, "ETH-319839853"),
    ("ETH-2DEC26-1550-P", 1796088674842, "ETH-322018760"),
]:
    params = dict(
        instrument_name=instrument,
        start_timestamp=timestamp,
        end_timestamp=timestamp,
        include_old="true",
    )
    url = root + "get_last_trades_by_instrument_and_time?" + urlencode(params)
    payload = json.load(urlopen(url, timeout=15), parse_float=Decimal)["result"]
    (trade,) = [t for t in payload["trades"] if t["trade_id"] == trade_id]
    print(
        trade_id,
        instrument,
        trade["direction"],
        trade["amount"],
        trade["price"],
        trade["index_price"],
        trade["price"] * trade["index_price"],
        url,
    )
    instrument_info = json.load(
        urlopen(root + "get_instrument?" + urlencode({"instrument_name": instrument}), timeout=15)
    )["result"]
    assert instrument_info["min_trade_amount"] == instrument_info["contract_size"] == 1
