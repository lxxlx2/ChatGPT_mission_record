"""Supplementary display-only categories. All requests are public directories.

Solana identity always comes from the platform map. A symbol alone is never
a join key. Market quotes in category pages are deliberately not consumed.
"""
from collections import defaultdict
from functools import lru_cache
import gzip
import hashlib
import io
from itertools import count
from pathlib import Path
from urllib.error import HTTPError

from ..signals.buy_admission import EXCLUDED_MINTS, exact_mint
from ..signals.category_capture import _retry_after
from ..signals.category_evidence import merge_category_assets
from ..signals.runtime_io import parse_unique_json
from .frank_public_labels import (_DAY, _FAILURES, _LIMIT, _classify, _encode, _fetch,
                                  _read, _retry_at, _save, _strings)

MAP = "https://api.coingecko.com/api/v3/coins/list?include_platform=true"
SPOT = "https://api.mexc.com/api/v3/exchangeInfo"
CATEGORY = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd"
            "&category=solana-meme-coins&order=market_cap_desc&per_page=250&page=")
_CATEGORIES = {"page": CATEGORY, "meme": CATEGORY.replace("solana-meme-coins", "meme-token")}


def _json(raw):
    return parse_unique_json(raw, require_dict=False, duplicate_error=(ValueError, "duplicate key"))


def _url(key):
    if key == "platforms":
        return MAP
    if key == "spot":
        return SPOT
    kind, _, page = key.partition("-")
    if kind in _CATEGORIES and page.isascii() and page.isdecimal() and not page.startswith("0"):
        return _CATEGORIES[kind] + page
    raise ValueError("INVALID_DIRECTORY")


