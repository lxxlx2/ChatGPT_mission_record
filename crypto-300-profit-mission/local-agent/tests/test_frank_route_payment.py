"""Whole-route debits with an independently retained intermediate token."""
import gzip
import json

import pytest

from mission_agent.meme.holder_ranks import LEGACY_TOKEN_PROGRAM, _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.classifier import classify
from mission_agent.signals.policy import USDC
from mission_agent.signals.store import Ledger
from test_frank_route_receipt import _route, _replay
from test_frank_swap_amounts import (
    CASH, HOP, MINT, OTHER, OUTPUT, POOL, POOL_CASH, SIGNATURE, VAULT, WALLET, transfer,
)


def split_route(*, change=7_831, prior=200_053):
    """USDC -> hop -> target, USDC -> target, router transfer and two separate debits."""
    tx = _route(change=change, prior=prior)
    outer = tx["transaction"]["message"]["instructions"]
    inner = tx["meta"]["innerInstructions"][0]["instructions"]
    # Retain total USDC debit and total target received, split across two fills.
    inner[1]["parsed"]["info"]["tokenAmount"]["amount"] = "5777097"
    inner[5]["parsed"]["info"]["tokenAmount"]["amount"] = "1555021"
    inner += [dict(inner[0], accounts=[WALLET, CASH, POOL_CASH, VAULT, OUTPUT, POOL]),
              dict(transfer(CASH, POOL_CASH, USDC, 4_203_000, WALLET), stackHeight=3),
              dict(transfer(VAULT, OUTPUT, MINT, 2_444_979, POOL), stackHeight=3)]
    inner.insert(0, dict(transfer(CASH, POOL_CASH, USDC, 19_903, WALLET), stackHeight=2))
    outer[1:] = [transfer(CASH, OTHER, USDC, 19_008, WALLET),
                 transfer(CASH, OTHER, USDC, 55_993, WALLET)]
    return tx


def expected():
    return {"currency": "USDC", "instruction_index": 0, "route_amount": "10",
            "other_outflow": "0.075001", "wallet_amount": "10.075001",
            "residuals": [{"mint": HOP, "quantity": "0.007831"}],
            "matched_legs": [{"paid": "4.203", "quantity": "2.444979"}]}


@pytest.mark.parametrize("prior", [0, 200_053])
def test_split_route_proves_whole_payment_and_retained_change_only(prior):
    fact = _replay(split_route(prior=prior))
    assert fact["quantity"] == "4" and fact["mint"] == MINT
    assert fact["paid"] is fact["currency"] is None and "swap_amounts" not in fact
    assert fact["route_payment"] == expected()


def test_split_route_without_change_is_still_individually_priced():
    result = _replay(split_route(change=0))
    assert result["paid"] == "10" and "route_payment" not in result


@pytest.mark.parametrize("fault", [
    "residual_delta", "spend_prior", "usdc_delta", "unrelated_credit",
    "other_payment", "wrong_output_authority", "extra_sol", "second_receipt",
])
def test_no_extra_payment_proof_for_unreconciled_route(fault):
    tx = split_route(change=-5 if fault == "spend_prior" else 7_831)
    meta = tx["meta"]
    inner = meta["innerInstructions"][0]["instructions"]
    if fault == "residual_delta":
        meta["postTokenBalances"][2]["uiTokenAmount"]["amount"] = "207885"
    elif fault == "usdc_delta":
        meta["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "4924998"
    elif fault == "unrelated_credit":
        del inner[8]
    elif fault == "other_payment":
        tx["transaction"]["message"]["instructions"][-1]["parsed"]["info"]["tokenAmount"]["amount"] = "1"
    elif fault == "wrong_output_authority":
        inner[5]["parsed"]["info"]["authority"] = POOL
    elif fault == "extra_sol":
        inner.append({"stackHeight": 2, "programId": "11111111111111111111111111111111",
                      "parsed": {"type": "transfer", "info": {"source": WALLET,
                                 "destination": OTHER, "lamports": 83000}}})
    elif fault == "second_receipt":
        del inner[5]
    result = _replay(tx)
    assert not result or (result["paid"] is None and "route_payment" not in result)


def test_split_route_archive_replay_preserves_pending_and_verified_without_usd_or_delivery(tmp_path):
    tx = split_route()
    event = classify(SIGNATURE, tx, WALLET)
    db, cfg, archive = tmp_path/"ledger.sqlite", tmp_path/"category.json", tmp_path/"raw"
    archive.mkdir()
    ledger = Ledger(db)
    archive_file = archive/(SIGNATURE + ".json.gz")
    archive_file.write_bytes(gzip.compress(json.dumps(tx).encode()))
    assert ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], str(archive_file))

    class NoQuotes:
        def cached_observations(self, keys):
            pytest.fail(f"Single-token cost unknown, unexpected market lookup for {keys!r}")

    def rows(scope, **kwargs):
        return read_buys(db, cfg, scope=scope, days="all", as_of=tx["blockTime"]+2,
                         archive_root=archive, usd_source=NoQuotes(), **kwargs)["rows"]

    cfg.write_text(json.dumps({"version": 1, "records": []}))
    pending, = rows("pending")
    assert pending["route_payment"] == expected() and pending["paid"] is None
    cfg.write_text(json.dumps({"version": 1, "records": [
        {"chain": "solana", "mint": MINT, "name": "Sample", "source": "local fixture",
         "status": "VERIFIED_MEME", "observed_at": tx["blockTime"]},
    ]}))
    row, = rows("verified")
    assert row["route_payment"] == expected() and row["paid"] is None
    assert row["spent_usd"] is row["entry_price_usd"] is None
    assert "estimated_spent_usd" not in row and "estimated_entry_price_usd" not in row
    stable_key=row.pop("list_row_key")
    assert len(stable_key)==64 and row.pop("usd_row_key")==stable_key
    assert pending["list_row_key"]==stable_key
    assert rows("verified")[0]["list_row_key"]==stable_key
    assert rows("verified", mint=MINT, timeline=True) == [dict(row, direction="BUY")]
    assert rows("verified", mint=HOP) == []
    tx["meta"]["fee"] += 1
    archive_file.write_bytes(gzip.compress(json.dumps(tx).encode()))
    assert rows("verified") == []
    for table in ("trades", "signals", "outbox"):
        assert ledger.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


