"""Address-bound, display-only Meme evidence. No access to Scanner or mail.

Coinpaprika links two public directories by ID. Coinranking's directory is
discovery only: a positive needs the actual coin detail, including both its
Solana address and its Meme tag. No request sends a wallet, Mint or signature.
"""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import gzip
import hashlib
import io
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import tempfile
import time
import zlib
from urllib.error import HTTPError
from urllib.request import Request

from ..signals.buy_admission import Asset, EXCLUDED_MINTS, exact_mint
from ..signals.category_capture import _open, _retry_after
from ..signals.category_evidence import _CONFLICT, _regular_file, merge_category_assets
from ..signals.runtime_io import parse_unique_json

_DAY = 86400
_LIMIT = 8 * 1024 * 1024
_PAPRIKA = {
    "cp-contracts": "https://api.coinpaprika.com/v1/contracts/sol-solana",
    "cp-tags": "https://api.coinpaprika.com/v1/tags?additional_fields=coins",
}
_RANK = "https://api.coinranking.com/v2/"
_LIST = _RANK + "coins?tags%5B%5D=meme&limit=100"
_NEGATIVE = {"stablecoin", "stablecoins", "liquid-staking-tokens-lst", "liquid-staking-tokens"}
_FAILURES = (OSError, ValueError, TypeError, AttributeError, RecursionError, HTTPException, EOFError, zlib.error)


def _url(key):
    if key in _PAPRIKA:
        return _PAPRIKA[key]
    if key == "coinranking":
        return _LIST
    if re.fullmatch(r"cr-page[1-9][0-9]*00", key):
        return _LIST + "&offset=" + key[7:]
    if re.fullmatch(r"cr-coin-[A-Za-z0-9_-]{1,80}", key):
        return _RANK + "coin/" + key[8:]
    raise ValueError("INVALID_PUBLIC_CATALOGUE_KEY")


def _strings(values):
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError("INVALID_PUBLIC_CATALOGUE_LIST")
    return set(values)


def _addresses(row):
    return {s[7:] for s in _strings(row.get("contractAddresses")) if s.startswith("solana/")}


def _validate(key, raw):
    data = parse_unique_json(raw, require_dict=False, duplicate_error=(ValueError, "duplicate JSON key"))
    if key in _PAPRIKA:
        if not isinstance(data, list) or not data or not all(
                isinstance(row.get("id"), str) and row["id"] for row in data):
            raise ValueError("INVALID_PAPRIKA_DIRECTORY")
        if key == "cp-contracts":
            if not all(isinstance(r.get("address"), str) and isinstance(r.get("type"), str)
                       and type(r.get("active")) is bool for r in data):
                raise ValueError("INVALID_PAPRIKA_CONTRACT")
            return data
        tags = {r["id"]: _strings(r.get("coins", [])) for r in data}
        if (len(tags) != len(data) or not {"meme-coin", "sol-token"} <= set(tags)
                or any("coins" not in r for r in data if r["id"] in {"meme-coin", "sol-token"})):
            raise ValueError("INVALID_PAPRIKA_TAXONOMY")
        return tags
    if data.get("status") != "success" or not isinstance(data.get("data"), dict):
        raise ValueError("INVALID_COINRANKING_RESPONSE")
    data = data["data"]
    if key.startswith("cr-coin-"):
        row = data.get("coin")
        if row.get("uuid") != key[8:] or len(_addresses(row)) != 1:
            raise ValueError("INVALID_COINRANKING_IDENTITY")
        _strings(row.get("tags"))
        return row
    count = data.get("stats", {}).get("total")
    coins = data.get("coins")
    if type(count) is not int or count < 0 or not isinstance(coins, list) or len(coins) > 100:
        raise ValueError("INVALID_COINRANKING_PAGE")
    for row in coins:
        _url("cr-coin-" + row.get("uuid"))
        _addresses(row)
    return data


@dataclass(frozen=True)
class _Receipt:
    data: object
    observed_at: int
    digest: str
    scope: frozenset[str] | None


