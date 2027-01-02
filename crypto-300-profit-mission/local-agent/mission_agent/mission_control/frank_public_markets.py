"""Display-only USDC conversions from independent, exact-second spot windows."""
from collections import Counter, deque
from contextlib import suppress
from decimal import Decimal
from fractions import Fraction
import hashlib
from http.client import HTTPException
import logging
import os
from pathlib import Path
import re
from threading import Event, Thread
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from ..signals.historical_usd_tick import (ADDITIONAL_USD_ASSETS, EXTENDED_USD_ASSETS, RESERVE_USD_ASSETS, SPOT_USD_ASSETS, _DECIMAL, _MAX_CAPTURE, _TIMESTAMP, _second,
                                            bridge_url, capture_url, observe_bridge_tick, observe_usd_tick,
                                            observe_spot_dollar, spot_dollar_urls)
from ..signals.runtime_io import atomic_bytes, parse_unique_json
from .frank_spot_exits import BULLISH_ASSETS, independent_rates, spot_print, trade_url
from .frank_usd_source import _NoRedirects, _read_response, _retry_after

DIRECTORY = 'frank-public-coverage-v1'
_CONFLICT = 'IN_SECOND_PRICES_DISAGREE'
_MISS = 'NO_TRADE_IN_SECOND'
_FULL = 'SOURCE_WINDOW_SATURATED'
_VENUES = ('Binance', 'Coinbase', 'Kraken')
_BRIDGES = ('BTC', 'ETH', 'SOL')
_STANDALONE = _BRIDGES + ADDITIONAL_USD_ASSETS
_SPOT = _STANDALONE + SPOT_USD_ASSETS
_HITBTC = ('XRP', 'ADA', 'LTC')
_EXTRA_DOLLARS = {'BinanceUS': 'binance_us', 'Bitfinex': 'bitfinex'}

def _instrument(venue):
    # Preserve the names and bytes of the original USDT captures.
    if venue in _EXTRA_DOLLARS:
        return venue, 'USDT'
    provider, sep, asset = venue.partition('_')
    if (provider == 'Bullish' and asset in BULLISH_ASSETS
            or provider in ('Bitvavo', 'Binance', 'Kraken') and asset == 'EUR'
            or provider == 'Deribit' and asset in ('BTC', 'ETH')
            or provider in _EXTRA_DOLLARS and asset in _STANDALONE
            or provider == 'Binance' and asset.endswith('_USD') and asset[:-4] in ('USDC', 'USDT') + _BRIDGES
            or provider == 'Binance' and asset.endswith('_USDT') and asset[:-5] in _SPOT
            or provider == 'HitBTC' and asset in _HITBTC):
        return provider, asset
    if provider not in _VENUES or (sep and asset not in _SPOT + RESERVE_USD_ASSETS + EXTENDED_USD_ASSETS):
        raise ValueError('UNKNOWN_VENUE')
    return provider, asset or 'USDT'

def _binance_symbol(asset):
    if asset == 'USDT':
        return 'USDCUSDT'
    return asset.replace('_', '') if asset.endswith(('_USD', '_USDT')) else asset + 'USDC'

def market_url(venue, second):
    _second(second)
    provider, asset = _instrument(venue)
    if provider in ('Bitvavo', 'Bullish'):
        return trade_url(provider, asset, second)
    if provider in _EXTRA_DOLLARS:
        return spot_dollar_urls(asset, second)[_EXTRA_DOLLARS[provider]]
    if provider == 'Binance':
        symbol = _binance_symbol(asset)
        return (f'https://data-api.binance.vision/api/v3/aggTrades?symbol={symbol}'
                f'&startTime={second}000&endTime={second}999&limit=1000')
    if provider == 'Deribit':
        return ('https://history.deribit.com/api/v2/public/get_last_trades_by_instrument_and_time'
                f'?instrument_name={asset}_USDC&start_timestamp={second}000&end_timestamp={second}999'
                '&count=1000&sorting=asc')
    if provider == 'HitBTC':
        bounds = urlencode({'by': 'timestamp', 'sort': 'ASC', 'from': _second(second)+'.000Z',
                            'till': _second(second+1)+'.000Z', 'limit': 1000})
        return f'https://api.hitbtc.com/api/3/public/trades/{asset}USDC?{bounds}'
    if provider == 'Coinbase':
        return (f'https://api.coinbase.com/api/v3/brokerage/market/products/{asset}-USD/ticker'
                f'?limit=1000&start={second}&end={second+1}')
    return capture_url('USDT', second) if asset == 'USDT' else bridge_url(asset+'/USD', second)

