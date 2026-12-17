"""Display-only USDC -> USDT -> USD conversions from two complete spot windows."""
from collections import Counter
from contextlib import suppress
from decimal import Decimal
from fractions import Fraction
import hashlib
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
                                            capture_url, observe_usd_tick)
from ..signals.reconciliation import _unique_pairs
from .frank_usd_source import _NoRedirects, _read_response, _retry_after

DIRECTORY = 'frank-public-coverage-v1'
_CONFLICT = 'IN_SECOND_PRICES_DISAGREE'
_MISS = 'NO_TRADE_IN_SECOND'
_FULL = 'SOURCE_WINDOW_SATURATED'
_VENUES = ('Binance', 'Coinbase', 'Kraken')


def market_url(venue, second):
    _second(second)
    if venue == 'Binance':
        return ('https://data-api.binance.vision/api/v3/aggTrades?symbol=USDCUSDT'
                f'&startTime={second}000&endTime={second}999&limit=1000')
    if venue == 'Coinbase':
        return ('https://api.coinbase.com/api/v3/brokerage/market/products/USDT-USD/ticker'
                f'?limit=1000&start={second}&end={second+1}')
    if venue == 'Kraken':
        return capture_url('USDT', second)
    raise ValueError('UNKNOWN_VENUE')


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
    if venue == 'Kraken':
        tick = observe_usd_tick('USDT', second, url=market_url(venue, second), raw=raw)
        if tick.get('reason') in (_MISS, _CONFLICT, _FULL):
            return tick['reason']
        return _amount(tick.get('usd_per_quote_unit'))
    rows = json.loads(raw, object_pairs_hook=_unique_pairs)
    if venue == 'Coinbase':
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
        if venue == 'Binance':
            ts, trade_id = row.get('T'), row.get('a')
            if (type(ts) is not int or ts//1000 != second or type(trade_id) is not int or trade_id < 0
                    or row.get('s', 'USDCUSDT') != 'USDCUSDT'):
                raise ValueError('INVALID_PRINT')
            price, size = row.get('p'), row.get('q')
        else:
            stamp, trade_id = row.get('time'), row.get('trade_id')
            if (not isinstance(stamp, str) or not _TIMESTAMP.fullmatch(stamp)
                    or stamp[:19] != _second(second) or row.get('product_id') != 'USDT-USD'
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


def read_market(root, second):
    first = _lookup(root, 'Binance', second)
    if not isinstance(first, Fraction):
        return None
    dollars = {}
    for name in _VENUES[1:]:
        tick = _lookup(root, name, second)
        if tick == _CONFLICT:
            return None
        if isinstance(tick, Fraction):
            dollars[name] = tick
    if len(set(dollars.values())) != 1:
        return None
    name = next(iter(dollars))
    return ('USDT', first*dollars[name], ['Binance', name])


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
    def get(venue, sec):
        saved = _lookup(root,venue,sec)
        if saved is not None or stopped():
            return saved
        shared = directory/(venue+'.retry')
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
            result = install(root, venue, sec, (fetch or fetch_url)(market_url(venue, sec)))
        except HTTPError as exc:
            if exc.code in (429, 503):
                deadline = max(now+60, int(_retry_after(exc.headers or {},now)))
                _atomic(shared, str(deadline).encode())
            exc.close()
            return None
        except (ValueError, OSError, RecursionError):
            return None
        guard.unlink(missing_ok=True)
        return result
    for sec in seconds:
        if stopped():
            return
        if not isinstance(get('Binance',sec),Fraction):
            continue
        # Consult the independent USD fallback only on a miss or failed lookup.
        # Any already stored opposing print also invalidates the result on read.
        tick = get('Coinbase',sec)
        if tick is None or tick in (_MISS,_FULL):
            get('Kraken',sec)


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
    first = _lookup(root, 'Binance', second)
    if not isinstance(first, Fraction):
        return first is None
    usd = _lookup(root, 'Coinbase', second)
    return usd is None or (usd in (_MISS, _FULL) and _lookup(root, 'Kraken', second) is None)
