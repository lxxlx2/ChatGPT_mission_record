"""Mixed outer swaps must survive Scanner storage, replay and read-only projections."""
import json

import pytest

from mission_agent.frank.rpc import WALLET
from mission_agent.meme.holder_ranks import _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.engine import Engine
from mission_agent.signals.policy import load_policy
from mission_agent.signals.scanner import Scanner
from mission_agent.signals.store import Ledger
from test_frank_multiple_buys import AS_OF, MINT, UNKNOWN, SIGNATURE, _both_assets
from test_frank_mixed_trade_legs import mixed_tx
from test_frank_v1 import POLICY


def collect(path, tx):
    ledger = Ledger(path / "ledger.sqlite")
    _both_assets(path / "assets.json")
    checkpoint = _b58(bytes([7]) * 64)
    ledger.checkpoint(WALLET, checkpoint, 1)

    class RPC:
        def signatures(self, before=None):
            assert before is None
            return [{"signature": SIGNATURE, "slot": 12, "blockTime": AS_OF - 1},
                    {"signature": checkpoint, "slot": 1, "blockTime": AS_OF - 60}]

        def transaction(self, sig):
            assert sig == SIGNATURE
            return tx

    scanner = Scanner(ledger, {WALLET: "frank"}, path / "raw", rpcs={WALLET: RPC()}, mode="LIVE")
    assert scanner.cycle(WALLET)["new_signatures"] == 1
    assert scanner.cycle(WALLET)["new_signatures"] == 0
    return ledger


def rows(path, mint=None, **options):
    return read_buys(path / "ledger.sqlite", path / "assets.json", as_of=AS_OF, days="all",
                     mint=mint, timeline=mint is not None, archive_root=path / "raw", **options)["rows"]


@pytest.mark.parametrize("sell", [0, 1])
def test_mixed_scanner_store_model_and_timeline(tmp_path, sell):
    bought, sold = (UNKNOWN, MINT) if sell == 0 else (MINT, UNKNOWN)
    ledger = collect(tmp_path, mixed_tx(sells=(sell,)))
    sides = dict(ledger.db.execute("SELECT mint,side FROM trades"))
    assert sides == {bought: "BUY", sold: "SELL_POSITION_UNRESOLVED"}
    engine = Engine(ledger, load_policy(POLICY))
    assert engine.drain() == 1
    assert engine.drain() == 0
    assert engine._state("frank", sold) is None
    assert engine._state("frank", bought)["current_raw"] == str((2 - sell) * 10**6)
    body = json.loads(ledger.db.execute("SELECT body FROM signatures").fetchone()[0])
    assert "POSITION_HISTORY_INCOMPLETE" not in body["classification_reason"]
    assert set(body["v1_leg_evaluations"]) == {bought}
    buy, = rows(tmp_path)
    assert (buy["mint"], buy["leg_index"], buy["paid"], buy["currency"]) == (
        bought, 1 - sell, str(12001 - sell), "USDC")
    assert buy["spent_usd"] is None and buy["entry_price_usd"] is None
    assert rows(tmp_path, bought)[0]["direction"] == "BUY"
    sale, = rows(tmp_path, sold)
    assert (sale["direction"], sale["leg_index"], sale["quantity"], sale["received"], sale["currency"]) == (
        "SELL", sell, str(1 + sell), str(12000 + sell), "USDC")
    assert ledger.db.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0


@pytest.mark.parametrize("late", [True, False])
def test_archived_mixed_projection_requires_original_and_preserves_ids(tmp_path, late):
    ledger = collect(tmp_path, mixed_tx(mints=(MINT, UNKNOWN, UNKNOWN), sells=(0,)))
    db = ledger.db
    event = json.loads(db.execute("SELECT body FROM signatures").fetchone()[0])
    original = {k: event.pop(k, None) for k in ("classification", "classification_reason", "trade", "trade_legs")}
    reason = "LATE_ACTIVE_TRADE_REVIEW" if late else "AMBIGUOUS_USER_EXCHANGE_ASSETS"
    event.update(classification="UNKNOWN_NEEDS_REVIEW", classification_reason=reason, trade=None)
    if late:
        event["late_trade_evidence"] = original
    db.execute("DELETE FROM trades")
    db.execute("UPDATE signatures SET body=?,alert_reason=?", (json.dumps(event), reason))
    db.commit()
    buys = rows(tmp_path)
    assert [(x["leg_index"], x["paid"]) for x in buys] == [(2, "12002"), (1, "12001")]
    assert len({x["list_row_key"] for x in buys}) == 2
    assert rows(tmp_path, MINT)[0]["received"] == "12000"
    assert db.execute("SELECT count(*) FROM trades").fetchone()[0] == 0
    if late:
        original["trade_legs"][0]["quote_amount_raw"] = "1"
        db.execute("UPDATE signatures SET body=?", (json.dumps(event),))
        db.commit()
        assert rows(tmp_path) == [] and rows(tmp_path, MINT) == []
    else:
        (tmp_path / "raw" / (SIGNATURE + ".json.gz")).unlink()
        assert rows(tmp_path) == [] and rows(tmp_path, MINT) == []