def fetch_url(url):
    with build_opener(_NoRedirects()).open(Request(url, headers={'Accept': 'application/json',
            'User-Agent': 'Frank-research/1.0'}), timeout=5) as resp:
        if resp.status != 200 or resp.geturl() != url:
            raise ValueError('INVALID_MARKET_RESPONSE')
        return _read_response(resp)

def _amount(s):
    if not isinstance(s, str) or not _DECIMAL.fullmatch(s) or Decimal(s) <= 0:
        raise ValueError('INVALID_MARKET_NUMBER')
    return Fraction(Decimal(s))

def interpret(venue, second, raw):
    if len(raw) > _MAX_CAPTURE:
        raise ValueError('CAPTURE_TOO_LARGE')
    provider, asset = _instrument(venue)
    if provider == 'Kraken' or provider in _EXTRA_DOLLARS:
        url = market_url(venue, second)
        if provider in _EXTRA_DOLLARS:
            tick = observe_spot_dollar(asset, second, url=url, raw=raw)
        elif asset == 'USDT':
            tick = observe_usd_tick('USDT', second, url=url, raw=raw)
        else:
            tick = observe_bridge_tick(asset+'/USD', second, url=url, raw=raw)
        if tick.get('reason') in (_MISS, _CONFLICT, _FULL):
            return tick['reason']
        field = 'quote_per_base' if provider == 'Kraken' and asset != 'USDT' else 'usd_per_quote_unit'
        return _amount(tick.get(field))
    rows = parse_unique_json(raw, parse_float=Decimal, require_dict=False,
                             duplicate_error=(ValueError, "duplicate JSON key"))
    if provider == 'Deribit':
        if (not isinstance(rows, dict) or rows.get('jsonrpc') != '2.0' or rows.get('testnet') is not False
                or 'error' in rows or not isinstance(rows.get('result'), dict)):
            raise ValueError('INVALID_MARKET_RESPONSE')
        page = rows['result']
        if page.get('has_more') is not False:
            raise ValueError('INCOMPLETE_DERIBIT_WINDOW')
        rows = page.get('trades')
    if provider == 'Coinbase':
        if not isinstance(rows, dict) or rows.get('error') or rows.get('has_next'):
            raise ValueError('INVALID_MARKET_RESPONSE')
        rows = rows.get('trades')
    if not isinstance(rows, list):
        raise ValueError('INVALID_MARKET_RESPONSE')
    if len(rows) >= (25 if provider == "Bullish" else 1000):
        return _FULL
    prices, ids = set(), set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('INVALID_TRADE')
        if provider in ('Bitvavo', 'Bullish'):
            fill = spot_print(provider, asset, second, row)
            if fill is None:
                continue
            trade_id, price, size = fill
        elif provider == 'Binance':
            symbol = _binance_symbol(asset)
            ts, trade_id = row.get('T'), row.get('a')
            if (type(ts) is not int or ts//1000 != second or type(trade_id) is not int or trade_id < 0
                    or row.get('s', symbol) != symbol):
                raise ValueError('INVALID_PRINT')
            price, size = row.get('p'), row.get('q')
        elif provider == 'Deribit':
            # Spot executions only. Index, mark and block prices are not public fills.
            symbol = asset + '_USDC'
            ts, trade_id = row.get('timestamp'), row.get('trade_id')
            if (row.get('instrument_name') != symbol or type(ts) is not int or ts//1000 != second
                    or not isinstance(trade_id, str) or not re.fullmatch(symbol+r'-[0-9]{1,30}', trade_id)
                    or row.get('direction') not in ('buy', 'sell') or row.get('block_trade_id') is not None
                    or row.get('combo_id') is not None):
                raise ValueError('INVALID_PRINT')
            price, size = row.get('price'), row.get('amount')
            if any(type(v) not in (Decimal, int) or not -30 <= Decimal(v).adjusted() < 20
                   for v in (price, size)):
                raise ValueError('INVALID_MARKET_NUMBER')
            price, size = (format(Decimal(v), 'f') for v in (price, size))
        elif provider == 'HitBTC':
            stamp, trade_id = row.get('timestamp'), row.get('id')
            if (not isinstance(stamp, str) or not _TIMESTAMP.fullmatch(stamp)
                    or stamp[:19] != _second(second) or type(trade_id) is not int or trade_id < 0
                    or row.get('symbol', asset+'USDC') != asset+'USDC'
                    or row.get('side') not in ('buy', 'sell')):
                raise ValueError('INVALID_PRINT')
            price, size = row.get('price'), row.get('qty')
        else:
            stamp, trade_id = row.get('time'), row.get('trade_id')
            if (not isinstance(stamp, str) or not _TIMESTAMP.fullmatch(stamp)
                    or stamp[:19] != _second(second) or row.get('product_id') != asset+'-USD'
                    or row.get('exchange') != 'coinbase' or not isinstance(trade_id, str)
                    or not re.fullmatch('[0-9]{1,30}', trade_id)):
                raise ValueError('INVALID_PRINT')
            price, size = row.get('price'), row.get('size')
        if trade_id in ids:
            raise ValueError('REPEATED_TRADE')
        ids.add(trade_id)
        _amount(size)
        prices.add(_amount(price))
    return _MISS if not prices else _CONFLICT if len(prices)>1 else prices.pop()

