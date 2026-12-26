"""Cross-currency replay through the parser, proof, temporary ledger and archive."""
import gzip
import json

import pytest

from mission_agent.frank.parser import WSOL
from mission_agent.meme.holder_ranks import _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.classifier import USDT, classify
from mission_agent.signals.policy import USDC
from mission_agent.signals.store import Ledger
from test_frank_route_payment import split_route
from test_frank_route_receipt import _route, _replay
from test_frank_swap_amounts import MINT, WALLET


def quoted(tx, mint):
    dp = 9 if mint == WSOL else 6
    for side in ("preTokenBalances", "postTokenBalances"):
        for row in tx["meta"][side]:
            if row["mint"] == USDC:
                row["mint"] = mint
                row["uiTokenAmount"]["decimals"] = dp
                if mint == WSOL:
                    tx["meta"][side.replace("Token", "")][row["accountIndex"]] += int(row["uiTokenAmount"]["amount"])
    for ix in tx["transaction"]["message"]["instructions"] + tx["meta"]["innerInstructions"][0]["instructions"]:
        info = ix.get("parsed", {}).get("info", {})
        if info.get("mint") == USDC:
            info["mint"] = mint
            info["tokenAmount"]["decimals"] = dp
    return tx


@pytest.mark.parametrize("asset,unit,paid,wallet,other,leg", [
    (WSOL, "SOL", "0.01", "0.010075001", "0.000075001", "0.004203"),
    (USDT, "USDT", "10", "10.075001", "0.075001", "4.203"),
])
def test_exact_input_asset_and_split_residual(asset, unit, paid, wallet, other, leg):
    exact = _replay(quoted(_route(), asset))
    assert (exact["paid"], exact["currency"]) == (paid, unit)
    assert exact["swap_amounts"] == dict(dex_amount=paid, wallet_amount=wallet,
                                         instruction_index=0, other_outflow=other, currency=unit)
    whole = _replay(quoted(split_route(), asset))
    assert whole["currency"] is whole["paid"] is None
    route = whole["route_payment"]
    assert (route["currency"], route["route_amount"], route["wallet_amount"]) == (unit, paid, wallet)
    assert route["matched_legs"][0]["paid"] == leg


@pytest.mark.parametrize("fault", ["mixed", "precision", "extra_outbound"])
def test_ambiguous_inputs_do_not_establish_a_price(fault):
    tx = quoted(split_route(), WSOL)
    meta = tx["meta"]
    if fault == "mixed":
        meta["innerInstructions"][0]["instructions"][-2]["parsed"]["info"]["mint"] = USDT
    elif fault == "precision":
        for side in ("preTokenBalances", "postTokenBalances"):
            for row in meta[side]:
                if row["mint"] == WSOL:
                    row["uiTokenAmount"]["decimals"] = 6
        for ix in tx["transaction"]["message"]["instructions"] + meta["innerInstructions"][0]["instructions"]:
            info = ix.get("parsed", {}).get("info", {})
            if info.get("mint") == WSOL:
                info["tokenAmount"]["decimals"] = 6
    else:
        meta["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "4924998"
    assert _replay(tx) is None


def test_paged_unindexed_routes_use_the_archived_payment_currency(tmp_path):
    archive = tmp_path / "raw"
    archive.mkdir()
    db, cfg = tmp_path/"db", tmp_path/"cfg"
    ledger = Ledger(db)
    cfg.write_text(json.dumps({"version": 1, "records": []}))
    expected = []
    for n in range(1, 34):
        asset = WSOL if n % 2 else USDT
        tx = quoted(split_route(), asset)
        sig = _b58(bytes([n]) * 64)
        tx["transaction"]["signatures"] = [sig]
        event = classify(sig, tx, WALLET)
        assert event["classification"] == "UNKNOWN_NEEDS_REVIEW" and USDC not in json.dumps(event)
        assert ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], "placeholder")
        (archive/(sig + ".json.gz")).write_bytes(gzip.compress(json.dumps(tx).encode()))
        expected.append((sig, "SOL" if n % 2 else "USDT"))
    ledger.db.close()

    def page(days="7", **kw):
        return read_buys(db, cfg, days=days, scope="pending", archive_root=archive, as_of=tx["blockTime"]+1, **kw)

    first = page()
    last = page(cursor=first["next_cursor"])
    assert first["next_cursor"] and last["next_cursor"] is None
    rows = first["rows"] + last["rows"]
    assert [(r["signature"], r["route_payment"]["currency"]) for r in rows] == expected
    assert all(r["mint"] == MINT and r["paid"] is r["entry_price_usd"] is r["spent_usd"] is None for r in rows)
    assert [r["list_row_key"] for r in page(days="all")["rows"]] == [r["list_row_key"] for r in first["rows"]]


