"""Rebuild original V1 trigger and channel expectations from a private Frank backup.

Only the archived, single-target USDC route profile is supported. This is not a
trading classifier. Reject unsupported activity rather than treating it as a
negative control. The saved signature index bounds the universe, not upstream
completeness. No current categories, model states, or network requests.
"""
import argparse
from collections import Counter
from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import sqlite3

from mission_agent.frank.archive import publish
from mission_agent.frank.parser import ParsedTransaction
from mission_agent.hashing import digest
from mission_agent.mission_control.archived_wallet_facts import _bound_transaction
from mission_agent.signals.historical_notifications import compare_notifications
from mission_agent.signals.policy import POLICY_SHA256, USDC
from mission_agent.signals.reconciliation import _snapshot
from mission_agent.signals.runtime_io import parse_unique_json, read_regular_file_bytes
from mission_agent.signals.signal_replay import Exchange, predict_signals

_POLICY = Path(__file__).resolve().parents[1] / "config/frank_local_signal_v1.json"
_WSOL = "So11111111111111111111111111111111111111112"
_QUOTES = {USDC, _WSOL,
           "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}
_ROUTERS = {"DF1ow4tspfHX9JwWJsAb9epbkA8hmpSEAtxXy1V27QBH",
            "proVF4pMXVaYqmy4NjniPh4pqKNfMmsihgd4wdkCX3u",
            "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"}


def _json(path):
    return parse_unique_json(read_regular_file_bytes(path, max_bytes=1_048_576), reject_nonfinite=True)


def _reference_leg(row, tx, keys, counts):
    wallet = row["wallet"]
    original = tx if isinstance(tx, ParsedTransaction) else ParsedTransaction(tx)
    msg, meta = original.message, original.meta
    if msg["accountKeys"][keys.index(wallet)]["signer"] is False:
        counts["unsigned"] += 1
        return None
    if msg["accountKeys"][keys.index(wallet)]["signer"] is not True:
        raise ValueError("UNKNOWN_SIGNER")
    if meta["err"] is not None:
        counts["failed"] += 1
        return None
    accounts, delta, transfers, precision_by_mint = {}, Counter(), [], {}
    for field, sign in (("preTokenBalances", -1), ("postTokenBalances", 1)):
        found = set()
        for bal in meta[field]:
            index = bal["accountIndex"]
            if type(index) is not int or not 0 <= index < len(keys) or index in found:
                raise ValueError("INVALID_TOKEN_ACCOUNT_INDEX")
            found.add(index)
            if bal.get("owner") != wallet:
                continue
            info = bal["uiTokenAmount"]
            key = keys[bal["accountIndex"]]
            pair = bal["mint"], info["decimals"]
            mint, dp = pair
            if (type(dp) is not int or not 0 <= dp <= 255 or (mint == USDC and dp != 6)
                    or precision_by_mint.setdefault(mint, dp) != dp
                    or not isinstance(info["amount"], str) or not info["amount"].isdigit()):
                raise ValueError("INVALID_TOKEN_UNITS")
            if accounts.setdefault(key, pair) != pair:
                raise ValueError("TOKEN_ACCOUNT_REUSED")
            delta[pair[0]] += sign * Decimal(info["amount"]).scaleb(-pair[1])
    for (index, inner), ix in original.instructions:
        item = ix.get("parsed")
        if (ix.get("program") != "spl-token" or not isinstance(item, dict)
                or item.get("type") not in ("transfer", "transferChecked")):
            continue
        move = item["info"]
        source, dest = move["source"], move["destination"]
        if (source in accounts) == (dest in accounts):
            continue
        mint, precision = accounts.get(source, accounts.get(dest))
        token = move.get("tokenAmount", move)
        if move.get("mint", mint) != mint or token.get("decimals", precision) != precision:
            raise ValueError("TRANSFER_IDENTITY_CONFLICT")
        if not isinstance(token["amount"], str) or not token["amount"].isdigit():
            raise ValueError("INVALID_TRANSFER_UNITS")
        amount = Decimal(token["amount"]).scaleb(-precision)
        transfers.append((index if inner >= 0 else None, mint, -amount if source in accounts else amount))
    targets = [m for m in delta if m not in _QUOTES and delta[m]]
    if not targets:
        if any(m not in _QUOTES for _, m, _ in transfers):
            raise ValueError("UNRESOLVED_ZERO_NET_ROUTE")
        counts["no_target"] += 1
        return None
    groups = {idx for idx, m, _ in transfers if m in targets}
    if len(groups) != 1 or None in groups:
        raise ValueError("UNRESOLVED_ROUTER")
    index, = groups
    if msg["instructions"][index]["programId"] not in _ROUTERS:
        raise ValueError("UNSUPPORTED_ROUTER")
    # A simultaneous debit of a second quote currency is not a USDC price.
    if any(delta[q] for q in _QUOTES - {USDC}):
        # Closing the signer's pre-existing WSOL account can return the
        # previous inventory as native SOL. Require the exact native credit
        # and a flat WSOL transfer balance inside the route.
        closed = [ix["parsed"]["info"] for _, ix in original.instructions
                  if ix.get("program") == "spl-token" and isinstance(ix.get("parsed"), dict)
                  and ix["parsed"].get("type") == "closeAccount"]
        w = keys.index(wallet)
        if (len(closed) != 1 or closed[0]["owner"] != wallet or closed[0]["destination"] != wallet
                or accounts.get(closed[0]["account"]) != (_WSOL, 9)
                or meta["postBalances"][keys.index(closed[0]["account"])] != 0
                or any(delta[q] for q in _QUOTES - {USDC, _WSOL})
                or delta[_WSOL] >= 0 or sum(v for _, q, v in transfers if q == _WSOL)
                or meta["postBalances"][w] - meta["preBalances"][w] != -delta[_WSOL].scaleb(9)):
            raise ValueError("UNRESOLVED_MIXED_QUOTES")
        counts["closed_wsol_refund"] += 1
    terminal = []
    for mint in targets:
        movements = [a for _, m, a in transfers if m == mint]
        if not movements or delta[mint] * sum(movements) <= 0:
            raise ValueError("INCONSISTENT_TARGET")
        # Token-2022 credits may be reduced in transit. The V1 position is
        # the observed post-minus-pre delta, never the larger gross transfer.
        if delta[mint] != sum(movements):
            if not 0 < delta[mint] < sum(movements):
                raise ValueError("INCONSISTENT_TARGET_UNITS")
            counts["net_credit_below_transfer"] += 1
        if min(movements) < 0 < max(movements):
            if not (delta[mint] > 0 and sum(movements) == delta[mint]):
                raise ValueError("UNRESOLVED_MIXED_ROUTE")
            # Retained bridge dust is not a second independently priced buy.
            counts["retained_bridge"] += 1
        else:
            terminal.append(mint)
    if len(terminal) != 1:
        raise ValueError("UNRESOLVED_MULTIPLE_TERMINALS")
    mint, = terminal
    units = delta[mint]
    inner = sum(v for i, m, v in transfers if i == index and m == USDC)
    outside = [v for i, m, v in transfers if i != index and m == USDC]
    if not inner and not delta[USDC] and units < 0 and keys[0] == wallet and (
            meta["postBalances"][0] > meta["preBalances"][0]):
        counts["native_sale"] += 1
        amount = None
    elif (units * inner < 0 and units * delta[USDC] < 0 and inner + sum(outside) == delta[USDC]
          and all(x <= 0 for x in outside)):
        # V1 uses wallet net USDC, not a current USD conversion or pro-rated fee.
        amount = abs(delta[USDC]) if len(targets) == 1 else None
    else:
        raise ValueError("UNRESOLVED_QUOTE")
    counts["buys" if units > 0 else "sales"] += 1
    return Exchange(row["sig"], mint, row["slot"], row["at"], units, amount)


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
