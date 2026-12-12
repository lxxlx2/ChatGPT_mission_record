"""Check sale and buy projections against a bound ledger original."""
import gzip
import json

import pytest

from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.classifier import classify
from mission_agent.signals.store import Ledger
from test_frank_swap_amounts import MINT, SIGNATURE, WALLET, original


class Cached:
    def cached_rates(self, keys):
        return {key: "1.001" for key in keys}


@pytest.mark.parametrize("direction", ["BUY", "SELL"])
@pytest.mark.parametrize("routed", [False, True])
def test_detail_and_buy_list_share_bound_swap_not_wallet_total(tmp_path, direction, routed):
    tx = original(direction)
    if not routed:
        tx["meta"]["innerInstructions"][0]["instructions"][1:3] = []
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
