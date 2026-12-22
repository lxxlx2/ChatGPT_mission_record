"""Synthetic signed router receipts, independent of the model and delivery ledger."""
import gzip
import json

import pytest

from mission_agent.frank.parser import WSOL
from mission_agent.meme.fomo_crosschain import SOL_ROUTERS
from mission_agent.meme.holder_ranks import LEGACY_TOKEN_PROGRAM, _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.buy_admission import prove_buy
from mission_agent.signals.classifier import classify
from mission_agent.signals.route_buy import route_buy
from mission_agent.signals.store import Ledger
from test_frank_swap_amounts import (
    CASH, DEX, HOP, INTERMEDIATE, MINT, OUTPUT, POOL, POOL_CASH,
    SIGNATURE, VAULT, VIA, WALLET, original,
)


JUPITER = next(key for key in SOL_ROUTERS if key.startswith("JUP6"))


def _route(change=0, prior=0):
    raw = original()
    msg, meta = raw["transaction"]["message"], raw["meta"]
    msg["accountKeys"].append({"pubkey": JUPITER, "signer": False})
    meta["preBalances"].append(0)
    meta["postBalances"].append(0)
    router = msg["instructions"][0]
    router.update(programId=JUPITER, stackHeight=1)
    msg["accountKeys"].append({"pubkey": POOL, "signer": False})
    meta["preBalances"].append(0)
    meta["postBalances"].append(0)
    router["accounts"].extend([DEX, POOL, LEGACY_TOKEN_PROGRAM])
    pay, hop_in, hop_out, receipt = meta["innerInstructions"][0]["instructions"]
    for ix in (pay, hop_in, hop_out, receipt):
        ix["stackHeight"] = 3
    hop_out["parsed"]["info"]["tokenAmount"]["amount"] = str(572_300 - change)
    meta["preTokenBalances"][2]["uiTokenAmount"]["amount"] = str(prior)
    meta["postTokenBalances"][2]["uiTokenAmount"]["amount"] = str(prior + change)
    meta["postTokenBalances"][5]["uiTokenAmount"]["amount"] = str(1_000_000 - change)
    first = {"programId": DEX, "stackHeight": 2, "accounts": [WALLET, CASH, POOL_CASH, VIA, INTERMEDIATE, POOL, LEGACY_TOKEN_PROGRAM]}
    last = {"programId": DEX, "stackHeight": 2, "accounts": [WALLET, VIA, INTERMEDIATE, VAULT, OUTPUT, POOL, LEGACY_TOKEN_PROGRAM]}
    meta["innerInstructions"][0]["instructions"] = [first, pay, hop_in, last, hop_out, receipt]
    return raw


def _replay(raw):
    return route_buy(raw, classify(SIGNATURE, raw, WALLET))


def test_router_separates_payment_from_other_debit():
    fact = _replay(_route())
    assert (fact["mint"], fact["quantity"], fact["paid"], fact["currency"]) == (MINT, "4", "10", "USDC")
    assert fact["swap_amounts"] == {"currency": "USDC", "instruction_index": 0, "dex_amount": "10",
                                    "wallet_amount": "10.075001", "other_outflow": "0.075001"}


@pytest.mark.parametrize("prior", [0, 200_001])
def test_router_residual_proves_only_one_acquired_asset(prior):
    raw = _route(change=123, prior=prior)
    event = classify(SIGNATURE, raw, WALLET)
    assert event["classification"] == "UNKNOWN_NEEDS_REVIEW"
    fact = route_buy(raw, event)
    assert fact["mint"] == MINT and fact["quantity"] == "4"
    assert fact["currency"] is fact["paid"] is None and "swap_amounts" not in fact


