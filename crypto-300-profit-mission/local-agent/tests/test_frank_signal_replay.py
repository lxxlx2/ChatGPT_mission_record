"""Independent V1 history. No dispatch, provider, model state or scanner classifier."""
from collections import Counter
from copy import deepcopy
from decimal import Decimal
import json
import sqlite3

import pytest

from mission_agent.hashing import digest
from mission_agent.signals.historical_notifications import compare_notifications
from mission_agent.signals.policy import POLICY_SHA256, USDC
from mission_agent.signals.signal_replay import Exchange, predict_signals
from scripts.audit_frank_signal_replay import _POLICY, _reference_leg, _WSOL, main


def leg(n, at, amount, quantity=100):
    return Exchange("sig-" + str(n), "token", n, at, Decimal(quantity),
                    Decimal(amount) if amount is not None else None)


def predict(*legs, through=7200):
    return predict_signals(legs, policy_path=_POLICY, through=through)


def test_clock_boundaries_known_amounts_and_episodes():
    a = leg(1, 100, 12500)
    b = leg(2, 200, 12500)
    assert not predict(leg(1, 100, 90000))  # Single large purchase.
    assert not predict(a, leg(2, 200, "12499.999999"))
    assert not predict(a, leg(2, 200, None))
    assert not predict(a, leg(2, 3701, 12500))
    assert predict(a, leg(2, 3700, 12500))[0]["triggered_at"] == 3700
    assert [s["triggered_at"] for s in predict(b, a, through=5339)] == [200]
    # First hourly watch at 00:29, first eligible subsequent tick at 01:29.
    acc, mult = predict(a, b, through=5340)
    assert acc["stage"] == "PRECONFIRM" and acc["channels"] == ["local"]
    assert (mult["triggered_at"], mult["channels"]) == (5340, ["local", "gmail"])
    assert mult["triggering_signature"] == "sig-2"
    assert [e["triggered_at"] for e in predict(a, b, leg(3, 2800, 5))] == [200, 2800]
    # At the next decision a sale at second 300 is already outside the
    # rolling hour. A sale at second 1740 is exactly on the inclusive edge.
    assert len(predict(a, b, leg(3, 1740, 5, -100))) == 1
    assert len(predict(a, b, leg(3, 300, 5, -100), through=5339)) == 1
    assert [e["triggered_at"] for e in predict(a, b, leg(3, 300, 5, -100))] == [200, 5340]
    assert len(predict(a, leg(2, 120, 12500), leg(3, 160, 5))) == 1  # HFT.
    new = predict(a, b, leg(3, 300, 5, -200), leg(4, 400, 12500), leg(5, 500, 12500))
    assert new[0]["episode_id"] != new[1]["episode_id"]
    assert [e["stage"] for e in new] == ["PRECONFIRM", "PRECONFIRM", "SUSPECTED_CONVICTION"]


@pytest.mark.parametrize("sold_at,sold,multiple_signature", [
    (300, 100, "sig-3"), (300, 101, None),       # 50% inventory retained, then one unit less.
    (1739, 100, "sig-3"), (1740, 100, None),     # Outside vs exactly on the distribution edge.
    (1741, 70, "sig-3"), (1741, 71, None),       # 35% decline vs a larger decline.
    (5339, 100, None), (5340, 100, "sig-2"),     # Clock tick precedes the tied sale.
])
def test_reference_and_frozen_v1_agree_on_rolling_sale_boundary(tmp_path, sold_at, sold, multiple_signature):
    # A separate dry, temporary ledger checks the historical engine against
    # explicit expectations. Its state never feeds the independent reference.
    from test_frank_v1 import engine, buy, signals

    legs = [leg(1, 100, 12500), leg(2, 200, 12500), leg(3, sold_at, 5, -sold)]
    expected = [(200, "PRECONFIRM", "sig-2")]
    if multiple_signature:
        expected.append((5340, "SUSPECTED_CONVICTION", multiple_signature))

    def identities(rows):
        return [(e["triggered_at"], e["stage"], e["triggering_signature"]) for e in rows]

    assert identities(predict(*legs)) == expected
    ledger, v1 = engine(tmp_path, dry=True)
    try:
        for event in legs:
            buy(ledger, v1, event.signature, event.at, int(event.usdc), amount=int(event.quantity))
        v1.tick(7200)
        assert identities(signals(ledger)) == expected
        assert not ledger.db.execute("SELECT 1 FROM outbox WHERE status <> 'DRY_RUN_AUDIT'").fetchall()
    finally:
        ledger.db.close()


