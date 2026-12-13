"""Scanner-only classification recovery using a fake provider and temporary ledgers."""
from functools import partial
import json
from urllib.error import HTTPError

import pytest

from mission_agent.signals.auto_buy_category import AutoBuyCategory, KeylessBuyCategory
from mission_agent.signals.buy_admission import BuyDeliveryGate
from mission_agent.signals.category_capture import capture
from mission_agent.signals.category_evidence import COINGECKO_SOLANA, read_scanner_category_evidence
from mission_agent.signals.engine import Engine
from mission_agent.signals.policy import BUY_DELIVERY_MAX_AGE_SECONDS, load_policy
from mission_agent.signals.store import Ledger
from test_frank_auto_buy_category import Reply
from test_frank_rebuild_buys import AS_OF, MINT, UNKNOWN, config, put
from test_frank_rebuild_delivery import indexed_buys
from test_frank_v1 import POLICY


def _transport(clock, answers, calls):
    def wire(request, timeout):
        mint = request.full_url.removeprefix(COINGECKO_SOLANA)
        calls.append((mint, clock[0]))
        reply = answers.pop(0)
        if reply == "interrupt":
            raise SystemExit("fake shutdown")
        if isinstance(reply, int):
            raise HTTPError(request.full_url, reply, "fixture", {"Retry-After": "137"}, None)
        return Reply(request.full_url, mint, reply)
    return partial(capture, open_url=wire)


@pytest.mark.parametrize("mode", ["keyless", "demo"])
def test_unlisted_then_untagged_retries_survive_restart_and_throttling(tmp_path, mode):
    path = tmp_path / "ledger"
    calls, clock = [], [AS_OF]
    answers = [404, 429, 404, [], 404, 404, 404, ["Solana Meme"]]
    wire = _transport(clock, answers, calls)
    table = "buy_category_keyless_pending" if mode == "keyless" else "buy_category_auto"

    def start():
        kwargs = dict(clock=lambda: clock[0], collect=wire)
        if mode == "keyless":
            return KeylessBuyCategory(ledger.db, **kwargs)
        return AutoBuyCategory(ledger.db, api_key="fixture", **kwargs)

    ledger = Ledger(path)
    runner = start()
    put(ledger, 101, mint=UNKNOWN)
    put(ledger, 102, mint=UNKNOWN)
    elapsed = 0
    for delay in (4 * 3600, 137, 12 * 3600, 86400, 3 * 86400, 7 * 86400, 7 * 86400):
        assert runner.refresh()["requests"] == 1
        assert calls[-1] == (UNKNOWN, AS_OF + elapsed)
        elapsed += delay
        deadline, = ledger.db.execute(f"SELECT retry_at FROM {table}").fetchone()
        assert deadline == AS_OF + elapsed
        asset = read_scanner_category_evidence(ledger.db, clock[0]).get(UNKNOWN)
        assert not asset or asset.status == "PENDING"
        ledger.db.close()
        ledger = Ledger(path)
        runner = start()
        clock[0] = deadline - 1
        assert runner.refresh()["requests"] == 0
        clock[0] += 1

    assert runner.refresh()["receipts"] == 1
    assert read_scanner_category_evidence(ledger.db, clock[0])[UNKNOWN].status == "VERIFIED_MEME"
    assert tuple(ledger.db.execute(f"SELECT outcome,retry_at,recheck_round FROM {table}").fetchone()) == (
        "VERIFIED_MEME", None, 0)
    assert ledger.db.execute("SELECT outcome FROM buy_category_auto").fetchone()[0] == "VERIFIED_MEME"
    clock[0] += 30 * 86400
    assert runner.refresh()["requests"] == 0
    assert len(calls) == 8 and not answers
    assert ledger.db.execute("SELECT count(*) FROM trades").fetchone()[0] == 2
    ledger.db.close()


def test_old_404_rows_stay_local_new_buys_precede_due_rechecks(tmp_path):
    path = tmp_path / "ledger"
    calls, clock = [], [AS_OF]
    ledger = Ledger(path)
    put(ledger, 201)
    ledger.db.execute("""CREATE TABLE buy_category_keyless_pending(
        mint TEXT PRIMARY KEY, trade_rowid INTEGER NOT NULL, buy_slot INTEGER NOT NULL,
        block_time INTEGER NOT NULL, outcome TEXT, retry_at INTEGER)""")
    ledger.db.execute("INSERT INTO buy_category_keyless_pending VALUES(?,1,12,?,'SOURCE_NO_RECORD',NULL)",
                      (MINT, AS_OF - 1))
    wire = _transport(clock, [404, ["Stablecoins"], "interrupt", 404], calls)

    def start():
        return KeylessBuyCategory(ledger.db, clock=lambda: clock[0], collect=wire)

    runner = start()
    clock[0] += 40 * 86400
    assert runner.refresh()["requests"] == 0 and not calls
    put(ledger, 202, mint=UNKNOWN, at=clock[0])
    assert runner.refresh()["status"] == "SOURCE_NO_RECORD"
    clock[0] += 4 * 3600 + 1
    # A genuinely new buy can start a new classification, even for a legacy Mint.
    put(ledger, 203, mint=MINT, at=clock[0])
    assert runner.refresh()["receipts"] == 1
    assert read_scanner_category_evidence(ledger.db, clock[0])[MINT].status == "EXCLUDED"
    clock[0] += 15
    with pytest.raises(SystemExit, match="fake shutdown"):
        runner.refresh()
    ledger.db.close()
    ledger = Ledger(path)
    runner = start()
    assert runner.refresh()["status"] == "SOURCE_BACKOFF"
    clock[0] += 15
    assert runner.refresh()["status"] == "SOURCE_NO_RECORD"
    assert [mint for mint, _ in calls] == [UNKNOWN, MINT, UNKNOWN, UNKNOWN]
    assert ledger.db.execute("SELECT retry_at FROM buy_category_keyless_pending WHERE mint=?",
                             (UNKNOWN,)).fetchone()[0] == clock[0] + 12 * 3600
    ledger.db.close()


