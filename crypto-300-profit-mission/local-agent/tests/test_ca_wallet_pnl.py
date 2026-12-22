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


@pytest.mark.parametrize("kind", ["incomplete", "balance_gap", "opening_balance"])
def test_unknown_order_or_history_only_returns_known_transaction_facts(kind):
    events, complete = priced_events(), kind != "incomplete"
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
    requested = []
    def native_pair(currency):
        requested.append(currency)
        return market(currency)
    result = project(events, snapshot(400), native_pair)
    assert sorted(requested) == sorted([WSOL, USDC])
    groups = {row["mint"]: row for row in result["by_quote"]}
    assert groups[WSOL]["avg_cost"] == sol("1.5")
    assert groups[WSOL]["unrealized"] == sol("0.9")
    assert groups[USDC]["avg_cost"]["value"] == "2"
    assert groups[USDC]["unrealized"]["value"] == "1.2"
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

def tied_trade(name, account, before, after, paid):
    side = "BUY" if after > before else "SELL"
    trade = event(31, before, after, side, ("SOL", 9, paid * 10**9) if paid else None, signature=name)
    trade["balances"][0]["account"] = account
    return trade


def tied_snapshot(**accounts):
    mapped = {{"a": ACCOUNT, "b": OTHER}[name]: value for name, value in accounts.items()}
    return {"raw": sum(mapped.values()), "slot": 32, "observed_at": 133, "accounts": mapped}


@pytest.mark.parametrize("missing", [None, "sale", "mark"])
def test_tied_slot_unique_raw_chain_preserves_independent_costs(missing):
    # FIFO consumes 150 from the 250 @ 4 SOL/coin lot, leaving 100 @ 4 and 200 @ 6.
    rows = [tied_trade("z", ACCOUNT, 0, 250, 10),
            tied_trade("a", ACCOUNT, 250, 450, 12),
            tied_trade("s", ACCOUNT, 450, 300, None if missing == "sale" else 9)]
    result = project([rows[2], rows[0], rows[1]], tied_snapshot(a=300),
                     None if missing == "mark" else market(observed_at=133))
    assert [tx["signature"] for tx in result["transactions"]] == ["z", "a", "s"]
    assert result["avg_cost"]["value"].startswith("5.33333333")
    assert result["realized"] == (None if missing == "sale" else sol(3))
    assert result["unrealized"] == (None if missing == "mark" else sol("-8.8"))


def test_same_slot_repeated_balance_has_only_one_complete_trail():
    rows = [tied_trade("last", ACCOUNT, 0, 500, 10),
            tied_trade("middle", ACCOUNT, 200, 0, 8),
            tied_trade("start", ACCOUNT, 0, 200, 5)]
    result = project(rows, tied_snapshot(a=500), market(observed_at=133))
    assert [tx["signature"] for tx in result["transactions"]] == ["start", "middle", "last"]
    assert (result["avg_cost"], result["realized"], result["unrealized"]) == (sol(2), sol(3), sol(2))


def test_cross_account_same_slot_transfer_establishes_trade_order():
    rows = [tied_trade("a-sale", OTHER, 140, 40, 4), event(31, 160, 20, signature="move"),
            tied_trade("z-buy", ACCOUNT, 0, 160, 8)]
    rows[1]["balances"].append({"account": OTHER, "pre_raw": 0, "post_raw": 140})
    result = project(rows, tied_snapshot(a=20, b=40), market(observed_at=133))
    assert [tx["signature"] for tx in result["transactions"]] == ["z-buy", "a-sale"]
    assert (result["avg_cost"], result["realized"], result["unrealized"]) == (sol(5), sol(-1), sol("-1.56"))
    rows[0]["balances"][0]["pre_raw"] += 1
    gap = project(rows, tied_snapshot(a=20, b=40), market(observed_at=133))
    assert gap["avg_cost"] is gap["realized"] is gap["unrealized"] is None


