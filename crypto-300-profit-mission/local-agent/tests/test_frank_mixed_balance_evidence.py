"""An archived instruction and the wallet balances must agree for each asset."""
import json

import pytest

from mission_agent.signals.auto_buy_category import _late_mints
from mission_agent.signals.buy_admission import prove_buy, proven_trade_leg
from mission_agent.signals.classifier import classify
from test_frank_mixed_trade_legs import MINT, SIGNATURE, UNKNOWN, USDC, USDT, WALLET, _buy, mixed_tx
from test_frank_mixed_trade_projection import collect, rows


def _identity(event):
    return {**{k: event[k] for k in ("signature", "wallet", "slot", "block_time")},
            "raw_hash": event["evidence"]["raw_transaction_sha256"]}


def _candidates(event):
    late = {**event, "person_id": "frank"}
    late["late_trade_evidence"] = {key: late.pop(key) for key in
                                   ("classification", "classification_reason", "trade", "trade_legs")}
    row = dict(_identity(event), alert_reason="LATE_ACTIVE_TRADE_REVIEW", person_id="frank")
    return list(_late_mints(late, row))


def _balance(event, mint):
    return next(row for row in event["evidence"]["token_balance_deltas"] if row["mint"] == mint)


@pytest.mark.parametrize("fault", ["delta", "post", "offset", "bool", "scale", "owner", "missing", "duplicate"])
def test_mixed_target_conflict_fails_both_admissions_and_keeps_other_assets(fault):
    event = classify(SIGNATURE, mixed_tx((MINT, UNKNOWN, MINT)), WALLET)
    balances = event["evidence"]["token_balance_deltas"]
    target = _balance(event, UNKNOWN)
    if fault == "delta":
        target["delta"] = "2000001"
    elif fault == "post":
        target["post_amount"] = "2000001"
    elif fault == "offset":
        target.update(pre_amount="1", post_amount="2000001")
    elif fault == "bool":
        target["delta"] = True
    elif fault == "scale":
        target["decimals"] = 6.0
    elif fault == "owner":
        target["owner"] = MINT
    elif fault == "missing":
        balances.remove(target)
    else:
        balances.append(dict(target))
    assert _buy(event, UNKNOWN, 1) is None
    assert _buy(event, UNKNOWN) is None
    assert _buy(event, MINT, 2)["paid"] == "12002"
    assert proven_trade_leg(event, MINT, 0, "SELL") == event["trade_legs"][0]
    assert _candidates(event) == [MINT]


@pytest.mark.parametrize("conflict", [MINT, UNKNOWN, USDC, USDT])
def test_read_only_mixed_list_does_not_republish_a_disputed_amount(tmp_path, conflict):
    ledger = collect(tmp_path, mixed_tx(quotes=(USDC, USDT)))
    db = ledger.db
    event = json.loads(db.execute("SELECT body FROM signatures").fetchone()[0])
    balance = _balance(event, conflict)
    balance["delta"] = str(int(balance["delta"]) + 1)
    db.execute("UPDATE signatures SET body=?", (json.dumps(event),))
    db.commit()
    buys, sales = rows(tmp_path), rows(tmp_path, MINT)
    assert _candidates(event) == ([] if conflict == UNKNOWN else [UNKNOWN])
    if conflict == UNKNOWN:
        assert not buys
    else:
        buy, = buys
        assert buy["quantity"] == "2"
        assert (buy["paid"], buy["currency"]) == ((None, None) if conflict == USDT else ("12001", "USDT"))
        if conflict == USDT:
            assert buy["spent_usd"] is None and buy["entry_price_usd"] is None
            assert _buy(event, UNKNOWN) is None
    if conflict == MINT:
        assert not sales
    else:
        sale, = sales
        assert sale["quantity"] == "1"
        assert (sale["received"], sale["currency"]) == ((None, None) if conflict == USDC else ("12000", "USDC"))
    assert db.execute("SELECT count(*) FROM trades").fetchone()[0] == 2
    assert not db.execute("SELECT 1 FROM outbox").fetchone()
    ledger.db.close()


