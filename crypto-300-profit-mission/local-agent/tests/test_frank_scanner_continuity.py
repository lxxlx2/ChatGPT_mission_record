"""Offline tests for finalized-list drift, partial batches, and cursor-slot replay."""
import gzip
import json
from pathlib import Path

import pytest

from mission_agent.frank.rpc import WALLET
from mission_agent.meme.holder_ranks import _b58
from mission_agent.signals.classifier import classify
from mission_agent.signals.engine import Engine
from mission_agent.signals.policy import load_policy
from mission_agent.signals.scanner import Scanner
from mission_agent.signals.store import Ledger
from test_frank_multiple_buys import MINT, UNKNOWN, _purchase
from test_frank_rebuild_buys import AS_OF
from test_frank_v1 import POLICY


def row(n, slot):
    return {"signature": _b58(n.to_bytes(64, "big")), "slot": slot, "blockTime": AS_OF - 1}


SEED, ANCHOR, SAME, NEXT = row(1, 10), row(2, 12), row(3, 12), row(4, 13)


class Source:
    def __init__(self):
        self.pages = {None: [ANCHOR, SEED]}
        self.records = {}
        self.reads = []
        self.pages_read = []

    def signatures(self, before=None):
        self.pages_read.append(before)
        return self.pages[before]

    def transaction(self, sig):
        self.reads.append(sig)
        if sig in self.records:
            return self.records[sig]
        entry = next(r for entries in self.pages.values() for r in entries if r["signature"] == sig)
        return {"slot": entry["slot"], "blockTime": entry["blockTime"],
                "transaction": {"signatures": [sig]}}


def start(root, source):
    ledger = Ledger(root / "ledger.sqlite")
    if not ledger.cursor(WALLET):
        ledger.checkpoint(WALLET, SEED["signature"], SEED["slot"])
    return ledger, Scanner(ledger, {WALLET: "frank"}, root / "raw", {WALLET: source}, mode="LIVE")


def buy(entry, mints=(MINT,)):
    raw = _purchase(mints)
    raw["transaction"]["signatures"] = [entry["signature"]]
    raw["slot"] = entry["slot"]
    assert classify(entry["signature"], raw, WALLET)["classification"] == "ACTIVE_TRADE"
    return raw


def test_late_tail_does_not_move_cursor_or_repeat_after_same_slot_reordering(tmp_path):
    source = Source()
    ledger, scanner = start(tmp_path, source)
    scanner.cycle(WALLET)
    before = ledger.cursor(WALLET)
    source.pages[None] = [ANCHOR, SAME, SEED, row(9, 8)]
    assert scanner.cycle(WALLET)["new_signatures"] == 1
    assert ledger.cursor(WALLET) == before
    source.pages[None] = [SAME, ANCHOR, SEED]
    cycle = scanner.cycle(WALLET)
    assert cycle["new_signatures"] == cycle["lag_seconds"] == 0
    assert source.reads == [ANCHOR["signature"], SAME["signature"]]
    assert ledger.cursor(WALLET) == before
    assert ledger.db.execute("select count(*) from signatures").fetchone()[0] == 2
    ledger.db.close()


@pytest.mark.parametrize("size", [2, 1000])
def test_page_at_cursor_checks_next_page_without_replaying_known_signatures(tmp_path, size):
    source = Source()
    ledger, scanner = start(tmp_path, source)
    scanner.cycle(WALLET)
    source.pages = {None: [NEXT] * (size - 1) + [ANCHOR], ANCHOR["signature"]: [ANCHOR, SAME, SEED]}
    assert scanner.cycle(WALLET)["new_signatures"] == 2
    assert source.pages_read == [None, None, ANCHOR["signature"]]
    assert ledger.cursor(WALLET)["signature"] == NEXT["signature"]
    assert len(set(source.reads)) == len(source.reads) == 3
    ledger.db.close()