@pytest.mark.parametrize("sold", [0, 100, 200])
def test_independent_tied_buys_only_invalidate_fifo_fields_that_depend_on_lot_order(sold):
    rows = [tied_trade("y", ACCOUNT, 0, 100, 2), tied_trade("b", OTHER, 0, 100, 7)]
    if sold:
        sale = event(32, 100, 0, "SELL", ("SOL", 9, 10 * 10**9))
        if sold == 200:
            sale["balances"].append({"account": OTHER, "pre_raw": 100, "post_raw": 0})
        rows.append(sale)
    snap = tied_snapshot(a=100 if sold == 0 else 0, b=0 if sold == 200 else 100)
    result = project(rows, snap, market(observed_at=133))
    if sold == 0:
        assert result["avg_cost"] == sol("4.5") and result["unrealized"] == sol("-4.2")
    elif sold == 100:
        assert result["avg_cost"] is result["realized"] is result["unrealized"] is None
    else:
        assert result["realized"] == sol(1) and result["avg_cost"] is None


def test_same_slot_reports_only_values_shared_by_every_valid_balance_order():
    from itertools import permutations
    from random import Random

    rng = Random(344109)
    unique = ambiguous = 0
    fields = ("avg_cost", "realized", "unrealized")
    for case in range(42):
        accounts = {ACCOUNT: 0, OTHER: 0}
        rows = []
        for idx in range(5):
            account = ACCOUNT if case % 6 == 0 else rng.choice(list(accounts))
            old = accounts[account]
            change = rng.choice([-1, 1]) if old and case % 6 else 1
            new = old + change
            rows.append(tied_trade(f"{case}-{idx}", account, old * 100, new * 100,
                                   rng.choice([1, 2, 3, None])))
            accounts[account] = new
        snap = {"raw": sum(accounts.values()) * 100, "slot": 45, "observed_at": 200,
                "accounts": {k: v * 100 for k, v in accounts.items()}}
        candidates = []
        for sequence in permutations(rows):
            state = {ACCOUNT: 0, OTHER: 0}
            for row in sequence:
                b, = row["balances"]
                if state[b["account"]] != b["pre_raw"]:
                    break
                state[b["account"]] = b["post_raw"]
            else:
                ordered = [dict(row, slot=31+n) for n, row in enumerate(sequence)]
                candidates.append(project(ordered, snap, market(observed_at=200)))
        assert candidates
        unique += len(candidates) == 1
        ambiguous += len(candidates) > 1
        rng.shuffle(rows)
        tied = project(rows, snap, market(observed_at=200))
        for field in fields:
            if len(candidates) == 1 or tied[field] is not None:
                assert all(tied[field] == option[field] for option in candidates), (case, field)
    assert unique and ambiguous

def test_realized_sales_by_settlement_currency_without_trade_time_exchange_rate():
    rows = [event(10, 0, 100, "BUY", (WSOL, 9, 2_000_000_000)),
            event(11, 100, 0, "SELL", (WSOL, 9, 3_000_000_000)),
            event(12, 0, 100, "BUY", (USDC, 6, 3_000_000)),
            event(13, 100, 0, "SELL", (USDC, 6, 5_000_000))]
    result = project(rows, snapshot(0, 15, 120), lambda _: pytest.fail("no open inventory"))
    groups = {row["mint"]: row for row in result["by_quote"]}
    assert result["realized"] is result["unrealized"] is result["avg_cost"] is None
    assert groups[WSOL]["realized"] == sol(1)
    assert groups[USDC]["realized"] == {"value": "2", "mint": USDC, "denomination": "USDC"}
    assert all(row["avg_cost"] is row["unrealized"] is None for row in groups.values())
    # The second sale is in USDC, but its FIFO acquisition has no basis.
    rows[2]["quote"] = None
    result = project(rows, snapshot(0, 15, 120))
    groups = {row["mint"]: row for row in result["by_quote"]}
    assert result["realized"] is groups[USDC]["realized"] is None
    assert groups[WSOL]["realized"] == sol(1)