def _file(root, venue, second):
    return root/'markets'/f'{venue}-{second}.capture'

def _load(root, venue, second):
    path = _file(root, venue, second)
    if (path.is_symlink() or path.parent.is_symlink() or root.is_symlink()
            or path.stat().st_size > _MAX_CAPTURE+1024 or not path.is_file()):
        raise ValueError('INVALID_MARKET_CAPTURE')
    url, sha, raw = path.read_bytes().split(b'\n',2)
    if url != market_url(venue, second).encode() or sha != hashlib.sha256(raw).hexdigest().encode():
        raise ValueError('INVALID_MARKET_CAPTURE')
    return interpret(venue, second, raw)

def install(root, venue, second, raw):
    result = interpret(venue, second, raw)
    path = _file(root, venue, second)
    if root.is_symlink() or path.parent.is_symlink() or path.is_symlink():
        raise ValueError('INVALID_MARKET_PATH')
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists():
        try:
            return _load(root, venue, second)
        except (ValueError, RecursionError):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            with suppress(FileExistsError):
                os.link(path, str(path)+'.bad-'+digest)
    atomic_bytes(path, b'\n'.join((market_url(venue, second).encode(),hashlib.sha256(raw).hexdigest().encode(),raw)))
    return result

def _lookup(root, venue, second):
    try:
        return _load(root, venue, second)
    except (ValueError, OSError, RecursionError):
        return None

def _dollars(get, suffix):
    dollar = get('Coinbase'+suffix)
    # Always reconcile previously recorded fallback prints, even after recovery.
    fallback = get('Kraken'+suffix, cached_only=dollar not in (None, _MISS, _FULL))
    return dollar, fallback

def _confirmed_dollar(get, suffix):
    """A missing receipt must not silently become an empty market."""
    first = get('Coinbase'+suffix)
    venue, value = ('Kraken', get('Kraken'+suffix)) if first == _MISS else ('Coinbase', first)
    if isinstance(value, Fraction):
        return venue, value
    return None if value == _FULL else value