def test_disallow_unresolved_order_duplicate_and_bad_price():
    a = leg(1, 100, 12500)
    for b in (a, leg(2, 90, 12500), leg(2, 7201, 12500), leg(2, 200, "NaN"),
              Exchange("other", "token", 1, 100, Decimal(100), Decimal(12500))):
        with pytest.raises(ValueError):
            predict(a, b)


def test_raw_target_must_agree_with_transfers_and_wrapped_refund():
    keys = ["wallet", "credit", "cost", "wrap"]
    row = dict(wallet="wallet", sig="buy", slot=22, at=100)

    def bal(index, mint, qty, dp=6):
        return dict(accountIndex=index, owner="wallet", mint=mint,
                    uiTokenAmount=dict(amount=str(qty), decimals=dp))

    def move(src, dst, qty):
        return dict(program="spl-token", parsed=dict(type="transfer",
                    info=dict(source=src, destination=dst, amount=str(qty))))

    close = dict(program="spl-token", parsed=dict(type="closeAccount",
                 info=dict(owner="wallet", account="wrap", destination="wallet")))
    msg = dict(accountKeys=[dict(pubkey=k, signer=k == "wallet") for k in keys],
               instructions=[dict(programId="JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"), close])
    group = dict(index=0, instructions=[move("pool", "credit", 200), move("cost", "pool", 100)])
    meta = dict(err=None, preTokenBalances=[bal(2, USDC, 100), bal(3, _WSOL, 300, 9)],
                postTokenBalances=[bal(1, "token", 200)], innerInstructions=[group],
                preBalances=[10, 0, 0, 600], postBalances=[310, 0, 0, 0])
    tx = dict(transaction=dict(message=msg), meta=meta)
    counts = Counter()
    assert _reference_leg(row, tx, keys, counts).usdc == Decimal("0.0001")
    assert counts["closed_wsol_refund"] == 1
    meta["postBalances"][0] -= 1
    with pytest.raises(ValueError, match="MIXED_QUOTES"):
        _reference_leg(row, tx, keys, counts)
    meta["postBalances"][0] += 1
    meta["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "201"
    with pytest.raises(ValueError, match="TARGET_UNITS"):
        _reference_leg(row, tx, keys, counts)
    meta["innerInstructions"].append(deepcopy(group))
    with pytest.raises(ValueError, match="AMBIGUOUS"):
        _reference_leg(row, tx, keys, counts)


def test_replay_cli_rejects_snapshot_substitution(tmp_path, capsys):
    snapshot = tmp_path / "snapshot.db"
    snapshot.write_bytes(b"not a database")
    report = tmp_path / "report.json"
    args = ["--snapshot", str(snapshot), "--snapshot-sha256", "f" * 64,
            "--archive-root", str(tmp_path), "--bootstrap", str(tmp_path / "bootstrap.json"),
            "--local-receipts", str(tmp_path), "--private-report", str(report)]
    assert main(args) == 2
    assert "INVALID_INPUT" in capsys.readouterr().out
    assert not report.exists()


@pytest.fixture
def archive():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    signals = predict(leg(1, 100, 12500), leg(2, 200, 12500))
    db.executescript("""
      CREATE TABLE signatures(signature,person_id,body,alert_state);
      CREATE TABLE v1_meta(key,value);
      CREATE TABLE signals(signal_id,person_id,mint,episode_id,stage,signal_type,created_at,body,content_hash);
      CREATE TABLE outbox(signal_id,channel,status,attempts,last_error,receipt);
      CREATE TABLE email_content(signal_id,subject,body,content_hash);
      CREATE TABLE gmail_delivery(signal_id,subject,body,content_hash,body_hash,message_type,delivery_mode,
          delivery_forbidden,status,attempt_count,readback_verified,last_error,receipt,wire_message_id,
          gmail_message_id,gmail_thread_id,sent_at,created_at);
    """)
    db.execute("INSERT INTO v1_meta VALUES ('policy_hash',?)", (POLICY_SHA256,))
    db.execute("INSERT INTO signatures VALUES ('sig-1','frank',?,'NO')", (json.dumps({"signal_ids":[]}),))
    db.execute("INSERT INTO signatures VALUES ('sig-2','frank',?,'YES')",
               (json.dumps({"signal_ids": [e["signal_id"] for e in signals]}),))
    local = []
    for e in signals:
        sid = e["signal_id"]
        pos = {k:e[k] for k in ("episode_id", "first_buy_at", "buy_count", "sell_count", "current_token_quantity")}
        pos.update(gross_quote_spent={USDC:e["known_usdc"]})
        body = dict(e, position=pos, delivery_mode="LIVE", first_trigger_at=e["triggered_at"])
        db.execute("INSERT INTO signals VALUES (?,?,?,?,?,?,?,?,?)", (
            sid, "frank", e["mint"], e["episode_id"], e["stage"], e["signal_type"], e["triggered_at"],
            json.dumps(body), digest(body)))
        command = dict(signal_id=sid, status="COMMAND_ACCEPTED", content_hash=digest(body))
        local.append(command)
        db.execute("INSERT INTO outbox VALUES (?, 'local','COMMAND_ACCEPTED',1,NULL,?)",
                   (sid, json.dumps(command)))
        if "gmail" in e["channels"]:
            content = dict(subject="subject", body=sid + " token sig-2")
            wire = "<frank." + digest(dict(signal_id=sid, mode="LIVE")) + "@local.invalid>"
            receipt = json.dumps(dict(signal_id=sid, subject="subject", body_hash=digest(content["body"]),
                                content_hash=digest(content), gmail_message_id="id", gmail_thread_id="thread",
                                sent_at="timestamp", readback_verified=True,
                                submitted_wire_message_id=wire, observed_wire_message_id="<server@local.invalid>"))
            db.execute("INSERT INTO outbox VALUES (?, 'gmail','SENT_VERIFIED',1,NULL,?)", (sid, receipt))
            db.execute("INSERT INTO email_content VALUES (?, 'subject',?,?)", (sid, content["body"], digest(content)))
            db.execute("""INSERT INTO gmail_delivery VALUES (?, 'subject',?,?,?,?,'LIVE',0,'SENT_VERIFIED',
                1,1,NULL,?,?,'id','thread','timestamp',?)""",
                (sid, content["body"], digest(content), digest(content["body"]), e["signal_type"],
                 receipt, wire, e["triggered_at"]))
    try:
        yield db, signals, local
    finally:
        db.close()


@pytest.mark.parametrize("change", [
    "DELETE FROM signatures WHERE signature='sig-1'",
    "UPDATE signatures SET alert_state='YES' WHERE signature='sig-1'",
    "UPDATE signals SET mint='other'",
    "DELETE FROM outbox WHERE channel='gmail'",
    "UPDATE outbox SET attempts=2",
    "UPDATE gmail_delivery SET readback_verified=0",
    "UPDATE gmail_delivery SET created_at=created_at+1",
    "UPDATE gmail_delivery SET wire_message_id='<wrong@local.invalid>'",
    "UPDATE email_content SET body='changed'",
    "INSERT INTO outbox SELECT * FROM outbox LIMIT 1",
])
def test_replay_requires_negative_signature_exact_signal_receipt_and_readback(archive, change):
    db, signals, files = archive

    def audit():
        db.execute("PRAGMA query_only=ON")
        return compare_notifications(db, signals, dry_through=0, local_receipts=files)

    with pytest.raises(ValueError, match="READ_ONLY"):
        compare_notifications(db, signals, dry_through=0, local_receipts=files)
    result = audit()
    assert result["status"] == "MATCHED_ARCHIVED_V1"
    assert result["recipient_delivery"] == "NOT_VERIFIED" and result["expected_mail"] == 1
    db.execute("PRAGMA query_only=OFF")
    db.execute(change)
    assert audit()["status"] == "GAPS"
