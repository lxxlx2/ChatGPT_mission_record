"""Check sale and buy projections against a bound ledger original."""
import gzip
import json

import pytest

from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.classifier import classify
from mission_agent.signals.store import Ledger
from test_frank_swap_amounts import MINT, OTHER, OUTPUT, RECIPIENT, SIGNATURE, WALLET, original, transfer


class Cached:
    def cached_rates(self, keys):
        return {key: "1.001" for key in keys}


def project(tmp_path, tx):
    event = classify(SIGNATURE, tx, WALLET)
    archive = tmp_path / "raw"
    archive.mkdir()
    source = archive / (SIGNATURE + ".json.gz")
    source.write_bytes(gzip.compress(json.dumps(tx).encode()))
    cfg = tmp_path / "qualifications.json"
    cfg.write_text(json.dumps({"version": 1, "records": [{
        "chain": "solana", "mint": MINT, "name": "Swap", "source": "fixture",
        "status": "VERIFIED_MEME", "observed_at": tx["blockTime"] - 1,
    }]}))
    db = tmp_path / "forward.sqlite"
    ledger = Ledger(db)
    assert ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], "fixture")
    indexed = ledger.db.execute("SELECT body FROM signatures").fetchone()[0]

    def rows(timeline=True, cached=False):
        return read_buys(db, cfg, as_of=tx["blockTime"] + 1, days="all",
                         mint=MINT if timeline else None, timeline=timeline,
                         archive_root=archive, usd_source=Cached() if cached else None)["rows"]

    return rows, ledger, source, indexed


@pytest.mark.parametrize("direction", ["BUY", "SELL"])
@pytest.mark.parametrize("routed", [False, True])
def test_detail_and_buy_list_share_bound_swap_not_wallet_total(tmp_path, direction, routed):
    tx = original(direction)
    if not routed:
        tx["meta"]["innerInstructions"][0]["instructions"][1:3] = []
    rows, ledger, source, indexed = project(tmp_path, tx)
    buy = direction == "BUY"
    field = "paid" if buy else "received"
    detail, = rows()
    assert detail[field] == "10" and detail["currency"] == "USDC"
    assert detail["swap_amounts"]["wallet_amount"] == ("10.075001" if buy else "9.924999")
    assert detail["swap_amounts"]["other_outflow"] == "0.075001"
    if buy:
        entry, = rows(False)
        assert entry["paid"] == detail["paid"] and entry["swap_amounts"] == detail["swap_amounts"]
        assert entry["spent_usd"] is None and entry["entry_price_usd"] is None
        assert "estimated_spent_usd" not in entry
        estimate, = rows(False, True)
        assert estimate["estimated_spent_usd"] == "10.01"
        assert estimate["estimated_entry_price_usd"] == "2.5025"
    else:
        assert rows(False) == []

    # Losing the bound original must not turn an external transfer into a fill.
    tx["meta"]["fee"] += 1
    source.write_bytes(gzip.compress(json.dumps(tx).encode()))
    unresolved, = rows()
    assert unresolved[field] is None and unresolved["currency"] is None
    assert "swap_amounts" not in unresolved
    assert ledger.db.execute("SELECT body FROM signatures").fetchone()[0] == indexed


@pytest.mark.parametrize("direction", ["BUY", "SELL"])
@pytest.mark.parametrize("target_transfer,nested", [(False, True), (True, True), (True, False)])
def test_second_instruction_cannot_distort_fill_or_unit_price(tmp_path, direction, target_transfer, nested):
    tx = original(direction)
    buy = direction == "BUY"
    meta, msg = tx["meta"], tx["transaction"]["message"]
    del meta["innerInstructions"][0]["instructions"][1:3]
    if target_transfer:
        # Wallet already held enough to transfer 0.075001 tokens after selling four.
        msg["instructions"][1] = transfer(OUTPUT, OTHER, MINT, 75_001, WALLET)
        for key in ("preTokenBalances", "postTokenBalances"):
            meta[key][-1]["mint"] = MINT
        meta["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "5000000" if buy else "25000000"
        if buy:
            meta["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "3924999"
        else:
            meta["preTokenBalances"][0]["uiTokenAmount"]["amount"] = "4075001"
    if nested:
        transfer_ix = msg["instructions"][1]
        msg["accountKeys"].append({"pubkey": RECIPIENT, "signer": False})
        meta["preBalances"].append(10000)
        meta["postBalances"].append(10000)
        msg["instructions"][1] = {"programId": RECIPIENT, "accounts": [
            WALLET, transfer_ix["parsed"]["info"]["source"], OTHER], "data": ""}
        meta["innerInstructions"].append({"index": 1, "instructions": [transfer_ix]})

    rows, ledger, source, indexed = project(tmp_path, tx)
    field = "paid" if buy else "received"
    detail, = rows()
    if nested:
        assert detail[field] is None and detail["currency"] is None
        assert detail["quantity"] == (None if target_transfer else "4")
        assert "swap_amounts" not in detail
    else:
        assert detail[field] == "10" and detail["quantity"] == "4"
        assert detail["swap_amounts"]["other_token_outflow"] == "0.075001"
    if buy:
        entry, = rows(False, True)
        assert entry["paid"] == detail["paid"] and entry["quantity"] == detail["quantity"]
        assert entry.get("estimated_entry_price_usd") == (None if nested else "2.5025")
    source.unlink()
    unresolved, = rows()
    assert unresolved[field] is None
    assert unresolved["quantity"] == (None if target_transfer else "4")
    assert ledger.db.execute("SELECT body FROM signatures").fetchone()[0] == indexed
