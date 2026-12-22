"""Offline purchase, evidence, category and mail boundaries."""
import json

import pytest

from mission_agent.frank.parser import WSOL
from mission_agent.meme.holder_ranks import _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.auto_buy_category import KeylessBuyCategory
from mission_agent.signals.buy_admission import BACKPACK_MINT, admit_buy, prove_buy, qualification
from mission_agent.signals.policy import USDC
from mission_agent.signals.scanner import Scanner
from mission_agent.signals.store import Ledger
from test_frank_category_rechecks import _transport
from test_frank_rebuild_buys import AS_OF, MINT, UNKNOWN, BP, config, put
from test_frank_route_receipt import _route, SIGNATURE, WALLET, MINT as ROUTE_MINT


def composite(tmp_path):
    ledger = Ledger(tmp_path/"ledger")
    put(ledger, 51)
    row = ledger.db.execute("SELECT * FROM signatures").fetchone()
    identity = {k: row[k] for k in ("signature", "wallet", "slot", "block_time", "raw_hash")}
    event = json.loads(row["body"])
    event["classification_reason"] = "SIGNED_DEX_SWAP_SINGLE_TARGET_PRIMARY_QUOTE_WITH_AUXILIARY_LEGS"
    trade = event["trade"]
    trade["quote_legs"].append(dict(asset="SOL", raw_delta="17000001", decimals=9))
    changed = [{"mint": asset, "delta": value, "decimals": dp}
               for asset, value, dp in sorted([(MINT, "1000000", 6), (WSOL, "17000001", 9), (USDC, "-500000", 6)])]
    event["classification_details"].update(changed_assets=changed, quote_assets=[USDC, WSOL])
    return event, dict(identity, mint=MINT)


def test_receipt_and_category_do_not_authorize_composite_delivery(tmp_path):
    event, identity = composite(tmp_path)
    path = tmp_path/"assets"
    config(path)
    assets = qualification(path, AS_OF)
    fact = prove_buy(event, **identity, allow_unpriced=True)
    assert fact["quantity"] == "1" and fact["paid"] is fact["currency"] is None
    assert admit_buy(event, {}, **identity, allow_unpriced=True) is None
    assert admit_buy(event, assets, **identity, allow_unpriced=True)["paid"] is None
    assert admit_buy(event, assets, **identity) is None
    event["trade"]["quote_legs"].pop()
    assert admit_buy(event, assets, **identity) is None
    assert prove_buy(event, **identity, allow_unpriced=True) is None


@pytest.mark.parametrize("fault", ["second_debit", "zero", "duplicate", "bad_dp", "invented_balance",
                                    "unexpected_asset", "unsigned", "fake_index", "two_targets", "wrong_hash"])
def test_auxiliary_inconsistency_cannot_create_purchase(tmp_path, fault):
    event, identity = composite(tmp_path)
    trade = event["trade"]
    leg = trade["quote_legs"][-1]
    if fault == "second_debit":
        leg["raw_delta"] = "-100"
    elif fault == "zero":
        leg["raw_delta"] = "0"
    elif fault == "duplicate":
        trade["quote_legs"].append(dict(leg))
    elif fault == "bad_dp":
        leg["decimals"] = 6
    elif fault == "invented_balance":
        trade["referenced_post_raw"] = "99999999"
    elif fault == "unexpected_asset":
        leg["asset"] = UNKNOWN
    elif fault == "unsigned":
        event["frank_is_signer"] = False
    elif fault == "fake_index":
        identity["leg_index"] = 4
    elif fault == "two_targets":
        event["classification_details"]["target_assets"].append(UNKNOWN)
    elif fault == "wrong_hash":
        identity["raw_hash"] = "2"*64
    assert prove_buy(event, **identity, allow_unpriced=True) is None