def test_start_fence_survives_first_advance_in_checkpoint_slot(tmp_path):
    source = Source()
    first, older = row(5, 10), row(6, 10)
    source.pages[None] = [first, SEED, older]
    ledger, scanner = start(tmp_path, source)
    assert scanner.cycle(WALLET)["new_signatures"] == 1
    ledger.db.close()
    ledger, scanner = start(tmp_path, source)
    assert scanner.cycle(WALLET)["new_signatures"] == 0
    source.pages[None] = [first, older, row(7, 9)]
    with pytest.raises(ValueError, match="CURSOR_GAP_UNRESOLVED"):
        scanner.cycle(WALLET)
    assert source.reads == [first["signature"]]
    ledger.db.close()


def test_corrupt_late_raw_never_blocks_newer_confirmed_transactions(tmp_path):
    source = Source()
    ledger, scanner = start(tmp_path, source)
    scanner.cycle(WALLET)
    source.pages[None] = [NEXT, ANCHOR, SAME, SEED]
    sig = SAME["signature"]
    raw = tmp_path / "raw" / (sig + ".json.gz")
    raw.write_bytes(b"not a raw document")
    cycle = scanner.cycle(WALLET)
    assert cycle["new_signatures"] == 1 and cycle["raw_pending"] == 1
    assert cycle["lag_seconds"] is None and cycle["status"] == "RUNNING_WITH_GAPS"
    assert ledger.cursor(WALLET)["signature"] == NEXT["signature"]
    assert sig not in source.reads and raw.read_bytes() == b"not a raw document"
    ledger.db.close()


@pytest.mark.parametrize("reordered", [True, False])
def test_active_late_trade_retains_bound_evidence_without_positions_or_deliveries(tmp_path, reordered):
    source = Source()
    ledger, scanner = start(tmp_path, source)
    model = Engine(ledger, load_policy(POLICY), dry_run=True)
    scanner.cycle(WALLET)
    model.drain()
    source.pages[None] = [SAME, ANCHOR, SEED] if reordered else [ANCHOR, SAME, SEED]
    sig = SAME["signature"]
    source.records[sig] = buy(SAME, (MINT, UNKNOWN))
    report = scanner.cycle(WALLET)
    assert report["late_trade_reviews"] == 1
    assert report["raw_pending"] == 0
    model.drain()
    body, path = ledger.db.execute("select body,raw_reference from signatures where signature=?", (sig,)).fetchone()
    event = json.loads(body)
    assert json.loads(gzip.decompress(Path(path).read_bytes())) == source.records[sig]
    assert event["classification"] == "UNKNOWN_NEEDS_REVIEW"
    assert event["classification_reason"] == "LATE_ACTIVE_TRADE_REVIEW"
    assert event["late_trade_evidence"]["classification"] == "ACTIVE_TRADE"
    assert len(event["late_trade_evidence"]["trade_legs"]) == 2
    assert not event.get("trade") and not event.get("trade_legs")
    for table in ("trades", "positions", "v1_states", "signals", "outbox"):
        assert ledger.db.execute(f"select count(*) from {table}").fetchone()[0] == 0
    ledger.db.close()
    ledger, scanner = start(tmp_path, source)
    source.pages[None] = [NEXT, ANCHOR, SAME, SEED]
    report = scanner.cycle(WALLET)
    assert report["late_trade_reviews"] == report["new_signatures"] == 1
    assert ledger.cursor(WALLET)["signature"] == NEXT["signature"]
    ledger.db.close()


def test_reordered_late_active_retry_cannot_promote_into_model(tmp_path):
    source = Source()
    ledger, scanner = start(tmp_path, source)
    scanner.cycle(WALLET)
    sig = SAME["signature"]
    source.pages[None] = [ANCHOR, SAME, SEED]
    source.records[sig] = None
    assert scanner.cycle(WALLET)["raw_pending"] == 1
    ledger.db.close()
    ledger, scanner = start(tmp_path, source)
    source.pages[None] = [SAME, ANCHOR, SEED]
    source.records[sig] = buy(SAME)
    assert scanner.cycle(WALLET)["late_trade_reviews"] == 1
    assert ledger.db.execute("SELECT count(*) FROM trades").fetchone()[0] == 0
    ledger.db.close()