@pytest.mark.parametrize("asset,amount,unassigned", [
    (WSOL, "0.005777097", "0.000019903"), (USDT, "5.777097", "0.019903"),
])
def test_split_inventory_conserves_the_input_unit(asset, amount, unassigned):
    from test_frank_residual_routes import _retained
    row = _replay(quoted(_retained(), asset))
    assert row["paid"] is row["currency"] is None
    route = row["route_payment"]
    assert route["residual_legs"][0]["input_amount"] == amount
    assert route["unassigned_route_outflow"] == unassigned


@pytest.mark.parametrize("asset,symbol,dex,net_buy,net_sell", [
    (WSOL, "SOL", "0.01", "0.010075001", "0.009924999"),
    (USDT, "USDT", "10", "10.075001", "9.924999"),
])
@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_direct_payments_exclude_other_transfers(tmp_path, side, asset, symbol, dex, net_buy, net_sell):
    from test_frank_swap_amounts import original, SIGNATURE

    tx = quoted(original(side), asset)
    del tx["meta"]["innerInstructions"][0]["instructions"][1:3]
    event = classify(SIGNATURE, tx, WALLET)
    assert event["classification"] == "ACTIVE_TRADE"
    db, cfg, archive = tmp_path/"ledger", tmp_path/"cfg", tmp_path/"archive"
    archive.mkdir()
    ledger = Ledger(db)
    assert ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], "placeholder")
    ledger.db.close()
    cfg.write_text(json.dumps({"version": 1, "records": []}))

    def read():
        row, = read_buys(db, cfg, days="all", scope="pending", archive_root=archive,
                         timeline=True, mint=MINT, as_of=tx["blockTime"]+1)["rows"]
        return row

    field = "paid" if side == "BUY" else "received"
    assert read()[field] is None
    (archive/(SIGNATURE+".json.gz")).write_bytes(gzip.compress(json.dumps(tx).encode()))
    row = read()
    assert (row["currency"], row[field]) == (symbol, dex)
    assert row["swap_amounts"]["wallet_amount"] == (net_buy if side == "BUY" else net_sell)


@pytest.mark.parametrize("fault", [None, "refund_other", "short_funding", "no_sync", "third_party"])
def test_temporary_wsol_requires_funding_and_wallet_refund(fault):
    from test_frank_swap_amounts import CASH, POOL, LEGACY_TOKEN_PROGRAM
    tx = quoted(split_route(), WSOL)
    meta, msg = tx["meta"], tx["transaction"]["message"]
    for side in ("pre", "post"):
        rows = meta[side+"TokenBalances"]
        account = rows.pop(1)["accountIndex"]
        meta[side+"Balances"][account] = 0
    meta["preBalances"][0] += 10_075_001
    system = "11111111111111111111111111111111"
    msg["accountKeys"].append({"pubkey": system, "signer": False})
    meta["preBalances"].append(0)
    meta["postBalances"].append(0)

    def ix(kind, **info):
        return {"programId": system if kind=="transfer" else LEGACY_TOKEN_PROGRAM,
                "stackHeight": 1, "parsed": {"type": kind, "info": info}}

    setup = [ix("initializeAccount3", account=CASH, owner=WALLET, mint=WSOL),
             ix("transfer", source=POOL if fault=="third_party" else WALLET, destination=CASH,
                lamports=10_075_001-int(fault=="short_funding"))]
    if fault != "no_sync":
        setup.append(ix("syncNative", account=CASH))
    msg["instructions"][:0] = setup
    meta["innerInstructions"][0]["index"] = len(setup)
    msg["instructions"].append(ix("closeAccount", account=CASH, owner=WALLET,
                                  destination=POOL if fault=="refund_other" else WALLET))
    row = _replay(tx)
    if fault:
        assert not row or not row.get("route_payment")
    else:
        assert row["paid"] is row["currency"] is None
        assert row["route_payment"]["wallet_amount"] == "0.010075001"
        assert row["route_payment"]["route_amount"] == "0.01"