def _additional_rates(get, heads):
    """Check alternate spot pairs, then a separately traded asset/USDT exit."""
    candidates = {}
    incomplete = False
    for asset in ADDITIONAL_USD_ASSETS:
        suffix = '_'+asset
        sources = ('Binance', 'HitBTC') if asset in _HITBTC else ('Binance',)
        quotes = [(venue, get(venue+suffix)) for venue in sources]
        if any(value in (None, _FULL) for _, value in quotes):
            incomplete = True
            continue
        prices = {value for _, value in quotes if value != _MISS}
        if len(prices) > 1 and _CONFLICT not in prices:
            return _CONFLICT
        if _CONFLICT in prices or not prices:
            continue
        quote = prices.pop()
        first = next(venue for venue, value in quotes if value == quote)
        heads[asset] = (first, quote)
        dollar = _confirmed_dollar(get, suffix)
        if dollar is None:
            incomplete = True
        elif isinstance(dollar, tuple):
            venue, value = dollar
            rate = value / quote
            candidates.setdefault(rate, (asset, rate, [first, venue]))
    if len(candidates) > 1:
        return _CONFLICT
    if incomplete:
        return None
    if candidates or not heads:
        return next(iter(candidates.values()), None)

    # USDC -> asset -> USDT -> USD. Never use the ambiguous USDC/USDT
    # print. Reuse the same terminal market across all candidate paths.
    dollar = _terminal_dollar(get)
    if dollar == _CONFLICT:
        return _CONFLICT
    if not isinstance(dollar, tuple):
        return None
    venue, usd = dollar
    for asset, (first, usdc) in heads.items():
        usdt = get('Binance_'+asset+'_USDT')
        if usdt in (None, _FULL):
            incomplete = True
        elif isinstance(usdt, Fraction):
            rate = usdt * usd / usdc
            candidates.setdefault(rate, (asset+' → USDT', rate, [first, 'Binance', venue]))
    if len(candidates) > 1:
        return _CONFLICT
    return None if incomplete else next(iter(candidates.values()), None)

def _terminal_dollar(get):
    dollar = _confirmed_dollar(get, '')
    if dollar == _MISS:
        # Empty Coinbase and Kraken windows only. Reconcile both USD markets.
        extra = [(venue, get(venue)) for venue in _EXTRA_DOLLARS]
        if any(value in (None, _FULL, _CONFLICT) for _, value in extra):
            return None
        rates = {value for _, value in extra if isinstance(value, Fraction)}
        if len(rates) > 1:
            return _CONFLICT
        if rates:
            value = rates.pop()
            dollar = ('Binance.US' if extra[0][1] == value else 'Bitfinex', value)
    return dollar

def _primary(root, second, get):
    """Shared exact-second plan for collection, rendering and retry scheduling."""
    first = get('Binance')
    if first is None:
        return None
    rates = {}

    def record(bridge, prefix, venues, dollars):
        if _CONFLICT in dollars:
            return
        for venue, value in zip(('Coinbase', 'Kraken'), dollars):
            if isinstance(value, Fraction):
                rate = prefix * value
                rates.setdefault(rate, (bridge, rate, [*venues, venue]))

    through_usdt = isinstance(first, Fraction)
    if through_usdt:
        dollars = _dollars(get, '')
        record('USDT', first, ['Binance'], dollars)
        # Only a completed, unpriced USD window calls for the longer route.
        # A transient read failure keeps the original request pending.
        if rates or None in dollars:
            return _CONFLICT if len(rates) > 1 else next(iter(rates.values()), None)

    heads = {}
    complete = True
    for asset in _BRIDGES:
        suffix = '_'+asset
        # USDC per asset, or USDT per asset divided by USDT per USDC.
        paths = []
        quote = get('Binance'+suffix)
        if quote in (None, _FULL):
            complete = False
        if isinstance(quote, Fraction):
            paths.append((asset, 1 / quote, ['Binance']))
        kraken = _saved_quote(root, asset, second)
        if kraken is not None:
            paths.append((asset, 1 / kraken, ['Kraken']))
        if first == _CONFLICT and quote != _CONFLICT:
            if isinstance(quote, Fraction) and kraken in (None, quote):
                heads[asset] = ('Binance', quote)
            elif quote == _MISS and kraken is not None:
                heads[asset] = ('Kraken', kraken)
        if through_usdt:
            quote = get('Binance'+suffix+'_USDT')
            if isinstance(quote, Fraction):
                paths.append(('USDT → '+asset, first / quote, ['Binance', 'Binance']))
        if paths:
            dollars = _dollars(get, suffix)
            if dollars[0] in (None, _FULL) or (dollars[0] == _MISS and dollars[1] in (None, _FULL)):
                complete = False
            for bridge, prefix, venues in paths:
                record(bridge, prefix, venues, dollars)
    if len(rates) > 1:
        return _CONFLICT
    # Do not widen an already priced window or bypass a conflict between
    # complete paths. Wait for the primary markets before adding new ones.
    if first == _CONFLICT and not rates and complete:
        return _additional_rates(get, heads)
    return next(iter(rates.values()), None)