@pytest.mark.parametrize("fault", [
    "failed", "wrong_signature", "not_signer", "wrong_authority", "split_payment",
    "wrong_payment", "unfunded_hop", "missing_hop", "second_target", "unknown_router",
    "unbound_account", "missing_height", "duplicate_group", "unbacked_output", "unbound_child",
    "wrong_decimals", "wrong_asset", "unknown_source",
])
def test_router_incomplete_or_ambiguous_exchange(fault):
    raw = _route(change=-1 if fault == "unfunded_hop" else 0, prior=20)
    meta, msg = raw["meta"], raw["transaction"]["message"]
    inner = meta["innerInstructions"][0]["instructions"]
    if fault == "failed":
        meta["err"] = {"InstructionError": [0, {"Custom": 1}]}
    elif fault == "wrong_signature":
        raw["transaction"]["signatures"] = [SIGNATURE[::-1]]
    elif fault == "not_signer":
        msg["accountKeys"][0]["signer"] = False
    elif fault == "wrong_authority":
        inner[1]["parsed"]["info"]["authority"] = POOL
    elif fault == "split_payment":
        inner.insert(-1, dict(inner[3]))
    elif fault == "wrong_payment":
        inner[1]["parsed"]["info"]["tokenAmount"]["amount"] = "9999999"
    elif fault == "missing_hop":
        del inner[2]
    elif fault == "second_target":
        del inner[4]
        meta["postTokenBalances"][2]["uiTokenAmount"]["amount"] = "572320"
        meta["postTokenBalances"][5]["uiTokenAmount"]["amount"] = "427700"
    elif fault == "unknown_router":
        msg["instructions"][0]["programId"] = POOL
    elif fault == "unbound_account":
        msg["instructions"][0]["accounts"].remove(OUTPUT)
    elif fault == "unbound_child":
        inner[3]["accounts"].remove(OUTPUT)
    elif fault == "wrong_decimals":
        inner[1]["parsed"]["info"]["tokenAmount"]["decimals"] = 8
    elif fault == "wrong_asset":
        for side in ("preTokenBalances", "postTokenBalances"):
            meta[side][5]["mint"] = POOL
    elif fault == "unknown_source":
        foreign = _b58(bytes([61])*32)
        inner[5]["parsed"]["info"]["source"] = foreign
        inner[3]["accounts"].append(foreign)
        msg["instructions"][0]["accounts"].append(foreign)
    elif fault == "missing_height":
        del inner[4]["stackHeight"]
    elif fault == "duplicate_group":
        meta["innerInstructions"].append({"index": 0, "instructions": []})
    elif fault == "unbacked_output":
        meta["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "4000001"
    assert _replay(raw) is None


def test_residual_projection_tracks_category_without_backfill_or_side_effects(tmp_path):
    raw = _route(change=21, prior=200_001)
    event = classify(SIGNATURE, raw, WALLET)
    db, cfg, archive = tmp_path/"test.sqlite", tmp_path/"qualification.json", tmp_path/"raw"
    archive.mkdir()
    ledger = Ledger(db)
    sha = event["evidence"]["raw_transaction_sha256"]
    assert ledger.put("frank", event, sha, "not-an-archive-path")
    indexed = ledger.db.execute("SELECT body FROM signatures").fetchone()[0]
    original_file = archive/(SIGNATURE+".json.gz")
    original_file.write_bytes(gzip.compress(json.dumps(raw).encode()))

    def read(scope, **kwargs):
        return read_buys(db, cfg, scope=scope, days="all", as_of=raw["blockTime"]+1,
                         archive_root=archive, **kwargs)["rows"]

    cfg.write_text(json.dumps({"version": 1, "records": []}))
    assert read("verified") == []
    pending, = read("pending")
    assert pending["mint"] == MINT and pending["signature"] == SIGNATURE and pending["pending_reason"]
    assert pending["paid"] is pending["spent_usd"] is pending["entry_price_usd"] is None
    assert read("pending", mint=HOP) == []
    cfg.write_text(json.dumps({"version": 1, "records": [
        {"chain": "solana", "mint": MINT, "name": "Synthetic", "source": "offline test",
         "status": "VERIFIED_MEME", "observed_at": raw["blockTime"]},
    ]}))
    assert read("pending") == []
    verified, = read("verified")
    assert verified["mint"] == MINT and verified["paid"] is verified["currency"] is None
    assert verified["list_row_key"] == pending["list_row_key"]
    assert read("verified", mint=MINT, timeline=True) == [dict({k:v for k,v in verified.items() if k!="list_row_key"}, direction="BUY")]
    raw["meta"]["fee"] += 1
    original_file.write_bytes(gzip.compress(json.dumps(raw).encode()))
    assert read("verified") == []
    assert ledger.db.execute("SELECT body FROM signatures").fetchone()[0] == indexed
    for table in ("positions", "trades", "signals", "outbox"):
        assert ledger.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_inconsistent_hop_cannot_prove_payment():
    raw = _route()
    inner = raw["meta"]["innerInstructions"][0]["instructions"]
    inner[4]["parsed"]["info"]["tokenAmount"]["amount"] = "500000"
    # The legacy SPL hop has no fee and reports unchanged balances.
    fact = _replay(raw)
    assert fact is None or (fact["paid"] is fact["currency"] is None and "swap_amounts" not in fact)


def _wsol(*, existing=0):
    raw = _route(prior=existing)
    meta, msg = raw["meta"], raw["transaction"]["message"]
    inner = meta["innerInstructions"][0]["instructions"]
    outer = msg["instructions"]
    for side in ("preTokenBalances", "postTokenBalances"):
        for b in meta[side]:
            if b["mint"] == HOP:
                b["mint"] = WSOL
                b["uiTokenAmount"]["decimals"] = 9
    for ix in (inner[2], inner[4]):
        info = ix["parsed"]["info"]
        info["mint"] = WSOL
        info["tokenAmount"]["decimals"] = 9
    meta["postTokenBalances"].pop(2)  # closed WSOL account
    outer.append({"programId": LEGACY_TOKEN_PROGRAM, "stackHeight": 1, "parsed": {
        "type": "closeAccount", "info": {"account": VIA, "owner": WALLET, "destination": WALLET}}})
    if existing:
        # The account's prior balance is returned to the signing wallet.
        meta["fee"] = 0
        meta["preBalances"][3] = existing
        meta["postBalances"][3] = 0
        meta["postBalances"][0] = meta["preBalances"][0]+existing
    else:
        meta["preTokenBalances"].pop(2)
        meta["postTokenBalances"][4]["uiTokenAmount"]["amount"] = "427700"
        meta["preBalances"][3] = meta["postBalances"][3] = 0
        initialize = {"programId": LEGACY_TOKEN_PROGRAM, "stackHeight": 1, "parsed": {
            "type": "initializeAccount3", "info": {"account": VIA, "owner": WALLET, "mint": WSOL}}}
        unwrap = {"programId": LEGACY_TOKEN_PROGRAM, "stackHeight": 2, "parsed": {
            "type": "unwrapLamports", "info": {"source": VIA, "destination": WALLET,
                                              "authority": WALLET, "amount": "572300"}}}
        system = "11111111111111111111111111111111"
        payment = {"programId": system, "stackHeight": 3, "parsed": {
            "type": "transfer", "info": {"source": WALLET, "destination": POOL, "lamports": 572300}}}
        msg["accountKeys"].append({"pubkey": system, "signer": False})
        meta["preBalances"].append(0)
        meta["postBalances"].append(0)
        outer[0]["accounts"].append(system)
        inner[3]["accounts"].append(system)
        inner[3:] = [unwrap, inner[3], inner[5], payment]
        outer.insert(0, initialize)
        meta["innerInstructions"][0]["index"] = 1
    return raw


@pytest.mark.parametrize("fault", [None, "wrong_owner", "missing_refund", "missing_close"])
def test_only_match_existing_wsol_to_actual_close_refund(fault):
    raw = _wsol(existing=488_820)
    outer = raw["transaction"]["message"]["instructions"]
    if fault == "wrong_owner":
        outer[-1]["parsed"]["info"]["owner"] = POOL
    elif fault == "missing_refund":
        raw["meta"]["postBalances"][0] -= 1
    elif fault == "missing_close":
        outer.pop()
    fact = _replay(raw)
    if fault:
        assert fact is None or fact["paid"] is fact["currency"] is None
    else:
        assert fact["paid"] == "10" and fact["quantity"] == "4"


@pytest.mark.parametrize("fault", [None, "different_recipient", "wrong_unwrap", "wrong_amount", "missing_payment"])
def test_only_match_unwrapped_native_payment_to_same_pool(fault):
    raw = _wsol()
    inner = raw["meta"]["innerInstructions"][0]["instructions"]
    if fault == "different_recipient":
        inner[-1]["parsed"]["info"]["destination"] = OUTPUT
    elif fault == "wrong_unwrap":
        inner[3]["parsed"]["info"]["destination"] = POOL
    elif fault == "wrong_amount":
        inner[-1]["parsed"]["info"]["lamports"] -= 1
    elif fault == "missing_payment":
        inner.pop()
    event = classify(SIGNATURE, raw, WALLET)
    fact = route_buy(raw, event)
    if fault:
        assert fact is None
    else:
        assert fact["mint"] == MINT and fact["quantity"] == "4" and fact["paid"] == "10"
        assert fact["swap_amounts"]["wallet_amount"] == "10.075001"
        identity = dict(wallet=WALLET, signature=SIGNATURE, mint=MINT, slot=raw["slot"],
                        block_time=raw["blockTime"], raw_hash=event["evidence"]["raw_transaction_sha256"])
        assert prove_buy(event, **identity) is None
        assert prove_buy(event, **identity, allow_unpriced=True)["paid"] is None


def test_pending_pages_share_timestamp_but_keep_separate_ledger_fences(tmp_path):
    db, cfg, archive = tmp_path/"ledger.sqlite", tmp_path/"local.json", tmp_path/"raw"
    cfg.write_text(json.dumps({"version": 1, "records": []}))
    archive.mkdir()
    ledger = Ledger(db)

    def add(index, residual):
        raw = _route(change=residual)
        signature = _b58(bytes([index])*64)
        raw["transaction"]["signatures"] = [signature]
        event = classify(signature, raw, WALLET)
        assert ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], "fixture")
        (archive/(signature+".json.gz")).write_bytes(gzip.compress(json.dumps(raw).encode()))
        return signature

    indexed = add(1, 0)
    recovered = [add(i, i) for i in range(2, 33)]
    params = dict(as_of=_route()["blockTime"]+1, archive_root=archive, days="all")
    first = read_buys(db, cfg, scope="pending", **params)
    assert [r["signature"] for r in first["rows"]] == [indexed] + recovered[:29]
    add(33, 33)
    add(34, 0)
    page = first["next_cursor"]
    with pytest.raises(ValueError, match="INVALID_OR_STALE_CURSOR"):
        read_buys(db, cfg, cursor=page, **params)
    second = read_buys(db, cfg, scope="pending", cursor=page, **params)
    assert [r["signature"] for r in second["rows"]] == recovered[29:]
    assert second["next_cursor"] is None