@pytest.mark.parametrize("asset", [USDC, USDT, WSOL])
@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_wrong_decimals_keep_fact_without_direct_amount_or_conversion(tmp_path, side, asset):
    from test_frank_swap_amounts import original, SIGNATURE

    tx = quoted(original(side, extra=0), asset)
    inner = tx["meta"]["innerInstructions"][0]["instructions"]
    del inner[1:3]
    for key in ("preTokenBalances", "postTokenBalances"):
        for row in tx["meta"][key]:
            if row["mint"] == asset:
                row["uiTokenAmount"]["decimals"] = 2
    inner[0 if side == "BUY" else 1]["parsed"]["info"]["tokenAmount"]["decimals"] = 2
    event = classify(SIGNATURE, tx, WALLET)
    assert event["classification"] == "ACTIVE_TRADE"
    db, cfg, archive = tmp_path/"ledger", tmp_path/"cfg", tmp_path/"archive"
    archive.mkdir()
    ledger = Ledger(db)
    assert ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], "fixture")
    ledger.db.close()
    cfg.write_text(json.dumps({"version": 1, "records": []}))
    (archive/(SIGNATURE+".json.gz")).write_bytes(gzip.compress(json.dumps(tx).encode()))
    row, = read_buys(db, cfg, days="all", scope="pending", archive_root=archive,
                     timeline=True, mint=MINT, as_of=tx["blockTime"]+1)["rows"]
    assert (row["direction"], row["quantity"]) == (side, "4")
    assert row["currency"] is row["paid" if side == "BUY" else "received"] is None
    assert "swap_amounts" not in row


def test_only_bad_leg_loses_amount_and_is_not_sent_for_usd_lookup(tmp_path):
    from test_frank_multiple_buys import _purchase, _store, config, MINT, AS_OF

    tx = _purchase([MINT, MINT], quotes=[USDC, USDT])
    for key in ("preTokenBalances", "postTokenBalances"):
        tx["meta"][key][2]["uiTokenAmount"]["decimals"] = 9
    tx["meta"]["innerInstructions"][1]["instructions"][0]["parsed"]["info"]["tokenAmount"]["decimals"] = 9
    db, cfg = tmp_path/"ledger", tmp_path/"cfg"
    ledger = Ledger(db)
    _store(ledger, tx)
    ledger.db.close()
    config(cfg)
    calls = []

    class Rates:
        def cached_rates(self, keys):
            calls.extend(keys)
            return {key: "1.1" for key in keys}

    bad, good = read_buys(db, cfg, as_of=AS_OF, usd_source=Rates())["rows"]
    assert (good["leg_index"], good["paid"], good["estimated_spent_usd"]) == (0, "12000", "13200")
    assert (bad["leg_index"], bad["quantity"]) == (1, "2")
    assert bad["paid"] is bad["currency"] is bad["spent_usd"] is bad["entry_price_usd"] is None
    assert "estimated_spent_usd" not in bad and "estimated_entry_price_usd" not in bad
    assert calls == [("USDC", AS_OF-1)]
