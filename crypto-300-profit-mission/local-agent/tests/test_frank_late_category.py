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
from test_frank_scanner_continuity import ANCHOR, AS_OF, MINT, SAME, SEED, UNKNOWN, Source, buy, row, start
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


@pytest.mark.parametrize("mode", ["keyless", "demo"])
def test_upgrade_recovers_late_buy_already_passed_by_old_route_cursor(tmp_path, mode):
    source, calls, now = Source(), [], [AS_OF]
    ledger, scanner = start(tmp_path, source)
    _capture_late(scanner, source, (MINT,))
    # The old worker advanced through the late signature without inspecting
    # its isolated legs. Another such buy arrives before the next category tick.
    ledger.db.executescript("""
        CREATE TABLE buy_category_route_cursor(id INTEGER PRIMARY KEY, signature_rowid INTEGER NOT NULL);
        INSERT INTO buy_category_route_cursor SELECT 1, max(rowid) FROM signatures;
    """)
    other = row(91, ANCHOR["slot"])
    source.pages[None] = [ANCHOR, SAME, other, SEED]
    source.records[other["signature"]] = buy(other, (UNKNOWN,))
    assert scanner.cycle(WALLET)["new_signatures"] == 1
    worker = _worker(ledger.db, mode, now, calls, [["Meme"], ["Meme"]])
    table = "buy_category_keyless_pending" if mode == "keyless" else "buy_category_auto"
    ledger.db.execute(f"""CREATE TEMP TRIGGER stop_migration BEFORE INSERT ON {table}
                         BEGIN SELECT raise(ABORT, 'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        worker.refresh()
    assert not calls
    ledger.db.close()
    ledger, _ = start(tmp_path, source)
    worker = _worker(ledger.db, mode, now, calls, [["Meme"], ["Meme"]])
    worker.refresh()
    now[0] += 16
    worker.refresh()
    assert sorted(mint for mint, _ in calls) == sorted((MINT, UNKNOWN))
    assert not _worker(ledger.db, mode, now, calls, []).refresh()["requests"]
    engine = Engine(ledger, load_policy(POLICY), dry_run=False, delivery_gate=BuyDeliveryGate(clock=lambda: now[0]),
                    keyless_categories=worker if mode == "keyless" else None)
    assert engine.drain_guarded(until=now[0])["status"] == "CURRENT"
    for table in ("positions", "trades", "signals", "outbox", "email_content"):
        assert not ledger.db.execute(f"SELECT 1 FROM {table}").fetchone()
    ledger.db.close()


@pytest.mark.parametrize("mode", ["keyless", "demo"])
@pytest.mark.parametrize("retry_at", [None, AS_OF + 500])
def test_older_late_buy_can_revive_only_a_matching_dormant_unlisted_mint(tmp_path, mode, retry_at):
    source, calls, now = Source(), [], [AS_OF]
    ledger, scanner = start(tmp_path, source)
    worker = _worker(ledger.db, mode, now, calls, [["Meme"]])
    for mint in (MINT, UNKNOWN):
        if mode == "keyless":
            ledger.db.execute("""INSERT INTO buy_category_keyless_pending
                (mint,trade_rowid,buy_slot,block_time,outcome,retry_at)
                VALUES(?,42,77,?,'SOURCE_NO_RECORD',?)""", (mint, AS_OF - 1, retry_at))
        else:
            ledger.db.execute("""INSERT INTO buy_category_auto
                (mint,last_buy_slot,attempted_buy_slot,outcome,retry_at)
                VALUES(?,77,77,'SOURCE_NO_RECORD',?)""", (mint, retry_at))
    _capture_late(scanner, source, (MINT,))
    worker.refresh()
    assert calls == ([(MINT, AS_OF)] if retry_at is None else [])
    assert not worker.refresh()["requests"]
    if mode == "keyless" and calls:
        assert ledger.db.execute("SELECT trade_rowid FROM buy_category_keyless_pending WHERE mint=?",
                                 (MINT,)).fetchone()[0] == 0
    ledger.db.close()


@pytest.mark.parametrize("mode", ["keyless", "demo"])
@pytest.mark.parametrize("sold", [0, 1])
def test_late_mixed_transaction_only_queues_the_verified_bought_mint(tmp_path, mode, sold):
    from test_frank_mixed_trade_legs import mixed_tx
    source, calls = Source(), []
    ledger, scanner = start(tmp_path, source)
    worker = _worker(ledger.db, mode, [AS_OF], calls, [["Meme"]])
    scanner.cycle(WALLET)
    raw = mixed_tx(sells=(sold,))
    raw["transaction"]["signatures"] = [SAME["signature"]]
    raw["slot"] = SAME["slot"]
    source.pages[None] = [ANCHOR, SAME, SEED]
    source.records[SAME["signature"]] = raw
    assert scanner.cycle(WALLET)["late_trade_reviews"] == 1
    assert worker.refresh()["receipts"] == 1
    expected = (MINT, UNKNOWN)[1 - sold]
    assert calls == [(expected, AS_OF)]
    assert not worker.refresh()["requests"]
    assert not ledger.db.execute("SELECT 1 FROM trades").fetchone()
    rows = read_buys(tmp_path / "ledger.sqlite", None, as_of=AS_OF, days="all",
                     archive_root=tmp_path / "raw")["rows"]
    assert [r["mint"] for r in rows] == [expected]
    ledger.db.close()


@pytest.mark.parametrize("sold", [1, 2, 3])
@pytest.mark.parametrize("tamper", [None, "sale", "delta"])
def test_late_same_mint_checks_proven_sales_before_comparing_net_change(tmp_path, sold, tamper):
    from test_frank_mixed_trade_legs import USDC, USDT, mixed_tx
    source, calls = Source(), []
    ledger, scanner = start(tmp_path, source)
    worker = _worker(ledger.db, "keyless", [AS_OF], calls, [["Meme"]])
    scanner.cycle(WALLET)
    # Sell first, then buy two. Net change alone is positive, zero or negative.
    raw = mixed_tx((MINT, MINT), sells=(0,), quotes=(USDC, USDT))
    sale = raw["meta"]["innerInstructions"][0]["instructions"][0]["parsed"]["info"]
    sale["tokenAmount"]["amount"] = str(sold * 10**6)
    raw["meta"]["preTokenBalances"][1]["uiTokenAmount"]["amount"] = str(sold * 10**6)
    sig = SAME["signature"]
    raw["transaction"]["signatures"] = [sig]
    raw["slot"] = SAME["slot"]
    source.pages[None] = [ANCHOR, SAME, SEED]
    source.records[sig] = raw
    assert scanner.cycle(WALLET)["late_trade_reviews"] == 1
    if tamper:
        event = json.loads(ledger.db.execute("SELECT body FROM signatures WHERE signature=?", (sig,)).fetchone()[0])
        if tamper == "sale":
            event["late_trade_evidence"]["trade_legs"][0]["token_amount_raw"] = "1"
        else:
            change = next(b for b in event["evidence"]["token_balance_deltas"]
                          if b["wallet_owned"] and b["mint"] == MINT)
            change["delta"] = str(int(change["delta"]) + 1)
        ledger.db.execute("UPDATE signatures SET body=? WHERE signature=?", (json.dumps(event), sig))
    worker.refresh()
    assert calls == ([] if tamper else [(MINT, AS_OF)])
    assert not ledger.db.execute("SELECT 1 FROM trades").fetchone()
    ledger.db.close()


@pytest.mark.parametrize("upgrade", [False, True])
def test_scanner_and_history_have_a_single_owner_for_existing_late_trade(tmp_path, upgrade):
    from test_frank_category_history import History, listing, receipt
    history = History(tmp_path)
    source, calls = Source(), []
    ledger, scanner = start(tmp_path, source)
    _capture_late(scanner, source, (MINT,))
    if upgrade:
        ledger.db.executescript("""
            CREATE TABLE buy_category_route_cursor(id INTEGER PRIMARY KEY, signature_rowid INTEGER NOT NULL);
            INSERT INTO buy_category_route_cursor SELECT 1, max(rowid) FROM signatures;
        """)
    worker = _worker(ledger.db, "keyless", [AS_OF], calls, [["Meme"]])
    history.answers = [listing(("old-late", MINT)), receipt("Meme", key="old-late", mint=MINT)["body"].encode()]
    if upgrade:
        assert history.tick() == "LIVE_PRIORITY"
        assert worker.refresh()["receipts"] == 1
        assert history.tick(60) == "IDLE" and not history.calls
    else:
        assert worker.refresh()["requests"] == 0 and not calls
        assert history.tick() == "DIRECTORY"
        assert history.tick(60) == "VERIFIED_MEME"
    assert not history.page(days="all", scope="pending")["rows"]
    assert [r["mint"] for r in history.page(days="all")["rows"]] == [MINT]
    ledger.db.close()
