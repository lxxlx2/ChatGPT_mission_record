"""Display-only USDC conversions from independent, exact-second spot windows."""
from collections import Counter
from contextlib import suppress
from decimal import Decimal
from fractions import Fraction
import hashlib
from http.client import HTTPException
import json
import logging
import os
from pathlib import Path
import re
import tempfile
from threading import Event, Thread
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from ..signals.historical_usd_tick import (_DECIMAL, _MAX_CAPTURE, _TIMESTAMP, _second,
                                            bridge_url, capture_url, observe_bridge_tick, observe_usd_tick)
from ..signals.reconciliation import _unique_pairs
from .frank_usd_source import _NoRedirects, _read_response, _retry_after

DIRECTORY = 'frank-public-coverage-v1'
_CONFLICT = 'IN_SECOND_PRICES_DISAGREE'
_MISS = 'NO_TRADE_IN_SECOND'
_FULL = 'SOURCE_WINDOW_SATURATED'
_VENUES = ('Binance', 'Coinbase', 'Kraken')
_BRIDGES = ('BTC', 'ETH', 'SOL')


def _instrument(venue):
    # Preserve the names and bytes of the original USDT captures.
    provider, sep, asset = venue.partition('_')
    if provider == 'Binance' and asset.endswith('_USDT') and asset[:-5] in _BRIDGES:
        return provider, asset
    if provider not in _VENUES or (sep and asset not in _BRIDGES):
        raise ValueError('UNKNOWN_VENUE')
    return provider, asset or 'USDT'


def _binance_symbol(asset):
    if asset == 'USDT':
        return 'USDCUSDT'
    return asset.replace('_', '') if asset.endswith('_USDT') else asset + 'USDC'


def market_url(venue, second):
    _second(second)
    provider, asset = _instrument(venue)
    if provider == 'Binance':
        symbol = _binance_symbol(asset)
        return (f'https://data-api.binance.vision/api/v3/aggTrades?symbol={symbol}'
                f'&startTime={second}000&endTime={second}999&limit=1000')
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
    if provider == 'Kraken':
        url = market_url(venue, second)
        tick = (observe_usd_tick('USDT', second, url=url, raw=raw) if asset == 'USDT'
                else observe_bridge_tick(asset+'/USD', second, url=url, raw=raw))
        if tick.get('reason') in (_MISS, _CONFLICT, _FULL):
            return tick['reason']
        return _amount(tick.get('usd_per_quote_unit') if asset == 'USDT' else tick.get('quote_per_base'))
    rows = json.loads(raw, object_pairs_hook=_unique_pairs)
    if provider == 'Coinbase':
        if not isinstance(rows, dict) or rows.get('error') or rows.get('has_next'):
            raise ValueError('INVALID_MARKET_RESPONSE')
        rows = rows.get('trades')
    if not isinstance(rows, list):
        raise ValueError('INVALID_MARKET_RESPONSE')
    if len(rows) >= 1000:
        return _FULL
    prices, ids = set(), set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('INVALID_TRADE')
        if provider == 'Binance':
            symbol = _binance_symbol(asset)
            ts, trade_id = row.get('T'), row.get('a')
            if (type(ts) is not int or ts//1000 != second or type(trade_id) is not int or trade_id < 0
                    or row.get('s', symbol) != symbol):
                raise ValueError('INVALID_PRINT')
            price, size = row.get('p'), row.get('q')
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


def _atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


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
    _atomic(path, b'\n'.join((market_url(venue, second).encode(),hashlib.sha256(raw).hexdigest().encode(),raw)))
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


def _resolve(root, second, get):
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

    for asset in _BRIDGES:
        suffix = '_'+asset
        # USDC per asset, or USDT per asset divided by USDT per USDC.
        paths = []
        quote = get('Binance'+suffix)
        if isinstance(quote, Fraction):
            paths.append((asset, 1 / quote, ['Binance']))
        kraken = _saved_quote(root, asset, second)
        if kraken is not None:
            paths.append((asset, 1 / kraken, ['Kraken']))
        if through_usdt:
            quote = get('Binance'+suffix+'_USDT')
            if isinstance(quote, Fraction):
                paths.append(('USDT → '+asset, first / quote, ['Binance', 'Binance']))
        if paths:
            dollars = _dollars(get, suffix)
            for bridge, prefix, venues in paths:
                record(bridge, prefix, venues, dollars)
    if len(rates) > 1:
        return _CONFLICT
    return next(iter(rates.values()), None)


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


def refresh_markets(root, rows, now, fetch=None, *, stopped=lambda:False):
    """Reconstruct work from all verified buys. Save a lease before each external request."""
    if root.is_symlink() or (root/'markets').is_symlink():
        raise ValueError('INVALID_MARKET_PATH')
    seconds = dict.fromkeys(r['at'] for r in rows if r.get('currency')=='USDC' and r.get('paid')
                            and not r.get('spent_usd') and type(r.get('at')) is int
                            and 0 < r['at'] <= now-15 and (not r.get('estimated_spent_usd')
                            or (r.get('usd_estimate_venues') and market_pending(root, r['at']))))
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
        _atomic(guard,str(now+60).encode())
        try:
            raw = _existing_kraken(root, asset, sec) if provider == 'Kraken' and asset != 'USDT' else None
            if raw is None:
                raw = (fetch or fetch_url)(market_url(venue, sec))
            result = install(root, venue, sec, raw)
        except HTTPError as exc:
            if exc.code in (429, 503):
                deadline = max(now+60, int(_retry_after(exc.headers or {},now)))
                _atomic(shared, str(deadline).encode())
            exc.close()
            return None
        except (ValueError, OSError, HTTPException, RecursionError):
            return None
        guard.unlink(missing_ok=True)
        return result
    for sec in seconds:
        if stopped():
            return
        _resolve(root, sec, lambda venue, cached_only=False: get(venue, sec, cached_only=cached_only))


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
                interpret('Kraken_'+asset, sec, raw)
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
    def __init__(self, read_page, control_root, *, categories=False):
        self.read_page, self.root, self.categories = read_page, Path(control_root)/DIRECTORY, categories
        self.stop = Event()

    def run_once(self):
        scope = 'pending' if self.categories else 'verified'
        cursor, seen, rows = None, set(), []
        while not self.stop.is_set():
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
        if self.stop.is_set() or not rows:
            return
        if self.categories:
            from .frank_public_labels import refresh_catalog
            mints = {r['mint'] for r in rows if r['_history_scope'] in ('LOOKUP','RECHECK')}
            if mints:
                refresh_catalog(self.root, mints, int(time.time()))
        else:
            refresh_markets(self.root, rows, int(time.time()), stopped=self.stop.is_set)

    def _run(self):
        while not self.stop.is_set():
            try:
                self.run_once()
            except Exception as ex:
                logging.getLogger(__name__).warning('Public coverage retry (%s)',type(ex).__name__)
            self.stop.wait(60)

    def __enter__(self):
        self.thread = Thread(target=self._run,daemon=True,name='frank-public-'+('categories' if self.categories else 'usd'))
        self.thread.start()
        return self

    def __exit__(self,*exc):
        self.stop.set()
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