@pytest.mark.parametrize("process_before_recheck", [True, False])
@pytest.mark.parametrize("provider_error", [429, 503])
def test_late_category_promotes_buys_without_replaying_signal_or_historical_email(
        tmp_path, process_before_recheck, provider_error):
    path, manual = tmp_path / "ledger", tmp_path / "manual.json"
    config(manual)
    clock, calls = [AS_OF], []
    gate = BuyDeliveryGate(manual, clock=lambda: clock[0])
    wire = _transport(clock, [404, provider_error, ["Meme"]], calls)

    def start():
        ledger = Ledger(path)
        runner = KeylessBuyCategory(ledger.db, manual_path=manual, collect=wire, clock=gate.clock)
        engine = Engine(ledger, load_policy(POLICY), dry_run=False, delivery_gate=gate, keyless_categories=runner)
        return ledger, runner, engine

    ledger, runner, engine = start()
    indexed_buys(ledger, tmp_path / "raw", [UNKNOWN])
    assert runner.refresh()["status"] == "SOURCE_NO_RECORD"
    if process_before_recheck:
        assert engine.drain() == 3
        blocked = json.loads(ledger.db.execute(
            "SELECT body FROM signals WHERE signal_type='FRANK_MULTIPLE_SIGNAL'").fetchone()[0])
        assert blocked["delivery_scope_reason"] == "MEME_QUALIFICATION_UNPROVEN"
        assert runner.notification_status(blocked) == "SOURCE_NO_RECORD"
    ledger.db.close()
    ledger, runner, engine = start()
    due = ledger.db.execute("SELECT retry_at FROM buy_category_keyless_pending").fetchone()[0]
    assert due > AS_OF + max(BUY_DELIVERY_MAX_AGE_SECONDS.values())
    before = [tuple(row) for row in ledger.db.execute("SELECT * FROM signals")]
    clock[0] = due
    assert runner.refresh()["requests"] == 1
    ledger.db.close()
    ledger, runner, engine = start()
    clock[0] += 136
    assert runner.refresh()["requests"] == 0
    clock[0] += 1
    assert runner.refresh()["receipts"] == 1
    assert [tuple(row) for row in ledger.db.execute("SELECT * FROM signals")] == before
    assert read_scanner_category_evidence(ledger.db, clock[0])[UNKNOWN].status == "VERIFIED_MEME"
    assert engine.drain() == (0 if process_before_recheck else 3)
    assert engine.drain() == 0
    row = json.loads(ledger.db.execute(
        "SELECT body FROM signals WHERE signal_type='FRANK_MULTIPLE_SIGNAL'").fetchone()[0])
    assert row["delivery_forbidden"] is True
    assert row["delivery_scope_reason"] == (
        "MEME_QUALIFICATION_UNPROVEN" if process_before_recheck else "BUY_NOTIFICATION_EXPIRED")
    assert ledger.db.execute("SELECT count(*) FROM email_content").fetchone()[0] == 0
    assert ledger.db.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0
    assert calls == [(UNKNOWN, AS_OF), (UNKNOWN, due), (UNKNOWN, due + 137)]
    ledger.db.close()


@pytest.mark.parametrize("provider_error", [429, 503])
def test_fresh_same_mint_buy_cannot_override_an_active_recheck_retry_after(tmp_path, provider_error):
    path, clock, calls = tmp_path / "ledger", [AS_OF], []
    wire = _transport(clock, [404, provider_error, ["Meme"]], calls)

    def start():
        return KeylessBuyCategory(ledger.db, clock=lambda: clock[0], collect=wire)

    ledger = Ledger(path)
    runner = start()
    original = put(ledger, 301, mint=UNKNOWN)
    assert runner.refresh()["status"] == "SOURCE_NO_RECORD"
    clock[0] += 4 * 3600
    assert runner.refresh()["requests"] == 1
    due = clock[0] + 137
    ledger.db.close()
    ledger = Ledger(path)
    runner = start()
    newer = put(ledger, 302, mint=UNKNOWN, at=clock[0] + 1)
    clock[0] = due - 1
    assert runner.refresh()["requests"] == 0
    signal = {"person_id": "frank", "mint": UNKNOWN}
    assert runner.notification_status(dict(signal, triggering_signature=original)) is None
    assert runner.notification_status(dict(signal, triggering_signature=newer)) == "WAITING"
    clock[0] = due
    assert runner.refresh()["receipts"] == 1
    assert runner.notification_status(dict(signal, triggering_signature=newer)) == "VERIFIED_MEME"
    assert calls == [(UNKNOWN, AS_OF), (UNKNOWN, AS_OF + 4 * 3600), (UNKNOWN, due)]
    ledger.db.close()
