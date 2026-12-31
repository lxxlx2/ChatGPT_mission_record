"""Prepare a new *Dashboard-only* receipt file from a private pending Mint list.

Offline by default. --collect stores a public CoinGecko directory and the
matching ID records. No contract lookups, scanner writes, or alert inputs.
A retry reuses completed captures in the same private staging directory.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import time
import urllib.error
import urllib.request

from mission_agent.mission_control.frank_category_index import DIRECTORY, detail_url, match_directory, parse_detail
from mission_agent.signals.buy_admission import exact_mint, EXCLUDED_MINTS
from mission_agent.signals.category_capture import write_new_sidecar
from mission_agent.signals.category_evidence import _MAX_MANIFEST_BYTES
from mission_agent.signals.runtime_io import loads_unique_json, read_confined_file_bytes, read_regular_file_bytes


def fetch(url):
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        if response.geturl() != url:
            raise ValueError("UNEXPECTED_CATEGORY_REDIRECT")
        return response.read()


def prepare(mints, folder, *, collect=False, fetch_url=fetch, sleep=time.sleep, clock=time.time):
    if not isinstance(mints, list) or not mints or not all(exact_mint(m) and m not in EXCLUDED_MINTS for m in mints):
        raise ValueError("INVALID_PENDING_MINTS")
    listing = folder / "cg-list.json"
    if collect and not listing.exists():
        raw = fetch_url(DIRECTORY)
        match_directory(loads_unique_json(raw), set(mints))
        with listing.open("xb") as f:
            f.write(raw)
    raw = read_regular_file_bytes(listing, max_bytes=32 * 1024 * 1024)
    matches = match_directory(loads_unique_json(raw), sorted(set(mints)))
    cache = folder / "cg-raw"
    if cache.is_symlink():
        raise OSError("INVALID_CATEGORY_CACHE")
    cache.mkdir(mode=0o700, exist_ok=True)
    counts = Counter()
    records = []
    for mint, key in matches.items():
        path = cache / (key + ".json")
        if collect and not path.exists():
            sleep(13)
            url = detail_url(key)
            body = fetch_url(url)
            row = dict(mint=mint, id=key, observed_at=int(clock()), url=url,
                       body=body.decode(), sha256=hashlib.sha256(body).hexdigest())
            if not parse_detail(row, int(clock())):
                raise ValueError("INVALID_COIN_RESPONSE")
            with path.open("x", encoding="utf-8") as handle:
                json.dump(row, handle, ensure_ascii=False)
        if not path.is_file():
            raise ValueError("MATCHED_RECEIPT_MISSING")
        row = loads_unique_json(read_confined_file_bytes(folder, (cache.name,), path.name,
                                                         max_bytes=_MAX_MANIFEST_BYTES))
        detail = parse_detail(row, int(clock()))
        if not detail or detail[0] != mint or row["id"] != key:
            raise ValueError("WRONG_COIN_RESPONSE")
        records.append(row)
        counts[detail[1].status] += 1
    counts["NO_UNIQUE_DIRECTORY_MATCH"] = len(set(mints)) - len(matches)
    return dict(version=1, directory=DIRECTORY, directory_sha256=hashlib.sha256(raw).hexdigest(),
                records=records), dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pending", type=Path, required=True, help="JSON array of pending Solana mints")
    parser.add_argument("--private-stage", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--collect", action="store_true", help="fetch missing public directory and ID receipts")
    args = parser.parse_args()
    root = args.private_stage
    if root.is_symlink() or not root.is_dir() or root.stat().st_mode & 0o077 or args.output.exists():
        parser.error("Use a private staging directory and a new output file.")
    try:
        mints = loads_unique_json(read_regular_file_bytes(args.pending, max_bytes=_MAX_MANIFEST_BYTES))
        doc, counts = prepare(mints, root, collect=args.collect)
        write_new_sidecar(args.output, doc)
    except urllib.error.HTTPError as exc:
        print(json.dumps({"status": "INCOMPLETE", "http": exc.code, "retry_after": exc.headers.get("Retry-After")}))
        return 2
    except (ValueError, OSError):
        print(json.dumps({"status": "INCOMPLETE"}))
        return 2
    print(json.dumps({"status": "STAGED", "mints": counts}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
