"""Late signed buys use the category queue, never an alert trade."""
import json
import sqlite3

import pytest

from mission_agent.frank.rpc import WALLET
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.auto_buy_category import AutoBuyCategory, KeylessBuyCategory
from mission_agent.signals.buy_admission import BACKPACK_MINT, BuyDeliveryGate
from mission_agent.signals.engine import Engine
from mission_agent.signals.policy import load_policy
from test_frank_category_rechecks import _transport
from test_frank_scanner_continuity import ANCHOR, AS_OF, MINT, SAME, SEED, UNKNOWN, Source, buy, start
from test_frank_v1 import POLICY


def _worker(db, mode, now, calls, answers):
    options = dict(clock=lambda: now[0], collect=_transport(now, answers, calls))
    if mode == "keyless":
        return KeylessBuyCategory(db, **options)
    return AutoBuyCategory(db, api_key="fixture", **options)


def _capture_late(scanner, source, targets):
    scanner.cycle(WALLET)
    source.pages[None] = [ANCHOR, SAME, SEED]
    source.records[SAME["signature"]] = buy(SAME, targets)
    assert scanner.cycle(WALLET)["late_trade_reviews"] == 1


@pytest.mark.parametrize("mode", ["keyless", "demo"])
@pytest.mark.parametrize("targets", [(MINT,), (MINT, UNKNOWN, MINT, BACKPACK_MINT)])
def test_signature_only_buys_survive_restart_then_429_without_historical_alert(tmp_path, mode, targets):
    source, now, calls = Source(), [AS_OF], []
    ledger, scanner = start(tmp_path, source)
    expected = set(targets) - {BACKPACK_MINT}
    replies = [429] + [["Meme"] for _ in expected]
    _worker(ledger.db, mode, now, calls, replies)
    _capture_late(scanner, source, targets)
    stored = ledger.db.execute("SELECT body FROM signatures WHERE signature=?", (SAME["signature"],)).fetchone()[0]
    ledger.db.close()  # Scanner committed the signature but no classification tick ran.
    ledger, _ = start(tmp_path, source)
    worker = _worker(ledger.db, mode, now, calls, replies)
    assert worker.refresh()["status"] == "SOURCE_RATE_LIMIT"
    read = dict(archive_root=tmp_path / "raw", days="all")
    pending = read_buys(tmp_path / "ledger.sqlite", None, scope="pending", as_of=now[0], **read)["rows"]
    assert sorted(row["mint"] for row in pending) == sorted(m for m in targets if m in expected)
    ledger.db.close()
    ledger, scanner = start(tmp_path, source)
    worker = _worker(ledger.db, mode, now, calls, replies)
    engine = Engine(ledger, load_policy(POLICY), dry_run=False, delivery_gate=BuyDeliveryGate(clock=lambda: now[0]),
                    keyless_categories=worker if mode == "keyless" else None)
    now[0] += 136
    assert worker.refresh() == {"status": "SOURCE_BACKOFF", "requests": 0}
    now[0] += 1
    assert scanner.cycle(WALLET)["new_signatures"] == 0
    assert worker.refresh()["receipts"] > 0
    now[0] += 16
    worker.refresh()
    assert not replies and worker.refresh()["requests"] == 0
    assert sorted(mint for mint, _ in calls[1:]) == sorted(expected)
    assert calls[0][0] in expected
    if mode == "keyless":
        for mint in expected:
            assert worker.notification_status(dict(person_id="frank", mint=mint,
                                                   triggering_signature=SAME["signature"])) is None
        assert {r[0] for r in ledger.db.execute("SELECT trade_rowid FROM buy_category_keyless_pending")} == {0}
    verified = read_buys(tmp_path / "ledger.sqlite", None, as_of=now[0], **read)["rows"]
    assert {r["list_row_key"] for r in verified} == {r["list_row_key"] for r in pending}
    assert not read_buys(tmp_path / "ledger.sqlite", None, scope="pending", as_of=now[0], **read)["rows"]
    assert engine.drain_guarded(until=now[0])["status"] == "CURRENT"
    engine.drain_guarded(until=now[0] + 60)
    assert ledger.db.execute("SELECT body FROM signatures WHERE signature=?", (SAME["signature"],)).fetchone()[0] == stored
    for table in ("positions", "trades", "signals", "outbox", "email_content"):
        assert not ledger.db.execute(f"SELECT 1 FROM {table}").fetchone()
    ledger.db.close()