def _spot_fallback(root, second, get, inputs):
    """Exhaust the independent spot paths only after all earlier tiers have no rate."""
    first = get('Binance')
    via_usdt = isinstance(first, Fraction)
    candidates, heads = {}, {}
    incomplete = False

    def record(path, rate, venues):
        candidates.setdefault(rate, (path, rate, venues))

    for asset in _SPOT:
        suffix = '_' + asset
        direct = get('Binance'+suffix)
        venue = 'Binance'
        if asset in _BRIDGES:
            kraken = _saved_quote(root, asset, second)
            if direct == _MISS and kraken is not None:
                venue, direct = 'Kraken', kraken
            elif kraken is not None and kraken != direct:
                continue
            if direct == _MISS and asset in ('BTC', 'ETH'):
                venue, direct = 'Deribit', get('Deribit'+suffix)
        elif asset in _HITBTC:
            other = get('HitBTC'+suffix)
            if other in (None, _FULL):
                incomplete = True
            elif direct == _MISS:
                venue, direct = 'HitBTC', other
            elif direct == _CONFLICT or other == _CONFLICT:
                direct = _CONFLICT
            elif isinstance(other, Fraction) and isinstance(direct, Fraction) and other != direct:
                return _CONFLICT

        if direct in (None, _FULL):
            incomplete = True
        through = _MISS
        if via_usdt and asset not in _BRIDGES:
            through = get('Binance'+suffix+'_USDT')
            if through in (None, _FULL):
                incomplete = True
        if isinstance(direct, Fraction):
            inputs[asset] = (venue, direct)
        if not isinstance(direct, Fraction) and not isinstance(through, Fraction):
            continue

        if venue == 'Deribit':
            # Some Deribit spot books are Coinbase-routed. Use a distinct USD book.
            usd = get('Kraken'+suffix)
            end = ('Kraken', usd) if isinstance(usd, Fraction) else usd
        else:
            end = _confirmed_dollar(get, suffix)
        if end in (None, _FULL):
            incomplete = True
        if end == _MISS and asset in _STANDALONE and venue != 'Deribit':
            exits = [(v, get(v+suffix)) for v in _EXTRA_DOLLARS]
            if any(q in (None, _FULL) for _, q in exits):
                incomplete = True
            quotes = {q for _, q in exits if isinstance(q, Fraction)}
            if len(quotes) > 1:
                return _CONFLICT
            if quotes and all(q != _CONFLICT for _, q in exits):
                end = ('Binance.US' if exits[0][1] in quotes else 'Bitfinex', quotes.pop())

        if isinstance(direct, Fraction):
            if isinstance(end, tuple):
                record(asset, end[1]/direct, [venue, end[0]])
            if not via_usdt:
                heads[asset] = (venue, direct)
        if isinstance(through, Fraction) and isinstance(end, tuple):
            record('USDT → '+asset, first*end[1]/through, ['Binance', 'Binance', end[0]])

    if not candidates and heads and not incomplete:
        dollar = _terminal_dollar(get)
        if isinstance(dollar, tuple):
            for asset, (venue, direct) in heads.items():
                middle = get('Binance_'+asset+'_USDT')
                if middle in (None, _FULL):
                    incomplete = True
                elif isinstance(middle, Fraction):
                    record(asset+' → USDT', middle*dollar[1]/direct, [venue, 'Binance', dollar[0]])
    if len(candidates) > 1:
        return _CONFLICT
    return None if incomplete else next(iter(candidates.values()), None)