def _parse(key, body):
    data = _json(body)
    if key == "spot":
        entries = data["symbols"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("INVALID_EXCHANGE_INFO")
        by_mint, by_asset = defaultdict(list), defaultdict(set)
        for row in entries:
            mint, asset = row["contractAddress"], row["baseAsset"]
            if not isinstance(mint, str) or not isinstance(asset, str) or not asset:
                raise ValueError("INVALID_SPOT_CONTRACT")
            if not mint:
                continue
            sym = asset.casefold()
            by_asset[sym].add(mint)
            if row.get("status") == "1" and row.get("isSpotTradingAllowed") is True:
                by_mint[mint].append((sym, _strings(row["conceptPlates"])))
        result = {}
        for mint, pairs in by_mint.items():
            sym = pairs[0][0]
            if by_asset[sym] == {mint} and all(symbol == sym for symbol, _ in pairs):
                tags = set.union(*(tags for _, tags in pairs))
                result[mint] = (sym, "MEME" in tags, bool(tags & {"Stablecoins", "Liquid Staking"}))
        return result
    if not isinstance(data, list) or (not data if key == "platforms" else len(data) > 250):
        raise ValueError("INVALID_CATEGORY_DIRECTORY")
    seen, identities, ambiguous = set(), {}, set()
    for row in data:
        ident, symbol = row["id"], row["symbol"]
        if not isinstance(ident, str) or not ident or ident in seen or not isinstance(symbol, str):
            raise ValueError("INVALID_LISTING_ID")
        seen.add(ident)
        if key == "platforms":
            mint = row["platforms"].get("solana")
            if mint:
                if mint in identities:
                    ambiguous.add(mint)
                identities[mint] = ident, symbol.casefold()
        else:
            identities[ident] = symbol.casefold()
    for mint in ambiguous:
        del identities[mint]
    return identities


def _capture(key, raw, now):
    if not isinstance(raw, bytes) or len(raw) > _LIMIT:
        raise ValueError("INVALID_DIRECTORY_SIZE")
    return _encode(dict(key=key, url=_url(key), body=raw.decode("utf8"),
                        sha256=hashlib.sha256(raw).hexdigest(), observed_at=now))


@lru_cache(maxsize=32)
def _decode(key, raw):
    receipt = _json(raw)
    body = receipt["body"].encode("utf8")
    ts = receipt["observed_at"]
    if (receipt["key"] != key or receipt["url"] != _url(key) or type(ts) is not int or ts <= 0
            or len(body) > _LIMIT or hashlib.sha256(body).hexdigest() != receipt["sha256"]):
        raise ValueError("INVALID_DIRECTORY_RECEIPT")
    return ts, _parse(key, body), receipt["sha256"]


def _join(key, platforms, listing, mints):
    observed, mapping, map_hash = platforms
    at, labels, label_hash = listing
    # Category pages identify a project by ID, which can migrate to a new
    # mint. A page predating the map cannot label the new address. MEXC
    # supplies its own exact contract address. Apply this on proof replay too.
    if abs(at - observed) > _DAY or (key != "spot" and at < observed):
        return {}
    assets = {}
    for mint in mints:
        if mint not in mapping or mint in EXCLUDED_MINTS or not exact_mint(mint):
            continue
        ident, sym = mapping[mint]
        if key == "spot":
            symbol, positive, negative = labels.get(mint, (None, False, False))
        else:
            symbol, positive, negative = labels.get(ident), True, False
        if sym and sym == symbol and (positive or negative):
            source = f"{_url(key)}#platforms={map_hash}&labels={label_hash}"
            _classify(assets, mint, positive, negative, source, max(at, observed))
    return assets


@lru_cache(maxsize=12)
def _replay(raw):
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as src:
        body = src.read(4 * _LIMIT + 1)
    if len(body) > 4 * _LIMIT:
        raise ValueError("LARGE_CATEGORY_PROOF")
    pair = _json(body)
    key = pair["key"]
    if key == "platforms":
        raise ValueError("MISSING_CATEGORY_DIRECTORY")
    return _join(key, _decode("platforms", pair["map"].encode()),
                 _decode(key, pair["listing"].encode()), _strings(pair["scope"]))


_ERRORS = _FAILURES + (KeyError,)


def read_listings(root, now):
    """A later delisting or a truncated refresh cannot erase a valid pair."""
    assets = {}
    for path in sorted((Path(root) / "listings").glob("*.proof")):
        try:
            raw = _read(path)
            if path.stem != hashlib.sha256(raw).hexdigest():
                continue
            merge_category_assets(assets, {m: a for m, a in _replay(raw).items() if a.observed_at <= now})
        except _ERRORS:
            continue
    return assets


def refresh_listings(root, mints, now, fetch=None):
    """Reuse daily pages across all pending rows. Advance one CG request per tick."""
    mints = {m for m in mints if exact_mint(m) and m not in EXCLUDED_MINTS}
    if not mints:
        return
    folder = Path(root) / "listings"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fetch = fetch or _fetch

    def acquire(key):
        path = folder / (key + ".cache")
        retry = folder / ("mexc.retry" if key == "spot" else "cg.retry")
        if path.exists():
            try:
                raw = _read(path)
                receipt = _decode(key, raw)
                if now - _DAY < receipt[0] <= now:
                    return raw, receipt
            except _ERRORS:
                pass
        if _retry_at(retry) > now:
            return None
        try:
            _save(retry, now + 60)
            raw = _capture(key, fetch(_url(key)), now)
            receipt = _decode(key, raw)
            _save(path, raw)
            return raw, receipt
        except _ERRORS as error:
            wait = _retry_after(error.headers, lambda: now) if isinstance(error, HTTPError) else 0
            _save(retry, now + max(300, wait or 0))
            return None

    platforms = acquire("platforms")
    if not platforms or not mints.intersection(platforms[1][1]):
        return
    # Only archive evidence that changes a watched mint. Never record a verdict
    # without retaining the original pair needed to re-derive it on read.
    known = read_listings(root, now)

    def publish(key, listing):
        assets = _join(key, platforms[1], listing[1], mints)
        changed = sorted(m for m, a in assets.items() if known.get(m) != a)
        if changed:
            pair = dict(key=key, scope=changed, map=platforms[0].decode(), listing=listing[0].decode())
            raw = gzip.compress(_encode(pair), mtime=0)
            _save(folder / (hashlib.sha256(raw).hexdigest() + ".proof"), raw)
            merge_category_assets(known, assets)

    spot = acquire("spot")
    if spot:
        publish("spot", spot)
    # Both lists use project IDs. The wider category still needs the same
    # Solana map and symbol. Shared CG cooldown advances one page per tick.
    for kind in _CATEGORIES:
        for number in count(1):
            key = f"{kind}-{number}"
            listing = acquire(key)
            if not listing:
                return
            publish(key, listing)
            if len(listing[1][1]) < 250:
                break
