import pytest

from mission_agent.market.sol_usd import USDC, WSOL
from mission_agent.meme.wallet_pnl import project_wallet_pnl
from mission_agent.signals.classifier import USDT


MINT = "1" * 31 + "2"
OWNER = "1" * 31 + "3"
ACCOUNT = "1" * 31 + "4"
OTHER = "1" * 31 + "5"


def event(slot, before, after, side=None, quote=None, *, signature=None):
    return {"signature": signature or f"sig-{slot}", "slot": slot, "block_time": slot + 100,
            "balances": [{"account": ACCOUNT, "pre_raw": before, "post_raw": after}],
            "side": side, "quote": quote}


def priced_events():
    return [event(1, 0, 200, "BUY", ("SOL", 9, 3_000_000_000)),
            event(2, 200, 500, "BUY", (WSOL, 9, 6_000_000_000)),
            event(3, 500, 250, "SELL", ("SOL", 9, 6_000_000_000))]


def snapshot(total=250, slot=4, observed_at=104):
    return {"raw": total, "slot": slot, "observed_at": observed_at, "accounts": {ACCOUNT: total, OTHER: 0}}


def market(quote=WSOL, observed_at=104):
    return {"status": "OK", "source": "DEXSCREENER_API", "chain": "solana", "mint": MINT,
            "observed_at": observed_at, "main_pair": {
                "base_address": MINT, "quote_address": quote, "price_native": "2.4",
            }}


def project(movements, balance=None, mark=None, complete=True):
    return project_wallet_pnl(MINT, OWNER, 2, movements, history_complete=complete, balance=balance, market=mark)


def sol(value):
    return {"value": str(value), "mint": WSOL, "denomination": "SOL"}


def test_fifo_uses_oldest_lots_for_sales_then_marks_remaining_quote_units():
    calls = []

    def load_mark(quote_mint):
        calls.append(quote_mint)
        return market(quote_mint)

    result = project(list(reversed(priced_events())), snapshot(), load_mark)
    assert result["basis"] == "GROSS_FIFO_EXCLUDING_NETWORK_FEES"
    assert (result["mint"], result["owner"]) == (MINT, OWNER)
    assert result["balance"] == {"raw": "250", "slot": 4, "observed_at": 104}
    assert result["avg_cost"] == sol(2)
    assert result["realized"] == sol(2)
    assert result["unrealized"] == sol(1)
    assert result["mark_observed_at"] == 104
    assert calls == [WSOL]
    assert [row["side"] for row in result["transactions"]] == ["BUY", "BUY", "SELL"]
    assert result["transactions"][-1] == {
        "signature": "sig-3", "slot": 3, "block_time": 103, "side": "SELL", "token_raw": "250",
        "quote": {"mint": WSOL, "denomination": "SOL", "decimals": 9, "raw": "6000000000"},
    }


@pytest.mark.parametrize("kind", ["incomplete", "same_slot", "balance_gap", "opening_balance"])
def test_unknown_order_or_history_only_returns_known_transaction_facts(kind):
    events, complete = priced_events(), kind != "incomplete"
    if kind == "same_slot":
        events[1]["slot"] = events[0]["slot"]
    if kind == "balance_gap":
        events[-1]["balances"][0]["pre_raw"] += 1
    if kind == "opening_balance":
        events[0]["balances"][0]["pre_raw"] = 1
    result = project(events, snapshot(), lambda _: pytest.fail("unexpected mark"), complete=complete)
    assert len(result["transactions"]) == 3
    assert result["avg_cost"] is result["realized"] is result["unrealized"] is None


def test_unpriced_transfer_in_cannot_substitute_zero_basis_for_realized():
    events = [event(1, 0, 100),
              event(2, 100, 300, "BUY", (WSOL, 9, 4_000_000_000)),
              event(3, 300, 200, "SELL", (WSOL, 9, 3_000_000_000))]
    result = project(events, snapshot(200), market())
    assert result["realized"] is None
    assert result["avg_cost"] == sol(2)
    assert result["unrealized"] == sol("0.8")
    assert len(result["transactions"]) == 2


def test_mixed_quote_and_unpriced_sale_never_look_like_a_single_profit_amount():
    events = priced_events()
    events[1]["quote"] = (USDC, 6, 6_000_000)
    events[-1]["balances"][0]["post_raw"] = 400
    result = project(events, snapshot(400), lambda _: pytest.fail("unexpected mark"))
    assert result["realized"] == sol("4.5")
    assert result["avg_cost"] is result["unrealized"] is None

    events[-1]["quote"] = None
    result = project(events, snapshot(400))
    assert result["transactions"][-1]["quote"] is None
    assert result["realized"] is None


@pytest.mark.parametrize("balance", [
    snapshot(249), snapshot(slot=2), snapshot(observed_at=102),
    {**snapshot(), "accounts": {ACCOUNT: 249, OTHER: 1}},
])
def test_snapshot_must_follow_events_and_reconcile_every_reported_account(balance):
    result = project(priced_events(), balance, lambda _: pytest.fail("unexpected mark"))
    assert result["realized"] is None
    assert result["avg_cost"] is result["unrealized"] is None


def test_complete_window_realized_survives_an_absent_balance():
    result = project(priced_events())
    assert result["realized"] == sol(2)
    assert result["avg_cost"] is result["unrealized"] is None


def test_market_aligned_by_quote_mint_and_time_and_never_from_usd():
    for mark in [market(USDC), market(observed_at=102), {**market(), "mint": OTHER}]:
        result = project(priced_events(), snapshot(), mark)
        assert result["avg_cost"] == sol(2)
        assert result["unrealized"] is result["mark_observed_at"] is None


def test_known_stable_quotes_keep_exact_denomination():
    events = [event(1, 0, 250, "BUY", (USDT, 6, 5_000_000))]
    result = project(events, snapshot(), market(USDC))
    assert result["avg_cost"] == {"value": "2", "mint": USDT, "denomination": "USDT"}
    assert result["transactions"][0]["quote"]["denomination"] == "USDT"
    assert result["unrealized"] is None
    result = project(events, snapshot(), market(USDT))
    assert result["unrealized"] == {"value": "1", "mint": USDT, "denomination": "USDT"}


def test_internal_transfer_updates_account_continuity_without_creating_lots():
    transfer = event(2, 200, 100)
    transfer["balances"].append({"account": OTHER, "pre_raw": 0, "post_raw": 100})
    result = project([priced_events()[0], transfer],
                     {**snapshot(200), "accounts": {ACCOUNT: 100, OTHER: 100}}, market())
    assert len(result["transactions"]) == 1
    assert result["avg_cost"] == sol("1.5")
    assert result["unrealized"] == sol("1.8")