def _usd_books(get, inputs):
    """Last tier. Only expand a completed empty direct USDC/USD second.

    Binance international USD books are distinct from both USDT and
    Binance.US. Reuse the earlier tier's confirmed USDC legs. Compare whole
    fractions before rounding and wait for every requested leg to finish.
    """
    direct = get('Binance_USDC_USD')
    if isinstance(direct, Fraction):
        return None, direct, ['Binance']
    if direct != _MISS:
        return None

    first = get('Binance')
    via_usdt = isinstance(first, Fraction)
    if not inputs and not via_usdt:
        return None
    end = get('Binance_USDT_USD')
    rates = {}
    if via_usdt and isinstance(end, Fraction):
        rates[first * end] = ('USDT', ['Binance', 'Binance'])
    for asset in _SPOT:
        head = inputs.get(asset)
        # A/USDT serves either direction. Never walk back through USDT.
        middle = None
        if (head and isinstance(end, Fraction)) or (via_usdt and asset in _BRIDGES):
            middle = get('Binance_' + asset + '_USDT')
        if head and isinstance(end, Fraction) and isinstance(middle, Fraction):
            rates.setdefault(middle * end / head[1], (asset+' → USDT', [head[0], 'Binance', 'Binance']))
        through = via_usdt and isinstance(middle, Fraction)
        if asset not in _BRIDGES or not (head or through):
            continue
        dollar = get('Binance_' + asset + '_USD')
        if isinstance(dollar, Fraction):
            if head:
                rates.setdefault(dollar / head[1], (asset, [head[0], 'Binance']))
            if through:
                rates.setdefault(first * dollar / middle, ('USDT → '+asset, ['Binance'] * 3))
    if len(rates) > 1:
        return _CONFLICT
    if rates:
        rate, (bridge, venues) = rates.popitem()
        return bridge, rate, venues
    return None

def _resolve(root, second, get, *, allow_spot=True):
    # Cache the plan's reads within a pass, not across refreshes. A cache-only
    # miss must still permit the first actual request for that market.
    quotes = {}

    def once(venue, cached_only=False):
        if venue not in quotes:
            value = get(venue, cached_only=cached_only)
            if not cached_only or value is not None:
                quotes[venue] = value
            return value
        return quotes[venue]

    def incomplete():
        return any(q in (None, _FULL) for q in quotes.values())

    result = _primary(root, second, once)
    if not allow_spot:
        return result
    inputs = {}
    if result is None and not incomplete():
        result = _spot_fallback(root, second, once, inputs)
    if result == _CONFLICT:
        # Retain independent direct evidence for the audit. It cannot
        # resolve a disagreement between two complete conversion paths.
        once('Binance_USDC_USD')
        return result
    if result is not None or incomplete():
        return result
    result = _usd_books(once, inputs)
    if incomplete():
        return None
    if result is not None or once('Binance_USDC_USD') != _MISS:
        return result
    rates = independent_rates(once, inputs)
    # Only expand exhausted seconds. Compare every usable path before rounding.
    for tier in (RESERVE_USD_ASSETS, EXTENDED_USD_ASSETS):
        if rates or incomplete():
            break
        for asset in tier:
            cost = once('Binance_'+asset)
            if isinstance(cost, Fraction):
                dollar = _confirmed_dollar(once, '_'+asset)
                if isinstance(dollar, tuple):
                    rates.setdefault(dollar[1]/cost, (asset, ['Binance', dollar[0]]))
    if len(rates) > 1:
        return _CONFLICT
    if not rates or incomplete():
        return None
    rate, (bridge, venues) = rates.popitem()
    return bridge, rate, venues

def market_result(root, second):
    return _resolve(root, second, lambda venue, cached_only=False: _lookup(root, venue, second))

