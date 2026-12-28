"""Signed mixed-router transactions must be attributed in the CA wallet projection only."""
import pytest

from mission_agent.meme.history_classification import resolve_history_classification
from mission_agent.meme.wallet_trade_replay import _observed
from mission_agent.signals.classifier import classify
from mission_agent.signals.policy import USDC
from test_frank_route_receipt import _route
from test_frank_route_sale import sale
from test_frank_swap_amounts import MINT, SIGNATURE, WALLET, HOP, original


@pytest.mark.parametrize("factory,side", [
    (_route, "BUY"), (sale, "SELL"), (original, "BUY"), (lambda: original("SELL"), "SELL")
])
def test_wallet_dex_quote_excludes_outer_debit(factory, side):
    tx = factory()
    # Separate wallet debit of 0.075001 USDC is outside the exchange instruction.
    assert _observed(tx, SIGNATURE, MINT, WALLET, 6) == {
        "side": side, "token_raw": "4000000", "quote_mint": USDC, "quote_decimals": 6,
        "quote_raw": "10000000", "unresolved": False,
    }
    event = classify(SIGNATURE, tx, WALLET)
    result = resolve_history_classification(event, SIGNATURE, tx, WALLET, MINT)
    assert result["trade"]["swap_amounts"]["wallet_amount"] == ("10.075001" if side == "BUY" else "9.924999")
    assert classify(SIGNATURE, tx, WALLET) == event
    assert resolve_history_classification(event, SIGNATURE, tx, WALLET, MINT, include_program_wallets=False) == event


@pytest.mark.parametrize("prior", [0, 200001])
def test_wallet_recognizes_target_but_does_not_allocate_split_cost(prior):
    tx = _route(change=123, prior=prior)
    assert _observed(tx, SIGNATURE, MINT, WALLET, 6) == {
        "side": "BUY", "token_raw": "4000000", "quote_mint": None,
        "quote_raw": None, "quote_decimals": None, "unresolved": False,
    }
    assert _observed(tx, SIGNATURE, HOP, WALLET, 6)["side"] is None


@pytest.mark.parametrize("fault", ["stale", "owner", "signature", "metadata", "authority", "failed"])
def test_wallet_cannot_bind_another_route(fault):
    tx = _route(change=8)
    raw = classify(SIGNATURE, tx, WALLET)
    owner, signature = WALLET, SIGNATURE
    if fault == "stale":
        tx["meta"]["logMessages"].append("different original")
    elif fault == "owner":
        owner = HOP
    elif fault == "signature":
        signature = SIGNATURE[::-1]
    elif fault == "metadata":
        tx["meta"]["innerInstructions"] = None
    elif fault == "failed":
        tx["meta"]["err"] = {"InstructionError": [0, "GenericError"]}
    else:
        tx["meta"]["innerInstructions"][0]["instructions"][1]["parsed"]["info"]["authority"] = HOP
    if fault in ("authority", "failed", "metadata"):
        raw = classify(SIGNATURE, tx, WALLET)
    assert resolve_history_classification(raw, signature, tx, owner, MINT) == raw


def _movement(tx):
    from mission_agent.meme.wallet_pnl_evidence import wallet_movement

    event = resolve_history_classification(classify(SIGNATURE, tx, WALLET), SIGNATURE, tx, WALLET, MINT)
    return wallet_movement(tx, SIGNATURE, tx["slot"], WALLET, MINT, 6, event, event.get("trade") or {})


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_wallet_unproved_second_debit_is_never_used_as_the_swap_amount(side):
    tx = original(side)
    del tx["meta"]["innerInstructions"][0]["instructions"][1:3]
    tx["transaction"]["message"]["instructions"][1]["parsed"]["info"]["authority"] = HOP
    result = _movement(tx)
    assert result["side"] == side
    assert result["quote"] is None


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_wallet_quote_and_fifo_follow_swap_before_separate_token_outflow(side):
    from mission_agent.meme.wallet_pnl import project_wallet_pnl
    from test_frank_swap_amounts import OUTPUT, OTHER, transfer

    tx = original(side)
    buy = side == "BUY"
    meta = tx["meta"]
    del meta["innerInstructions"][0]["instructions"][1:3]
    tx["transaction"]["message"]["instructions"][1] = transfer(OUTPUT, OTHER, MINT, 75_001, WALLET)
    for key in ("preTokenBalances", "postTokenBalances"):
        meta[key][-1]["mint"] = MINT
    meta["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "5000000" if buy else "25000000"
    meta["postTokenBalances" if buy else "preTokenBalances"][0]["uiTokenAmount"]["amount"] = (
        "3924999" if buy else "4075001")
    assert _observed(tx, SIGNATURE, MINT, WALLET, 6) == {
        "side": side, "token_raw": "4000000", "quote_mint": USDC,
        "quote_decimals": 6, "quote_raw": "10000000", "unresolved": False,
    }
    events = [_movement(tx)]
    if not buy:
        events.insert(0, dict(signature="prior", slot=tx["slot"] - 1, side="BUY",
                              quote=(USDC, 6, 4_075_001),
                              balances=[dict(account=OUTPUT, pre_raw=0, post_raw=4_075_001)]))
    balance = dict(slot=tx["slot"] + 1, observed_at=tx["blockTime"] + 1, raw=3_924_999 if buy else 0)
    pnl = project_wallet_pnl(MINT, WALLET, 6, events, history_complete=True, balance=balance)
    assert len(pnl["transactions"]) == len(events)
    observed = pnl["transactions"][-1]
    assert observed["token_raw"] == "4000000" and observed["quote"]["raw"] == "10000000"
    if buy:
        assert pnl["avg_cost"]["value"] == "2.5"
        assert pnl["by_quote"][0]["remaining_token_raw"] == "3924999"
    else:
        assert pnl["realized"]["value"] == "6"
        assert pnl["by_quote"][0]["sold_token_raw"] == "4000000"

    # Unbound target payments cannot turn the whole signature's net movement into a fill.
    tx["transaction"]["message"]["instructions"][1]["parsed"]["info"]["authority"] = HOP
    unresolved = _movement(tx)
    assert unresolved["unresolved"] and unresolved["side"] is None and unresolved["quote"] is None
