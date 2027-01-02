"""Rebuild original V1 trigger and channel expectations from a private Frank backup.

Only the archived, single-target USDC route profile is supported. This is not a
trading classifier. Reject unsupported activity rather than treating it as a
negative control. The saved signature index bounds the universe, not upstream
completeness. No current categories, model states, or network requests.
"""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from mission_agent.frank.archive import publish
from mission_agent.hashing import digest
from mission_agent.mission_control.archived_wallet_facts import _bound_transaction
from mission_agent.signals.historical_notifications import compare_notifications
from mission_agent.signals.policy import POLICY_SHA256
from mission_agent.signals.reconciliation import _snapshot
from mission_agent.signals.runtime_io import parse_unique_json, read_regular_file_bytes
from mission_agent.signals.signal_replay import _reference_leg, _WSOL, predict_signals

_POLICY = Path(__file__).resolve().parents[1] / "config/frank_local_signal_v1.json"


def _json(path):
    return parse_unique_json(read_regular_file_bytes(path, max_bytes=1_048_576), reject_nonfinite=True)


def replay(db, archive_root, legacy_archive_root, bootstrap, local_receipts):
    if (not db.execute("PRAGMA query_only").fetchone()[0] or bootstrap["mode"] != "SHADOW_DELIVERY_DISABLED"
            or bootstrap["model"]["mode"] != "DRY_RUN_ONLY" or bootstrap["model"]["policy_hash"] != POLICY_SHA256):
        raise ValueError("READ_ONLY_BACKUP_AND_V1_BOOTSTRAP_REQUIRED")
    cursor = bootstrap["cursor"]
    count = Counter()
    events, wallets, boundary, through = [], set(), False, 0
    for record in db.execute("SELECT signature AS sig,slot,wallet,person_id,block_time AS at,raw_hash AS raw_sha256 "
                             "FROM signatures ORDER BY slot,signature"):
        row = dict(record)
        wallets.add(row["wallet"])
        if len(wallets) > 1 or row["person_id"] != "frank" or type(row["at"]) is not int:
            raise ValueError("SINGLE_FRANK_WINDOW_REQUIRED")
        original, tier = _bound_transaction(archive_root, row, legacy_archive_root)
        through = max(through, row["at"])
        count[tier] += 1
        if row["slot"] <= cursor["slot"]:
            count["bootstrap"] += 1
            if (row["slot"], row["sig"], row["at"]) == (cursor["slot"], cursor["signature"], cursor["block_time"]):
                boundary = True
        event = _reference_leg(row, original, original.names, count)
        if event is not None:
            events.append(event)
    if not boundary or count["bootstrap"] != bootstrap["imported"]:
        raise ValueError("UNBOUND_BOOTSTRAP")
    predictions = predict_signals(events, policy_path=_POLICY, through=through)
    # The reference is complete before any actual signal, link or queue is read.
    reference_hash = digest(predictions)
    receipts = [_json(path) for path in local_receipts.glob("*.json")]
    report = compare_notifications(db, predictions, dry_through=cursor["block_time"], local_receipts=receipts)
    return dict(**report, counts=dict(count), reference_hash=reference_hash, predictions=predictions,
                policy_sha256=POLICY_SHA256, scope="ARCHIVED_V1_ONLY_UPSTREAM_NOT_VERIFIED")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "archive-root", "bootstrap", "local-receipts", "private-report"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--legacy-archive-root", type=Path)
    parser.add_argument("--snapshot-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        _snapshot(args.snapshot, args.snapshot_sha256)
        with closing(sqlite3.connect(args.snapshot.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            result = replay(db, args.archive_root, args.legacy_archive_root, _json(args.bootstrap), args.local_receipts)
        _snapshot(args.snapshot, args.snapshot_sha256)
        result["snapshot_sha256"] = args.snapshot_sha256
        publish(args.private_report, json.dumps(result, indent=2, sort_keys=True).encode())
    except (OSError, TypeError, ValueError, KeyError, IndexError, AttributeError, RecursionError, ArithmeticError, sqlite3.Error):
        print(json.dumps(dict(status="INVALID_INPUT_OR_UNSUPPORTED_ARCHIVE")))
        return 2
    print(json.dumps({k: v for k, v in result.items() if k not in ("checks", "predictions")}, sort_keys=True))
    return 0 if result["status"] == "MATCHED_ARCHIVED_V1" else 1


if __name__ == "__main__":
    raise SystemExit(main())
