"""Independent USD exits used only when the existing spot plan has no complete rate."""
from fractions import Fraction
import re
from urllib.parse import urlencode

from ..signals.historical_usd_tick import _second

BULLISH_ASSETS = ('BTC', 'ETH', 'SOL', 'XRP')


def trade_url(provider, asset, second):
    if provider == 'Bitvavo':
        # Include the right boundary on the wire, then discard it locally.
        return ('https://api.bitvavo.com/v2/USDC-EUR/trades'
                f'?start={second}000&end={second+1}000&limit=1000')
    stamp = _second(second)
    bounds = urlencode({'createdAtDatetime[gte]': stamp+'.000Z', 'createdAtDatetime[lte]': stamp+'.999Z'})
    return f'https://api.exchange.bullish.com/trading-api/v1/history/markets/{asset}USD/trades?{bounds}'


def spot_print(provider, asset, second, row):
    """Return a bound fill or None for Bitvavo's exclusive upper boundary."""
    if provider == 'Bitvavo':
        ident, stamp = row.get('id'), row.get('timestamp')
        if (not isinstance(ident, str) or not re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', ident)
                or row.get('side') not in ('buy', 'sell') or row.get('market', 'USDC-EUR') != 'USDC-EUR'
                or type(stamp) is not int or not second*1000 <= stamp <= (second+1)*1000):
            raise ValueError('INVALID_PRINT')
        if stamp == (second+1)*1000:
            return None
        return ident.lower(), row.get('price'), row.get('amount')
    ident, stamp = row.get('tradeId'), row.get('createdAtTimestamp')
    if (row.get('symbol') != asset+'USD' or row.get('side') not in ('BUY', 'SELL')
            or not isinstance(ident, str) or not re.fullmatch('[0-9]{1,30}', ident)
            or not isinstance(stamp, str) or not re.fullmatch('[0-9]{1,13}', stamp)
            or int(stamp)//1000 != second
            or row.get('createdAtDatetime') != _second(second)+f'.{int(stamp)%1000:03d}Z'):
        raise ValueError('INVALID_PRINT')
    return ident, row.get('price'), row.get('quantity')


def independent_rates(get, inputs):
    """Return all complete paths, unrounded. The caller checks for outstanding reads."""
    rates = {}
    for asset, (source, cost) in inputs.items():
        # A multi-price Coinbase book is unusable. A separate Kraken spot
        # execution can still be verified without selecting a Coinbase print.
        if source != 'Deribit':
            usd = get('Kraken_'+asset)
            if isinstance(usd, Fraction):
                rates.setdefault(usd/cost, (asset, [source, 'Kraken']))
        if asset in BULLISH_ASSETS:
            usd = get('Bullish_'+asset)
            if isinstance(usd, Fraction):
                rates.setdefault(usd/cost, (asset, [source, 'Bullish']))

    # These two instruments have opposite base/quote conventions.
    eur_per_usdc = get('Bitvavo_EUR')
    usdc_per_eur = get('Binance_EUR')
    if isinstance(eur_per_usdc, Fraction) or isinstance(usdc_per_eur, Fraction):
        usd = get('Kraken_EUR')
        if isinstance(usd, Fraction):
            if isinstance(eur_per_usdc, Fraction):
                rates.setdefault(usd*eur_per_usdc, ('EUR', ['Bitvavo', 'Kraken']))
            if isinstance(usdc_per_eur, Fraction):
                rates.setdefault(usd/usdc_per_eur, ('EUR', ['Binance', 'Kraken']))
    return rates