def test_partial_ordinary_batch_can_resume_known_same_slot_buy(tmp_path):
    source = Source()
    source.pages[None] = [SAME, ANCHOR, SEED]
    sig = SAME["signature"]
    source.records[sig] = None
    ledger, scanner = start(tmp_path, source)
    with pytest.raises(ValueError, match="RAW_UNAVAILABLE"):
        scanner.cycle(WALLET)
    ledger.db.close()
    ledger, scanner = start(tmp_path, source)
    source.records[sig] = buy(SAME)
    report = scanner.cycle(WALLET)
    assert report["new_signatures"] == 1
    assert report["late_trade_reviews"] == 0
    assert ledger.db.execute("SELECT count(*) FROM trades").fetchone()[0] == 1
    assert ledger.cursor(WALLET)["signature"] == sig
    ledger.db.close()


def test_disappeared_detection_reports_gap_and_later_recovers_without_blocking_new_heads(tmp_path):
    source = Source()
    source.pages[None] = [NEXT, ANCHOR, SEED]
    sig = NEXT["signature"]
    source.records[sig] = None
    ledger, scanner = start(tmp_path, source)
    with pytest.raises(ValueError, match="RAW_UNAVAILABLE"):
        scanner.cycle(WALLET)
    ledger.db.close()
    ledger, scanner = start(tmp_path, source)
    source.pages[None] = [ANCHOR, SEED]
    report = scanner.cycle(WALLET)
    assert report["status"] == "RUNNING_WITH_GAPS"
    assert report["raw_pending"] == 1 and report["lag_seconds"] is None
    assert source.reads.count(sig) == 1
    newer = row(7, 14)
    source.pages[None] = [newer, ANCHOR, SEED]
    report = scanner.cycle(WALLET)
    assert report["raw_pending"] == 1 and report["new_signatures"] == 1
    assert ledger.cursor(WALLET)["signature"] == newer["signature"]
    source.records[sig] = buy(NEXT)
    report = scanner.cycle(WALLET)
    assert report["raw_pending"] == 0 and report["late_trade_reviews"] == 1
    assert ledger.cursor(WALLET)["signature"] == newer["signature"]
    assert ledger.db.execute("select count(*) from outbox").fetchone()[0] == 0
    assert scanner.cycle(WALLET)["new_signatures"] == 0
    assert source.reads.count(sig) == 3
    ledger.db.close()


def test_signature_page_loop_does_not_skip_the_checkpoint(tmp_path):
    source = Source()
    source.pages = {None: [NEXT], NEXT["signature"]: [ANCHOR], ANCHOR["signature"]: [NEXT]}
    ledger, scanner = start(tmp_path, source)
    with pytest.raises(ValueError, match="CURSOR_GAP_UNRESOLVED"):
        scanner.cycle(WALLET)
    assert source.reads == []
    assert len(source.pages_read) == 3
    ledger.db.close()


def test_missing_raw_leaves_batch_incomplete_even_after_new_head(tmp_path):
    from scripts.frank_local_signal_service import scan_wallet_batch

    source = Source()
    ledger, scanner = start(tmp_path, source)
    scanner.cycle(WALLET)
    source.finalized_clock = lambda: {"slot": 17, "block_time": AS_OF}
    source.pages[None] = [NEXT, ANCHOR, SAME, SEED]
    source.records[SAME["signature"]] = None
    _, cycles, failures = scan_wallet_batch(scanner, {WALLET: "frank"})
    assert cycles[WALLET]["raw_pending"] == 1
    assert failures == {WALLET: "RAW_PENDING"}
    assert ledger.cursor(WALLET)["signature"] == NEXT["signature"]
    source.records[SAME["signature"]] = buy(SAME)
    _, cycles, failures = scan_wallet_batch(scanner, {WALLET: "frank"})
    assert not failures and cycles[WALLET]["raw_pending"] == 0
    assert cycles[WALLET]["late_trade_reviews"] == 1
    ledger.db.close()