def _record(key, raw, now):
    if not isinstance(raw, bytes) or len(raw) > _LIMIT:
        raise ValueError("INVALID_CATALOGUE_BYTES")
    _validate(key, raw)
    return dict(url=_url(key), observed_at=now, body=raw.decode("utf-8"),
                sha256=hashlib.sha256(raw).hexdigest())


@lru_cache(maxsize=24)
def _decode(stem, raw):
    # Key by complete bytes. Replacing or corrupting any capture invalidates
    # the cache even on filesystems with coarse modification timestamps.
    records = parse_unique_json(raw, require_dict=False, duplicate_error=(ValueError, "duplicate JSON key"))
    if not isinstance(records, dict) or set(records) != (set(_PAPRIKA) if stem == "cp" else {stem}):
        raise ValueError("INVALID_CATALOGUE_CONTENTS")
    result = {}
    for key, record in records.items():
        body = record.get("body").encode("utf-8")
        digest = hashlib.sha256(body).hexdigest()
        at = record.get("observed_at")
        if (record.get("url") != _url(key) or digest != record.get("sha256") or
                type(at) is not int or at <= 0 or len(body) > _LIMIT):
            raise ValueError("INVALID_CATALOGUE_RECEIPT")
        scope = frozenset(_strings(record["scope"])) if "scope" in record else None
        result[key] = _Receipt(_validate(key, body), at, digest, scope)
    if stem == "cp" and abs(result["cp-contracts"].observed_at - result["cp-tags"].observed_at) > _DAY:
        raise ValueError("PAPRIKA_PAIR_TOO_FAR_APART")
    return result


def _read(path):
    with open(path, "rb", opener=_regular_file) as handle:
        raw = handle.read(4 * _LIMIT + 1)
    if len(raw) > 4 * _LIMIT:
        raise ValueError("CATALOGUE_CAPTURE_TOO_LARGE")
    return raw


def _load(folder, now):
    records, invalid = {}, []
    for path in folder.glob("*.capture"):
        try:
            item = _decode(path.stem, _read(path))
            if any(r.observed_at > now for r in item.values()):
                raise ValueError("FUTURE_PUBLIC_CATEGORY")
            if path.stem not in ("cp-tags", "cp-contracts"):
                records.update(item)
        except _FAILURES:
            invalid.append(path)
    return records, invalid


def _matches(rows, mints):
    by_id, by_mint = defaultdict(set), defaultdict(set)
    for mint, ident in rows:
        by_id[ident].add(mint)
        by_mint[mint].add(ident)
    return {mint: ident for mint, ids in by_mint.items() if len(ids) == 1
            and (mints is None or mint in mints) and mint not in EXCLUDED_MINTS
            for ident in ids if len(by_id[ident]) == 1 and exact_mint(mint)}


def _ranking_matches(receipts, mints):
    return _matches(((addr, row["uuid"]) for key, r in receipts.items()
                     if key == "coinranking" or key.startswith("cr-page")
                     for row in r.data["coins"] for addr in _addresses(row)), mints)


def _classify(results, mint, positive, negative, source, observed, name=None):
    if not positive and not negative:
        return
    if positive and negative:
        status, source = "PENDING", _CONFLICT
    else:
        status = "VERIFIED_MEME" if positive else "EXCLUDED"
    merge_category_assets(results, {mint: Asset(status, source, observed, name)})


def _paprika(records, requested=None):
    if "cp-tags" not in records:
        return {}
    contracts, tags = records["cp-contracts"], records["cp-tags"]
    if tags.scope is not None:
        requested = tags.scope if requested is None else tags.scope & requested
    active = [r for r in contracts.data if r["active"]]
    matches = _matches(((r["address"], r["id"]) for r in active), requested)
    kinds = defaultdict(set)
    for row in active:
        kinds[row["address"]].add(row["type"])
    assets = {}
    for mint, ident in matches.items():
        # The Solana directory also labels some contracts "Other".
        # Require the independent Solana taxonomy tag for these entries.
        if not (kinds[mint] == {"SPL"} or kinds[mint] == {"Other"} and ident in tags.data["sol-token"]):
            continue
        _classify(assets, mint, ident in tags.data["meme-coin"],
                  any(ident in tags.data.get(tag, ()) for tag in _NEGATIVE),
                  f'{_url("cp-contracts")}#id={ident}&contracts={contracts.digest}&tags={tags.digest}',
                  max(contracts.observed_at, tags.observed_at))
    return assets