def read_market(root, second):
    result = market_result(root, second)
    return None if result == _CONFLICT else result

def audit_markets(root):
    counts = Counter(invalid=0)
    directory = root/'markets'
    if directory.is_symlink() or root.is_symlink():
        return {'invalid': 1}
    for path in directory.glob('*.capture'):
        try:
            venue, second = path.stem.split('-')
            if _file(root,venue,int(second)) != path:
                raise ValueError
            tick = _load(root,venue,int(second))
            counts['OBSERVED' if isinstance(tick,Fraction) else tick] += 1
        except (OSError, ValueError, RecursionError, OverflowError):
            counts['invalid'] += 1
    return dict(counts)

def refresh_markets(root, rows, now, fetch=None, *, stopped=lambda:False, concurrent_primary=False, source=None):
    """Reconstruct outstanding work from the existing verified list."""
    seconds = dict.fromkeys(r['at'] for r in rows if r.get('currency')=='USDC' and r.get('paid')
                            and not r.get('spent_usd') and type(r.get('at')) is int
                            and 0 < r['at'] <= now-15 and (not r.get('estimated_spent_usd')
                            or (r.get('usd_estimate_venues') and market_pending(root, r['at']))))
    _refresh_seconds(root, seconds, now, fetch, stopped, concurrent_primary, source)

def _refresh_seconds(root, seconds, now, fetch, stopped, concurrent_primary, source):
    """Both paths use the same captures, leases and per-provider cooldown."""
    if root.is_symlink() or (root/'markets').is_symlink():
        raise ValueError('INVALID_MARKET_PATH')
    if not seconds:
        return
    directory = root/'markets'
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    def get(venue, sec, *, cached_only=False):
        saved = _lookup(root,venue,sec)
        if saved is not None or stopped() or (cached_only and not _file(root, venue, sec).exists()):
            return saved
        provider, asset = _instrument(venue)
        shared = directory/(provider+'.retry')
        guard = directory/f'{venue}-{sec}.retry'
        for path in (shared, guard):
            if path.is_symlink():
                return None
            if path.exists():
                try:
                    if int(path.read_text()) > now:
                        return None
                except ValueError:
                    os.replace(path, str(path)+'.bad-'+str(time.time_ns()))
        # A request lease belongs to one second. Only an actual service
        # throttle should suppress unrelated seconds on the same provider.
        atomic_bytes(guard,str(now+60).encode())
        try:
            raw = _existing_kraken(root, asset, sec) if provider == 'Kraken' else None
            if raw is None:
                raw = (fetch or fetch_url)(market_url(venue, sec))
            result = install(root, venue, sec, raw)
        except HTTPError as exc:
            if exc.code in (429, 503):
                deadline = max(now+60, int(_retry_after(exc.headers or {},now)))
                atomic_bytes(shared, str(deadline).encode())
            exc.close()
            return None
        except (ValueError, OSError, HTTPException, RecursionError):
            return None
        guard.unlink(missing_ok=True)
        return result
    for sec in seconds:
        if stopped():
            return
        # Give concurrent direct-price discovery its first pass. Already
        # captured Kraken legs can proceed immediately. The first public
        # receipt unlocks the next sweep even if Kraken stays unavailable.
        allow_spot = (not concurrent_primary or _file(root, 'Binance', sec).is_file()
                      or all(_existing_kraken(root, asset, sec, 'USDC') is not None
                             for asset in _BRIDGES))
        _resolve(root, sec, lambda venue, cached_only=False: get(venue, sec, cached_only=cached_only),
                 allow_spot=allow_spot)

def _existing_kraken(root, asset, sec, quote="USD"):
    """Reuse the exact pinned dollar window collected by the single-venue worker."""
    if root.name != DIRECTORY:
        return None
    path = root.parent/'frank-buy-usd-cache-v1'/f'USDC-{sec}.{asset}_{quote}.capture'
    try:
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_CAPTURE+1024:
            return None
        url, digest, raw = path.read_bytes().split(b'\n', 2)
        if (url == bridge_url(asset+'/'+quote, sec).encode()
                and digest == hashlib.sha256(raw).hexdigest().encode()):
            if quote == 'USD':
                interpret('Kraken' if asset == 'USDT' else 'Kraken_'+asset, sec, raw)
            return raw
    except (OSError, ValueError, RecursionError):
        pass
    return None

