"""Route leg amounts must reconcile per pool without allocating any unsold hop."""
import gzip
import json

import pytest

from mission_agent.meme.holder_ranks import LEGACY_TOKEN_PROGRAM, _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.classifier import classify
from mission_agent.signals.policy import USDC
from mission_agent.signals.store import Ledger
from test_frank_route_payment import split_route
from test_frank_route_receipt import _replay
from test_frank_swap_amounts import CASH, HOP, MINT, POOL, SIGNATURE, VIA, WALLET, transfer


def _retained(prior=13_198, parts=1):
    tx = split_route(change=7_831, prior=prior)
    msg, meta = tx["transaction"]["message"], tx["meta"]
    route = msg["instructions"][0]
    inner = meta["innerInstructions"][0]["instructions"]

    def account(num, mint, owner, start, end):
        addr = _b58(bytes([num])*32)
        i = len(msg["accountKeys"])
        msg["accountKeys"].append({"pubkey": addr, "signer": False})
        route["accounts"].append(addr)
        for side, qty in (("pre", start), ("post", end)):
            meta[side+"Balances"].append(0)
            if mint:
                meta[side+"TokenBalances"].append(dict(
                    accountIndex=i, mint=mint, owner=owner, programId=LEGACY_TOKEN_PROGRAM,
                    uiTokenAmount={"decimals": 6, "amount": str(qty)}))
        return addr

    # Two distinct counterparties. Isolate each pool vault's balance change.
    pool = account(78, None, None, 0, 0)
    cash = account(79, USDC, POOL, 1_000_000, 6_777_097)
    target = account(80, MINT, pool, 3_000_000, 1_444_979)
    hop = account(81, HOP, pool, 100_000, 664_469 - 383*parts)
    meta["postTokenBalances"][4]["uiTokenAmount"]["amount"] = "14222903"
    meta["postTokenBalances"][5]["uiTokenAmount"]["amount"] = "427700"
    meta["postTokenBalances"][3]["uiTokenAmount"]["amount"] = "1555021"
    inner[1]["accounts"].append(cash)
    inner[2]["parsed"]["info"]["destination"] = cash
    inner[4]["accounts"].extend([pool, target, hop])
    inner[5]["parsed"]["info"]["destination"] = hop
    inner[5]["parsed"]["info"]["tokenAmount"]["amount"] = str(564_469 - 383*parts)
    inner[6]["parsed"]["info"].update(authority=pool, source=target)
    for i in range(parts):
        extra = account(82+i, HOP, _b58(bytes([200+i])*32), 0, 383)
        inner[4]["accounts"].append(extra)
        inner.insert(7, dict(transfer(VIA, extra, HOP, 383, WALLET), stackHeight=3))
    return tx


def _check(result):
    assert result["paid"] is result["currency"] is None and "swap_amounts" not in result
    assert result["quantity"] == "4"
    payment = result["route_payment"]
    assert payment["residual_legs"] == [dict(input_amount="5.777097", via_mint=HOP,
        via_received="0.5723", via_spent="0.564469", via_retained="0.007831", quantity="1.555021")]
    assert payment["matched_legs"] == [dict(paid="4.203", quantity="2.444979")]
    assert payment["unassigned_route_outflow"] == "0.019903"
    assert payment["wallet_amount"] == "10.075001" and payment["route_amount"] == "10"
    assert payment["other_outflow"] == "0.075001"


@pytest.mark.parametrize("prior", [0, 151_789])
@pytest.mark.parametrize("parts", [0, 1, 3])
def test_retained_inventory_never_allocated_even_with_multiple_debits(prior, parts):
    _check(_replay(_retained(prior, parts)))


@pytest.mark.parametrize("fault", [
    "same_vault", "pool_delta", "missing_outflow", "output_authority", "wrong_pool",
    "second_input", "account_not_in_call", "ambiguous_cpi", "prior_inventory", "wrong_wallet",
])
def test_no_unproven_residual_leg(fault):
    tx = _retained()
    meta = tx["meta"]
    inner = meta["innerInstructions"][0]["instructions"]
    if fault == "same_vault":
        tx = split_route()
    elif fault == "pool_delta":
        meta["postTokenBalances"][-1]["uiTokenAmount"]["amount"] = "384"
    elif fault == "missing_outflow":
        del inner[7]
    elif fault == "output_authority":
        inner[6]["parsed"]["info"]["authority"] = POOL
    elif fault == "wrong_pool":
        for side in ("pre", "post"):
            meta[side+"TokenBalances"][-2]["owner"] = POOL
    elif fault == "second_input":
        inner[2]["parsed"]["info"]["tokenAmount"]["amount"] = "5777096"
        inner.insert(3, dict(transfer(CASH, inner[2]["parsed"]["info"]["destination"],
                                      USDC, 1, WALLET), stackHeight=3))
    elif fault == "account_not_in_call":
        inner[4]["accounts"].remove(inner[7]["parsed"]["info"]["destination"])
    elif fault == "ambiguous_cpi":
        inner[7]["stackHeight"] = 4
    elif fault == "prior_inventory":
        inner[7]["parsed"]["info"]["tokenAmount"]["amount"] = "9383"
    elif fault == "wrong_wallet":
        inner[5]["parsed"]["info"]["source"] = CASH
    result = _replay(tx)
    if result:
        assert result["paid"] is None and "residual_legs" not in result.get("route_payment", {})


def test_retained_receipt_replayed_in_verified_pending_and_details_has_no_quote(tmp_path):
    tx = _retained(parts=2)
    event = classify(SIGNATURE, tx, WALLET)
    db, cfg, archive = tmp_path/"ledger.sqlite", tmp_path/"category.json", tmp_path/"raw"
    archive.mkdir()
    ledger = Ledger(db)
    f = archive/(SIGNATURE+".json.gz")
    f.write_bytes(gzip.compress(json.dumps(tx).encode()))
    assert ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], str(f))

    class Prices:
        def cached_observations(self, keys):
            pytest.fail(f"No target payment for {keys}")

    for status in ("pending", "verified"):
        records = [dict(chain="solana", mint=MINT, name="Synthetic", source="fixture",
                        status="VERIFIED_MEME", observed_at=tx["blockTime"])] if status == "verified" else []
        cfg.write_text(json.dumps(dict(version=1, records=records)))
        for timeline in (True, False):
            row, = read_buys(db, cfg, scope=status, days="all", as_of=tx["blockTime"]+2,
                             archive_root=archive, usd_source=Prices(), timeline=timeline,
                             mint=MINT if timeline else None)["rows"]
            _check(row)
            assert row["spent_usd"] is row["entry_price_usd"] is None
            assert not row.get("estimated_spent_usd") and not row.get("estimated_entry_price_usd")
    assert all(ledger.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0
               for t in ("trades", "signals", "outbox"))
    ledger.db.close()