@pytest.mark.parametrize("fault", ["other_person", "signature", "hash", "not_signer", "sell", "wrong_target",
                                   "quantity", "forged_envelope", "body_person"])
def test_late_trade_needs_coherent_signed_buy_evidence(tmp_path, fault):
    source, calls = Source(), []
    ledger, scanner = start(tmp_path, source)
    worker = _worker(ledger.db, "keyless", [AS_OF], calls, [])
    _capture_late(scanner, source, (MINT,))
    sig = SAME["signature"]
    event = json.loads(ledger.db.execute("SELECT body FROM signatures WHERE signature=?", (sig,)).fetchone()[0])
    if fault == "other_person":
        ledger.db.execute("UPDATE signatures SET person_id='elsewhere' WHERE signature=?", (sig,))
    elif fault == "signature":
        event["signature"] = ANCHOR["signature"]
    elif fault == "hash":
        event["evidence"]["raw_transaction_sha256"] = "f" * 64
    elif fault == "not_signer":
        event["frank_is_signer"] = False
    elif fault == "quantity":
        event["late_trade_evidence"]["trade"]["token_amount_raw"] = "1000001"
    elif fault == "forged_envelope":
        event["frank_is_signer"] = False
        event["late_trade_evidence"]["frank_is_signer"] = True
    elif fault == "body_person":
        event["person_id"] = "elsewhere"
    elif fault == "sell":
        event["late_trade_evidence"]["trade"]["direction"] = "SELL"
    else:
        event["late_trade_evidence"]["trade"]["mint"] = UNKNOWN
    ledger.db.execute("UPDATE signatures SET body=? WHERE signature=?", (json.dumps(event), sig))
    assert worker.refresh()["requests"] == 0 and not calls
    assert not ledger.db.execute("SELECT 1 FROM buy_category_keyless_pending").fetchone()
    ledger.db.close()


@pytest.mark.parametrize("mode", ["keyless", "demo"])
def test_first_install_does_not_replay_old_late_signatures(tmp_path, mode):
    source, calls = Source(), []
    ledger, scanner = start(tmp_path, source)
    _capture_late(scanner, source, (MINT,))
    worker = _worker(ledger.db, mode, [AS_OF], calls, [])
    assert worker.refresh() == {"status": "CURRENT", "requests": 0}
    assert not calls
    assert not ledger.db.execute("SELECT 1 FROM buy_category_auto").fetchone()
    if mode == "keyless":
        assert not ledger.db.execute("SELECT 1 FROM buy_category_keyless_pending").fetchone()
    ledger.db.close()


@pytest.mark.parametrize("mode", ["keyless", "demo"])
def test_failed_enqueue_cannot_advance_signature_cursor(tmp_path, mode):
    source, calls = Source(), []
    ledger, scanner = start(tmp_path, source)
    worker = _worker(ledger.db, mode, [AS_OF], calls, [["Meme"]])
    _capture_late(scanner, source, (MINT,))
    table = "buy_category_keyless_pending" if mode == "keyless" else "buy_category_auto"
    ledger.db.execute(f"""CREATE TEMP TRIGGER fail_write BEFORE INSERT ON {table}
                         BEGIN SELECT raise(ABORT, 'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        worker.refresh()
    assert not calls
    assert ledger.db.execute("SELECT signature_rowid FROM buy_category_route_cursor").fetchone()[0] == 0
    ledger.db.execute("DROP TRIGGER fail_write")
    assert worker.refresh()["receipts"] == 1
    assert calls == [(MINT, AS_OF)]
    ledger.db.close()