def _saved_quote(root, asset, second):
    # Reuse the single-venue worker's pinned first leg. No second fetch.
    raw = _existing_kraken(root, asset, second, 'USDC')
    if raw is None:
        return None
    pair = asset + '/USDC'
    try:
        tick = observe_bridge_tick(pair, second, url=bridge_url(pair, second), raw=raw)
        return _amount(tick.get('quote_per_base'))
    except (ValueError, RecursionError):
        return None


class PublicCoverage:
    """No writes to the scanner ledger or delivery system."""
    def __init__(self, read_page, control_root, *, categories=False, source=None):
        self.read_page, self.root, self.categories = read_page, Path(control_root)/DIRECTORY, categories
        self.stop, self.wake = Event(), Event()
        self.source, self.arrivals, self.pending = source, deque(), {}

    def preserve(self, second):
        self.arrivals.append(second)
        self.wake.set()

    def interrupted(self):
        return self.stop.is_set() or self.wake.is_set()

    def _preserve(self):
        self.wake.clear()
        if self.arrivals:
            fresh = dict.fromkeys(self.arrivals.popleft() for _ in range(len(self.arrivals)))
            self.pending = {**fresh, **self.pending}
        now = int(time.time())
        for sec in tuple(self.pending):
            if self.interrupted():
                return
            key = ('USDC', sec)
            state = self.source.cached_observations([key])[key] or {}
            if state.get('status') != 'OBSERVED_SECOND_CONVERSION' and state.get('reason') != _CONFLICT:
                _refresh_seconds(self.root, [sec], now, None, self.interrupted, True, self.source)
                if market_pending(self.root, sec):
                    continue
            del self.pending[sec]

    def run_once(self):
        scope = 'pending' if self.categories else 'verified'
        cursor, seen, rows = None, set(), []
        while not self.interrupted():
            page = self.read_page(days='all', scope=scope, cursor=cursor, history_projection=self.categories)
            if page['status'] != 'LOCAL_EVIDENCE_ONLY':
                raise ValueError('PROJECTION_INCOMPLETE')
            rows.extend(page['rows'])
            cursor = page['next_cursor']
            if not cursor:
                break
            if cursor in seen:
                raise ValueError('CURSOR_LOOP')
            seen.add(cursor)
        if self.interrupted() or not rows:
            return
        if self.categories:
            from .frank_public_labels import refresh_catalog
            mints = {r['mint'] for r in rows if r['_history_scope'] in ('LOOKUP','RECHECK')}
            if mints:
                from .frank_listing_labels import refresh_listings
                refresh_catalog(self.root, mints, int(time.time()))
                if not self.stop.is_set():
                    refresh_listings(self.root, mints, int(time.time()))
        else:
            refresh_markets(self.root, rows, int(time.time()), stopped=self.interrupted,
                            concurrent_primary=True, source=self.source)

    def _run(self):
        while not self.stop.is_set():
            try:
                self._preserve()
                if not self.interrupted():
                    self.run_once()
            except Exception as ex:
                logging.getLogger(__name__).warning('Public coverage retry (%s)',type(ex).__name__)
            self.wake.wait(60)

    def __enter__(self):
        self.thread = Thread(target=self._run,daemon=True,name='frank-public-'+('categories' if self.categories else 'usd'))
        self.thread.start()
        return self

    def __exit__(self,*exc):
        self.stop.set()
        self.wake.set()
        self.thread.join()

def market_pending(root, second):
    """Stop UI retries on completed windows, including confirmed empty/conflicting seconds."""
    pending = False

    def check(venue, cached_only=False):
        nonlocal pending
        value = _lookup(root, venue, second)
        if value is None and (not cached_only or _file(root, venue, second).exists()):
            pending = True
        return value

    _resolve(root, second, check)
    return pending
