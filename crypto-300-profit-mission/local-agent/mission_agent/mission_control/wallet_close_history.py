"""Account lifetimes observed in hash-verified Frank archive replays.

Only a confirmed SPL close ends a lifetime. An absent balance row, a zero
balance, the signer, and the lamport recipient do not establish a close or
its holder. No lookup or state from a later snapshot is used to fill a gap.
"""
from collections import Counter, defaultdict
from itertools import groupby

from .ata_backfill import PROGRAMS
from .archived_balance_points import gap_details, owner_points


_ACCOUNT_COUNTS = (
    "observations", "both", "pre_only", "post_only", "neither", "zero_pre", "zero_post",
    "closes", "initialized_closes", "other_authority_closes", "reinitialized_after_close",
    "unexplained_pre_only", "same_slot_groups", "balance_discontinuities",
)


def _account(key, events, points, *, include_flat=False):
    wallet, account, mint, program = key
    counts = Counter(dict.fromkeys(_ACCOUNT_COUNTS, 0))
    gaps = []
    ordered = sorted(events, key=lambda e: e["slot"])
    first = previous = None
    for _, group in groupby(ordered, key=lambda e: e["slot"]):
        rows = list(group)
        if len(rows) > 1:
            counts["same_slot_groups"] += 1
            indices = [row.get("transaction_index") for row in rows]
            comparable = (all(type(i) is int and i >= 0 for i in indices)
                          and len(set(indices)) == len(indices))
            if comparable:
                rows.sort(key=lambda row: row["transaction_index"])
        else:
            comparable = True
        if not counts["observations"] and comparable:
            first = rows[0]
        if not comparable:
            previous = None
        else:
            for current in rows:
                gap = gap_details(previous, current, points, include_flat=include_flat)
                if gap:
                    gaps.append(gap)
                previous = current
        for row in rows:
            before, after = row["pre"], row["post"]
            counts["observations"] += 1
            if before is None:
                counts["neither" if after is None else "post_only"] += 1
            else:
                counts["pre_only" if after is None else "both"] += 1
                if after is None and not row["closes"]:
                    counts["unexplained_pre_only"] += 1
            counts["zero_pre"] += before == "0"
            counts["zero_post"] += after == "0"
            for close in row["closes"]:
                counts["closes"] += 1
                counts["initialized_closes"] += close["initialized_in_transaction"] is True
                counts["other_authority_closes"] += close["close_authority"] != wallet
                counts["reinitialized_after_close"] += close["reinitialized_after_close"] is True
    counts["balance_discontinuities"] = sum(bool(g["intervals"]) for g in gaps)
    return {"wallet": wallet, "account": account, "mint": mint, "program_id": program, **counts,
            "first_slot": ordered[0]["slot"], "last_slot": ordered[-1]["slot"],
            "first_signature": first and first["signature"], "first_pre": first and first["pre"],
            "last_signature": previous and previous["signature"], "last_post": previous and previous["post"],
            "balance_gaps": gaps}