def test_mixed_sale_preserves_global_fifo_and_missing_quote_pair():
    rows = [event(10, 0, 200, "BUY", (WSOL, 9, 3_000_000_000)),
            event(11, 200, 400, "BUY", (USDC, 6, 2_000_000)),
            event(12, 400, 250, "SELL", (USDC, 6, 8_000_000))]
    result = project(rows, snapshot(250, 15, 120), market(USDC, observed_at=120))
    groups = {row["mint"]: row for row in result["by_quote"]}
    assert groups[USDC]["realized"] is None
    assert groups[USDC]["remaining_token_raw"] == "200"
    assert groups[USDC]["avg_cost"]["value"] == "1" and groups[USDC]["unrealized"]["value"] == "2.8"
    assert groups[WSOL]["remaining_token_raw"] == "50"
    assert groups[WSOL]["avg_cost"] == sol("1.5") and groups[WSOL]["unrealized"] is None


def test_many_same_slot_forced_transitions_are_unlimited(monkeypatch):
    from mission_agent.meme import wallet_pnl
    monkeypatch.setattr(wallet_pnl, "JOINT_ORDER_ALTERNATIVES", 0)
    rows = [tied_trade(f"buy-{n:03d}", ACCOUNT, n*100, (n+1)*100, 2) for n in range(48)]
    for n, row in enumerate(rows):
        row["balances"].append({"account": OTHER, "pre_raw": 0, "post_raw": 0})
    sale = event(32, 4800, 4700, "SELL", (WSOL, 9, 3_000_000_000))
    result = project(list(reversed(rows)) + [sale], tied_snapshot(a=4700), market(observed_at=133))
    assert len(result["transactions"]) == 49
    assert result["avg_cost"] == sol(2) and result["realized"] == sol(1)
    assert result["unrealized"] == sol("18.8")


def test_market_snapshot_keeps_directly_quoted_prices_by_settlement_mint():
    from mission_agent.meme.market import DexScreenerMarketClient
    def pair(currency, price, liquidity):
        return {"chainId": "solana", "baseToken": {"address": MINT}, "quoteToken": {"address": currency},
                "liquidity": {"usd": liquidity}, "priceNative": price, "priceUsd": "9999"}
    native = DexScreenerMarketClient()._snapshot_from_payload(MINT, [
        pair(USDC, "0.1", 20), pair(WSOL, "3", 30), pair(USDC, "4", 25),
        {**pair(USDC, "777", 90), "baseToken": {"address": USDC}, "quoteToken": {"address": MINT}},
    ], 120, None)
    rows = [event(10, 0, 100, "BUY", (WSOL, 9, 1_000_000_000)),
            event(11, 100, 200, "BUY", (USDC, 6, 3_000_000))]
    result = project(rows, snapshot(200, 15, 120), native)
    groups = {row["mint"]: row for row in result["by_quote"]}
    assert groups[WSOL]["unrealized"] == sol(2)
    assert groups[USDC]["unrealized"]["value"] == "1"
    assert result["unrealized"] is None


def test_mark_far_after_balance_does_not_create_unrealized_pnl():
    for mark_time in (405,1000):
        result=project(priced_events(),snapshot(),market(observed_at=mark_time))
        assert result["avg_cost"]==sol(2)
        assert result["realized"]==sol(2)
        assert result["unrealized"] is None and result["mark_observed_at"] is None
        assert all(row["unrealized"] is None for row in result["by_quote"])
    boundary=project(priced_events(),snapshot(),market(observed_at=404))
    assert boundary["mark_observed_at"]==404

def test_mark_far_before_later_balance_does_not_create_unrealized_pnl():
    result=project(priced_events(),snapshot(observed_at=1000),market(observed_at=104))
    assert result["avg_cost"]==sol(2)
    assert result["realized"]==sol(2)
    assert result["unrealized"] is None and result["mark_observed_at"] is None