def test_same_mint_zero_net_needs_both_balances_even_with_offsetting_changes():
    event = classify(SIGNATURE, mixed_tx((MINT, MINT, MINT), sells=(0, 1)), WALLET)
    assert _candidates(event) == [MINT]
    assert _buy(event, MINT)["paid"] == "12002"
    first, second, _ = [b for b in event["evidence"]["token_balance_deltas"] if b["mint"] == MINT]
    first.update(pre_amount="999999", delta="-999999")
    second.update(pre_amount="2000001", delta="-2000001")
    assert _candidates(event) == []
    assert _buy(event, MINT) is None


def test_combined_buys_cannot_inherit_the_first_payment_on_quote_conflict():
    event = classify(SIGNATURE, mixed_tx((MINT, UNKNOWN, UNKNOWN)), WALLET)
    event["evidence"]["token_balance_deltas"][-2]["delta"] = "-12002000001"
    assert _buy(event, UNKNOWN) is None
    partial = prove_buy(event, mint=UNKNOWN, allow_unpriced=True, **_identity(event))
    assert partial["quantity"] == "5" and partial["paid"] is partial["currency"] is None
    assert _candidates(event) == [UNKNOWN]


@pytest.mark.parametrize("late", [True, False])
@pytest.mark.parametrize("conflict", [UNKNOWN, USDT])
def test_original_replay_cannot_silently_override_a_wallet_conflict(tmp_path, late, conflict):
    ledger = collect(tmp_path, mixed_tx(quotes=(USDC, USDT)))
    db = ledger.db
    event = json.loads(db.execute("SELECT body FROM signatures").fetchone()[0])
    trade = {key: event.pop(key) for key in ("classification", "classification_reason", "trade", "trade_legs")}
    reason = "LATE_ACTIVE_TRADE_REVIEW" if late else "AMBIGUOUS_USER_EXCHANGE_ASSETS"
    event.update(classification="UNKNOWN_NEEDS_REVIEW", classification_reason=reason, trade=None)
    if late:
        event["late_trade_evidence"] = trade
    balance = _balance(event, conflict)
    balance["delta"] = str(int(balance["delta"]) + 1)
    db.execute("DELETE FROM trades")
    db.execute("UPDATE signatures SET body=?,alert_reason=?", (json.dumps(event), reason))
    db.commit()
    buys = rows(tmp_path)
    if conflict == UNKNOWN:
        assert buys == []
    else:
        buy, = buys
        assert buy["quantity"] == "2" and buy["paid"] is buy["currency"] is None
    assert rows(tmp_path, MINT)[0]["received"] == "12000"
    assert not db.execute("SELECT 1 FROM trades").fetchone()
    assert not db.execute("SELECT 1 FROM outbox").fetchone()
    ledger.db.close()


def test_reused_quote_cannot_be_spent_before_the_sale_funds_it():
    tx = mixed_tx(sells=(1,))
    meta = tx["meta"]
    buy, sale = meta["innerInstructions"]
    debit = buy["instructions"][0]["parsed"]["info"]["source"]
    sale["instructions"][1]["parsed"]["info"]["destination"] = debit
    for field in ("preTokenBalances", "postTokenBalances"):
        del meta[field][2]
    meta["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "12001000000"
    event = classify(SIGNATURE, tx, WALLET)
    assert _buy(event, MINT)["paid"] == "12000"
    # The net credit still matches, but these balances cannot fund instruction 0.
    _balance(event, USDC).update(pre_amount="0", post_amount="1000000")
    assert _buy(event, MINT) is None
    partial = prove_buy(event, mint=MINT, allow_unpriced=True, **_identity(event))
    assert partial["quantity"] == "1" and partial["paid"] is partial["currency"] is None