def test_scope_pagination_and_no_price_side_effects(tmp_path):
    path, cfg = tmp_path/"ledger", tmp_path/"assets"
    config(cfg)
    ledger = Ledger(path)
    for index, mint in enumerate([MINT, BP, BACKPACK_MINT], 1):
        put(ledger, index, mint=mint)
    for index, kind in enumerate(("passive", "failed", "mismatched"), 4):
        put(ledger, index, kind=kind, mint=UNKNOWN)
    wanted = [put(ledger, i, mint=UNKNOWN) for i in range(10, 43)]
    pending = dict(scope="pending", as_of=AS_OF, days="all", usd_source=object())
    page = read_buys(path, cfg, **pending)
    assert len(page["rows"]) == 30 and page["scope"] == "pending"
    assert all(row["pending_reason"] and "usd_row_key" not in row for row in page["rows"])
    assert page["list_refresh_supported"] is True
    assert len({row["list_row_key"] for row in page["rows"]}) == 30
    cursor = page["next_cursor"]
    put(ledger, 55, mint=UNKNOWN)
    tail = read_buys(path, cfg, cursor=cursor, **pending)
    assert [r["signature"] for r in page["rows"]+tail["rows"]] == wanted[::-1]
    assert tail["next_cursor"] is None
    with pytest.raises(ValueError, match="INVALID_OR_STALE_CURSOR"):
        read_buys(path, cfg, as_of=AS_OF, days="all", cursor=cursor)
    with pytest.raises(ValueError, match="INVALID_BUY_QUERY"):
        read_buys(path, cfg, refresh_usd=True, **pending)
    assert not read_buys(path, cfg, mint=MINT, **pending)["rows"]
    assert not read_buys(path, cfg, mint=UNKNOWN, days="all", as_of=AS_OF)["rows"]
    assert len(read_buys(path, cfg, days="all", as_of=AS_OF)["rows"]) == 1


def test_fresh_unindexed_route_discovered_once_without_trade_or_mail(tmp_path):
    raw = _route(change=83)
    path = tmp_path/"ledger"
    ledger = Ledger(path)
    checkpoint = _b58(bytes(64))
    ledger.checkpoint(WALLET, checkpoint, 1)
    clock = [raw["blockTime"]+2]
    calls = []
    wire = _transport(clock, [404, ["Solana Meme"]], calls)

    def worker():
        return KeylessBuyCategory(ledger.db, collect=wire, clock=lambda: clock[0])

    class Local:
        def signatures(self, before=None):
            return [dict(signature=SIGNATURE, slot=raw["slot"], blockTime=raw["blockTime"]),
                    dict(signature=checkpoint, slot=1)]

        def transaction(self, signature):
            assert signature == SIGNATURE
            return raw

    worker()
    Scanner(ledger, {WALLET: "frank"}, tmp_path/"raw", rpcs={WALLET: Local()}, mode="LIVE").cycle(WALLET)
    ledger.db.close()
    ledger = Ledger(path)
    assert worker().refresh()["requests"] == 1
    assert worker().refresh()["requests"] == 0
    read = dict(archive_root=tmp_path/"raw", days="all")
    pending_row, = read_buys(path, None, as_of=clock[0], scope="pending", **read)["rows"]
    assert pending_row["mint"] == ROUTE_MINT
    clock[0] += 4*3600
    assert worker().refresh()["requests"] == 1
    assert worker().refresh()["requests"] == 0
    assert [mint for mint, _ in calls] == [ROUTE_MINT, ROUTE_MINT]
    assert not read_buys(path, None, as_of=clock[0], scope="pending", **read)["rows"]
    buy, = read_buys(path, None, as_of=clock[0], **read)["rows"]
    assert buy["mint"] == ROUTE_MINT and buy["paid"] is None
    assert pending_row["list_row_key"] == buy["list_row_key"]
    for table in ("positions", "trades", "signals", "outbox"):
        assert not ledger.db.execute(f"SELECT 1 FROM {table}").fetchone()