@lru_cache(maxsize=16)
def _retained(raw):
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
        body = compressed.read(4 * _LIMIT + 1)
    if len(body) > 4 * _LIMIT:
        raise ValueError("CATALOGUE_CAPTURE_TOO_LARGE")
    return _paprika(_decode("cp", body))


def _history(folder, now):
    assets, invalid = {}, 0
    for path in folder.glob("*.capture.gz"):
        try:
            raw = _read(path)
            if path.name != hashlib.sha256(raw).hexdigest() + ".capture.gz":
                raise ValueError("INVALID_RETAINED_CATALOGUE")
            merge_category_assets(assets, {m: a for m, a in _retained(raw).items() if a.observed_at <= now})
        except _FAILURES:
            invalid += 1
    return assets, invalid


def read_catalog(root, mints=None, *, as_of=None):
    """Read verified local receipts only. Missing or ambiguous evidence stays unknown."""
    folder = Path(root) / "labels"
    now = int(time.time()) if as_of is None else as_of
    records, _ = _load(folder, now)
    requested = None if mints is None else set(mints)
    assets, _ = _history(folder, now)
    from .frank_listing_labels import read_listings
    merge_category_assets(assets, read_listings(root, now))
    merge_category_assets(assets, _paprika(records, requested))
    for key, detail in records.items():
        if not key.startswith("cr-coin-"):
            continue
        # The detail itself binds a unique Solana address and explicit tag.
        # Subsequent changes in today's ranking do not invalidate that receipt.
        mint, = _addresses(detail.data)
        if not exact_mint(mint) or mint in EXCLUDED_MINTS:
            continue
        tags = _strings(detail.data["tags"])
        name = detail.data.get("name")
        _classify(assets, mint, bool(tags & {"meme", "solana-meme"}), bool(tags & _NEGATIVE),
                  _url(key) + "#sha256=" + detail.digest, detail.observed_at,
                  name.strip() if isinstance(name, str) and 0 < len(name.strip()) <= 80 else None)
    # Only expand positive coverage. A lone negative in a new directory
    # must not remove an existing buy or stop its existing recheck route.
    return {m: a for m, a in assets.items()
            if a.status != "EXCLUDED" and (requested is None or m in requested)}


def audit_catalog(root):
    folder = Path(root) / "labels"
    now = int(time.time())
    records, invalid = _load(folder, now)
    prior, malformed = _history(folder, now)
    return dict(receipts=len(records), invalid=len(invalid)+malformed, retained=len(prior),
                quarantined=len(list(folder.glob("*.bad-*"))))


def _encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def _save(path, obj):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(obj if isinstance(obj, bytes) else _encode(obj))
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name, path)


def _publish_pair(folder, records, pair, scope):
    # Only archive when prior evidence for an observed Mint would disappear.
    # Preserve both original responses, never promote a hand-copied verdict.
    path = folder / "cp.capture"
    pair["cp-tags"]["scope"] = sorted(scope)
    old = _paprika(records)
    new = _paprika(_decode("cp", _encode(pair)))
    removed = [m for m, a in old.items() if m not in new or a.status != new[m].status]
    if removed:
        prior = json.loads(_read(path))
        prior["cp-tags"]["scope"] = sorted(removed)
        archive = gzip.compress(_encode(prior), mtime=0)
        _save(folder / (hashlib.sha256(archive).hexdigest() + ".capture.gz"), archive)
    _save(path, pair)


def _fetch(url):
    with _open(Request(url, headers={"Accept": "application/json"}), timeout=12) as response:
        if response.geturl() != url or response.status != 200:
            raise ValueError("UNEXPECTED_CATALOGUE_RESPONSE")
        return response.read(_LIMIT + 1)