class WalletCloseHistory:
    """Accumulate read_archived_fact outputs in any order; deduplicate overlapping archives."""

    def __init__(self, mints=None):
        self._mints = None if mints is None else frozenset(mints)
        self._seen = {}
        self._points = defaultdict(dict)
        self._point_identities = {}
        self._events = defaultdict(list)
        self._counts = dict.fromkeys(("missing_archives", "unresolved_archives", "failed_transactions",
                                      "pending_closes", "unattributed_closes", "unresolved_balances",
                                      "unique_successful_signatures", "duplicate_archives"), 0)

    def _selected(self, mint):
        return self._mints is None or mint in self._mints

    def add_owner_snapshot(self, raw, **binding):
        points = owner_points(raw, **binding)
        for key, point in points.items():
            earlier = self._point_identities.get((key[1], point["slot"]))
            if earlier and earlier != (key, point["decimals"], point["raw"]):
                raise ValueError("CONFLICTING_OWNER_SNAPSHOT")
        for key, point in points.items():
            self._point_identities[key[1], point["slot"]] = (key, point["decimals"], point["raw"])
            if self._selected(key[2]):
                self._points[key].setdefault(point["slot"], point)

    def add(self, replay):
        fact = replay.get("fact")
        if replay["status"] != "VERIFIED" or not fact:
            missing = replay.get("reason") == "ARCHIVE_NOT_FOUND"
            self._counts["missing_archives" if missing else "unresolved_archives"] += 1
            return
        wallet, sig, slot = fact["wallet"], fact["signature"], fact["slot"]
        digest = replay["raw_sha256"]
        if (not digest or digest != fact["source_ref"]["raw_transaction_sha256"]
                or type(slot) is not int or slot < 0):
            self._counts["unresolved_archives"] += 1
            return
        if (wallet, sig) in self._seen:
            if self._seen[wallet, sig] != (slot, digest):
                raise ValueError("CONFLICTING_ARCHIVED_TRANSACTION")
            self._counts["duplicate_archives"] += 1
            return
        self._seen[wallet, sig] = (slot, digest)
        if fact["execution_status"] != "SUCCEEDED":
            failed = fact["execution_status"] == "FAILED"
            self._counts["failed_transactions" if failed else "unresolved_archives"] += 1
            return

        # The replay's token_account_balances contains only this wallet's rows.
        # Normalization uses a zero operand for an absent side when computing a
        # delta, so only use the original presence flags for historical balances.
        events = defaultdict(lambda: dict(signature=sig, sha256=digest, slot=slot, pre=None, post=None, decimals=None, closes=[]))
        for row in fact["token_account_balances"] or []:
            if not self._selected(row["mint"]):
                continue
            if (not row.get("account") or row.get("program_id") not in PROGRAMS
                    or not (row.get("pre_observed") is True or row.get("post_observed") is True)):
                self._counts["unresolved_balances"] += 1
                continue
            event = events[wallet, row["account"], row["mint"], row["program_id"]]
            event["decimals"] = row["decimals"]
            for side in ("pre", "post"):
                if row.get(side + "_observed") is True:
                    event[side] = row[side + "_raw"]
        for close in fact["account_closures"] or []:
            if (close["status"] != "CONFIRMED" or close.get("instruction_effect") != "EXECUTED"
                    or not close.get("owner") or not close.get("mint") or close.get("program_id") not in PROGRAMS):
                if not close.get("mint"):
                    self._counts["unattributed_closes"] += 1
                if self._selected(close.get("mint")):
                    self._counts["pending_closes"] += 1
                continue
            if close["owner"] == wallet and self._selected(close["mint"]):
                events[wallet, close["account"], close["mint"], close["program_id"]]["closes"].append(close)
        self._counts["unique_successful_signatures"] += bool(events)
        for key, event in events.items():
            event["transaction_index"] = replay.get("transaction_index")
            self._events[key].append(event)

    def accounts(self):
        return [_account(key, self._events[key], self._points.get(key, {})) for key in sorted(self._events)]

    def gaps(self, *, include_flat=False):
        # Only the index checker needs equal-balance pairs. Keep amounts and
        # discontinuity counts in existing reports independent of that check.
        for key in sorted(self._events):
            account = _account(key, self._events[key], self._points.get(key, {}), include_flat=include_flat)
            identity = {k: account[k] for k in ("wallet", "account", "mint", "program_id")}
            for gap in account["balance_gaps"]:
                yield {**identity, **gap}

    def summary(self):
        totals = Counter(dict.fromkeys(_ACCOUNT_COUNTS, 0))
        mints = set()
        for key, events in self._events.items():
            row = _account(key, events, self._points.get(key, {}))
            mints.add(row["mint"])
            totals.update({field: row[field] for field in _ACCOUNT_COUNTS})
        return {"scope": "HASH_VERIFIED_LOCAL_ORIGINALS_ONLY", "full_chain_verified": False,
                "mints": len(mints), "accounts": len(self._events), **self._counts, **totals}