@pytest.mark.parametrize("prior", [0, 200_053])
def test_two_routes_different_intermediates_only_zero_to_zero_leg_can_be_attributed(prior):
    tx = split_route()
    msg, meta = tx["transaction"]["message"], tx["meta"]
    second, via, pool = [_b58(bytes([i]) * 32) for i in (51, 52, 53)]
    inner = meta["innerInstructions"][0]["instructions"]
    # The second intermediate is fully spent from the receiving account.
    for address, owner, amount in ((via, WALLET, prior), (pool, POOL, 1_000_000)):
        index = len(msg["accountKeys"])
        msg["accountKeys"].append({"pubkey": address, "signer": False})
        msg["instructions"][0]["accounts"].append(address)
        for side in ("pre", "post"):
            meta[side+"Balances"].append(0)
            meta[side+"TokenBalances"].append({
                "accountIndex": index, "mint": second, "owner": owner, "programId": LEGACY_TOKEN_PROGRAM,
                "uiTokenAmount": {"decimals": 6, "amount": str(amount)}})
    inner[7]["accounts"].extend([via, pool])
    inner[-1:-1] = [
        dict(transfer(pool, via, second, 922_159, POOL), stackHeight=3),
        dict(inner[7]), dict(transfer(via, pool, second, 922_159, WALLET), stackHeight=3),
    ]
    row = _replay(tx)
    assert row["paid"] is None and row["quantity"] == "4"
    payment = row["route_payment"]
    if prior:
        assert not payment.get("matched_legs")
    else:
        assert payment["matched_legs"] == [{"paid": "4.203", "quantity": "2.444979",
                                            "via_mint": second, "via_quantity": "0.922159"}]


def test_unrelated_pool_accounts_do_not_prove_an_individual_leg():
    tx = split_route()
    for side in ("preTokenBalances", "postTokenBalances"):
        next(row for row in tx["meta"][side] if row["accountIndex"] == 4)["owner"] = _b58(b"r"*32)
    row = _replay(tx)
    assert row["paid"] is None
    assert not row["route_payment"].get("matched_legs")


def test_equal_and_opposite_residual_changes_must_reconcile_per_wallet_account():
    tx = split_route()
    msg, meta = tx["transaction"]["message"], tx["meta"]
    # Keep the aggregate retained amount unchanged but move some of it to
    # a different token account without any supporting transfer.
    msg["accountKeys"].append({"pubkey": _b58(b"q"*32), "signer": False})
    for side, amount in (("pre", 0), ("post", 1)):
        meta[side+"Balances"].append(0)
        rows = meta[side+"TokenBalances"]
        rows.append(dict(rows[2], accountIndex=len(msg["accountKeys"]) - 1,
                         uiTokenAmount={"decimals": 6, "amount": str(amount)}))
    meta["postTokenBalances"][2]["uiTokenAmount"]["amount"] = "207883"
    row = _replay(tx)
    assert not row or (row["paid"] is None and "route_payment" not in row)