@pytest.mark.parametrize("opening", [1, 4])
def test_guarded_same_mint_exit_or_partial_then_buy_evaluates_final_inventory(tmp_path, opening):
    from mission_agent.signals.classifier import classify
    from test_frank_multiple_buys import _purchase

    db = tmp_path / "ledger.sqlite"
    ledger = Ledger(db)
    initial = _purchase([MINT])
    first = _b58(bytes([6]) * 64)
    initial["transaction"]["signatures"] = [first]
    initial.update(slot=10, blockTime=AS_OF - 11)
    amount = str(opening * 10**6)
    initial["meta"]["postTokenBalances"][1]["uiTokenAmount"]["amount"] = amount
    transfer = initial["meta"]["innerInstructions"][0]["instructions"][1]
    transfer["parsed"]["info"]["tokenAmount"]["amount"] = amount
    event = classify(first, initial, WALLET)
    ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], "fixture")
    ledger.db.close()
    ledger = collect(tmp_path, mixed_tx(mints=(MINT, MINT)))
    engine = Engine(ledger, load_policy(POLICY))
    result = engine.drain_guarded(until=AS_OF)
    assert result["status"] == "CURRENT"
    assert engine.drain_guarded(until=AS_OF)["processed"] == 0
    assert [r[0] for r in ledger.db.execute("SELECT side FROM trades ORDER BY rowid")] == [
        "BUY", "EXIT" if opening == 1 else "SELL", "REENTRY" if opening == 1 else "ADD"]
    state = engine._state("frank", MINT)
    assert state["current_raw"] == str((opening + 1) * 10**6)
    assert [x["direction"] for x in state["events"]] == (["BUY"] if opening == 1 else ["BUY", "SELL", "BUY"])
    assert [x["direction"] for x in rows(tmp_path, MINT)[:2]] == ["BUY", "SELL"]
    assert ledger.db.execute("SELECT count(*) FROM v1_evaluations WHERE signature=?", (SIGNATURE,)).fetchone()[0] == 1
    assert ledger.db.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0


def test_archive_paging_can_split_one_signature_without_dropping_sibling_buy(tmp_path):
    import gzip
    from mission_agent.signals.classifier import classify

    ledger = Ledger(tmp_path / "ledger.sqlite")
    _both_assets(tmp_path / "assets.json")
    archive = tmp_path / "raw"
    archive.mkdir()
    expected = []
    # 29 earlier rows at this second, followed by a signature containing
    # one sale and two purchases. The purchases straddle the page boundary.
    for i in range(30):
        sig = _b58(bytes([i + 11]) * 64)
        tx = mixed_tx((MINT, UNKNOWN, UNKNOWN) if i == 29 else (MINT, UNKNOWN))
        tx["transaction"]["signatures"] = [sig]
        raw = json.dumps(tx, sort_keys=True, separators=(",", ":")).encode()
        path = archive / (sig + ".json.gz")
        path.write_bytes(gzip.compress(raw))
        event = classify(sig, tx, WALLET)
        assert event.pop("trade_legs")
        event.update(classification="UNKNOWN_NEEDS_REVIEW", classification_reason="AMBIGUOUS_USER_EXCHANGE_ASSETS")
        ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], str(path))
        if i == 29:
            expected.append((sig, 2))
        expected.append((sig, 1))
    def page(cursor=None):
        return read_buys(tmp_path / "ledger.sqlite", tmp_path / "assets.json", days="all",
                         as_of=AS_OF, archive_root=archive, cursor=cursor)
    first = page()
    assert first["next_cursor"] and len(first["rows"]) == 30
    last = page(first["next_cursor"])
    assert last["next_cursor"] is None
    combined = first["rows"] + last["rows"]
    assert [(row["signature"], row["leg_index"]) for row in combined] == expected
    assert len({row["list_row_key"] for row in combined}) == 31
    assert ledger.db.execute("SELECT count(*) FROM trades").fetchone()[0] == 0