def _retry_at(path):
    try:
        return int(_read(path))
    except (OSError, ValueError):
        return 0


def _ranking_request(folder, records, mints, now):
    def due(key):
        return key not in records or records[key].observed_at <= now - _DAY

    # A broken middle page must not block later offsets or an independently
    # verifiable detail. Keep the shared provider cooldown for every request.
    total = records["coinranking"].data["stats"]["total"] if "coinranking" in records else 0
    pending = []
    for offset in range(0, max(total, 1), 100):
        key = "cr-page" + str(offset) if offset else "coinranking"
        if due(key):
            retry_at = _retry_at(folder / (key + ".retry"))
            if not retry_at:
                return key
            if retry_at <= now:
                pending.append((retry_at, key))
    # One failing UUID must not indefinitely occupy the first detail slot.
    # After the shared cooldown, try fresh matches then the oldest retry.
    for uuid in _ranking_matches(records, mints).values():
        key = "cr-coin-" + uuid
        if due(key):
            retry_at = _retry_at(folder / (key + ".retry"))
            if retry_at <= now:
                pending.append((retry_at, key))
    return min(pending)[1] if pending else None


def refresh_catalog(root, mints, now, fetch=None):
    """Drive one background tick. Persist partial work, rate limits and bad bytes."""
    mints = {m for m in mints if exact_mint(m) and m not in EXCLUDED_MINTS}
    if not mints:
        return
    fetch = fetch or _fetch
    folder = Path(root) / "labels"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    records, invalid = _load(folder, now)
    for path in invalid:
        os.replace(path, path.with_suffix(".bad-" + str(time.time_ns())))
    for provider in ("cp", "cr"):
        retry = folder / (provider + ".retry")
        if _retry_at(retry) > now:
            continue
        key = None
        try:
            if provider == "cp":
                known = records["cp-tags"].scope if "cp-tags" in records else None
                # Older captures applied to the entire catalogue. Preserve their
                # positive matches when narrowing future reads to known mints.
                scope = mints.union(_paprika(records) if known is None else known)
                if "cp-tags" in records and records["cp-contracts"].observed_at > now - _DAY:
                    if scope != known:
                        path = folder / "cp.capture"
                        pair = json.loads(_read(path))
                        pair["cp-tags"]["scope"] = sorted(scope)
                        _save(path, pair)
                    continue
                partial = folder / "cp-contracts.capture"
                # Keep the previous good pair intact until *both* new responses
                # have been validated. Reuse the first leg after a restart.
                pair = json.loads(_read(partial)) if partial.exists() else {}
                if not pair or pair["cp-contracts"]["observed_at"] <= now - _DAY:
                    pair = {"cp-contracts": _record("cp-contracts", fetch(_url("cp-contracts")), now)}
                    _save(partial, pair)
                pair["cp-tags"] = _record("cp-tags", fetch(_url("cp-tags")), now)
                _publish_pair(folder, records, pair, scope)
                partial.unlink(missing_ok=True)
            elif key := _ranking_request(folder, records, mints, now):
                # Four requests per minute across directory pages and details.
                _save(retry, now + 15)
                item = _record(key, fetch(_url(key)), now)
                if key.startswith("cr-coin-"):
                    expected = {m for m, uuid in _ranking_matches(records, mints).items() if uuid == key[8:]}
                    if _addresses(json.loads(item["body"])["data"]["coin"]) != expected:
                        raise ValueError("COINRANKING_IDENTITY_CHANGED")
                _save(folder / (key + ".capture"), {key: item})
                (folder / (key + ".retry")).unlink(missing_ok=True)
        except _FAILURES as error:
            hint = _retry_after(error.headers, lambda: now) if isinstance(error, HTTPError) else 0
            deadline = now + max(60, hint or 0)
            _save(retry, deadline)
            if key:
                # A delisted ID can wait for the next daily directory.
                if isinstance(error, HTTPError) and error.code == 404:
                    deadline = max(deadline, now + _DAY)
                _save(folder / (key + ".retry"), deadline)
