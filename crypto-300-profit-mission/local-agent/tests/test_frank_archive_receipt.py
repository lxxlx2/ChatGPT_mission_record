"""A historic pending label is not an active purchase, nor proof of exclusion."""
from contextlib import closing
import gzip
import hashlib
import json
import sqlite3

import pytest

from mission_agent.meme.holder_ranks import LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM, _b58
from mission_agent.mission_control.archived_wallet_facts import read_archived_classification
from mission_agent.mission_control.ata_backfill import ASSOCIATED
from mission_agent.signals.buy_reconciliation import audit_buys
from mission_agent.signals.classifier import classify
from test_frank_rebuild_buys import AS_OF, config


ISSUER, DEST, WALLET, MINT = [_b58(bytes([i]) * 32) for i in range(11, 15)]
SIG = _b58(b'x' * 64)
AT = AS_OF - 10


def original(program=TOKEN_2022_PROGRAM):
    keys = [{"pubkey": k, "signer": k == ISSUER, "writable": k not in (WALLET, program)}
            for k in (ISSUER, DEST, WALLET, MINT, program)]
    transfer = {"programId": program, "parsed": {"type": "mintToChecked", "info": {
        "mint": MINT, "mintAuthority": ISSUER, "account": DEST,
        "tokenAmount": {"decimals": 6, "amount": "2000000"}}}}

    def tokens(value):
        return [{"owner": WALLET, "mint": MINT, "programId": program, "accountIndex": 1,
                 "uiTokenAmount": {"amount": str(value), "decimals": 6}}]

    return {"slot": 18, "blockTime": AT, "transaction": {"signatures": [SIG],
            "message": {"accountKeys": keys, "instructions": [transfer]}},
            "meta": {"err": None, "fee": 5000, "innerInstructions": [], "logMessages": [],
                     "preBalances": [10000]*5, "postBalances": [5000]+[10000]*4,
                     "preTokenBalances": tokens(1), "postTokenBalances": tokens(2000001)}}


def save(folder, tx):
    raw = json.dumps(tx, sort_keys=True, separators=(",", ":")).encode()
    (folder / (SIG + ".json.gz")).write_bytes(gzip.compress(raw))
    return {"sig": SIG, "wallet": WALLET, "slot": 18, "at": AT, "raw_sha256": hashlib.sha256(raw).hexdigest()}


@pytest.mark.parametrize("program", [LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM])
def test_exact_mint_credit_is_passive_in_archive_only(tmp_path, program):
    tx = original(program)
    assert classify(SIG, tx, WALLET)["classification"] == "UNKNOWN_NEEDS_REVIEW"
    event = read_archived_classification(tmp_path, save(tmp_path, tx))
    assert event["classification"] == "PASSIVE_TRANSFER" and event["trade"] is None
    assert event["classification_reason"] == "THIRD_PARTY_MINT_CREDIT"


@pytest.mark.parametrize("matching_owner", [True, False])
def test_ata_creation_with_mint_credit_is_not_an_empty_ata(tmp_path, matching_owner):
    tx = original()
    tx["meta"]["preTokenBalances"] = []
    tx["meta"]["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "2000000"
    token = TOKEN_2022_PROGRAM
    msg = tx["transaction"]["message"]
    msg["instructions"].insert(0, {"programId": ASSOCIATED, "parsed": {"type": "createIdempotent", "info": {
        "account": DEST, "wallet": WALLET, "mint": MINT, "tokenProgram": token, "source": ISSUER}}})
    init = {"programId": token, "parsed": {"type": "initializeAccount3", "info": {
        "account": DEST, "owner": WALLET if matching_owner else ISSUER, "mint": MINT}}}
    tx["meta"]["innerInstructions"] = [{"index": 0, "instructions": [init]}]
    event = read_archived_classification(tmp_path, save(tmp_path, tx))
    assert event["classification"] == ("PASSIVE_TRANSFER" if matching_owner else "UNKNOWN_NEEDS_REVIEW")
    assert not event["trade"]


@pytest.mark.parametrize("fault", ["amount", "decimals", "destination", "authority", "debit", "wrong_pid",
                                   "signed", "duplicate", "stale", "slot", "mint", "no_pre", "tx_error"])
def test_partial_or_conflicting_mint_credit_is_not_verified(tmp_path, fault):
    tx = original()
    msg = tx["transaction"]["message"]
    ix = msg["instructions"][0]
    info = ix["parsed"]["info"]
    if fault == "amount":
        info["tokenAmount"]["amount"] = "1"
    elif fault == "decimals":
        info["tokenAmount"]["decimals"] = 5
    elif fault == "destination":
        info["account"] = WALLET
    elif fault == "authority":
        info["mintAuthority"] = WALLET
    elif fault == "debit":
        tx["meta"]["postBalances"][2] -= 1
    elif fault == "wrong_pid":
        ix["programId"] = ISSUER
    elif fault == "signed":
        msg["accountKeys"][2]["signer"] = True
    elif fault == "duplicate":
        msg["instructions"].append(ix)
    elif fault == "mint":
        info["mint"] = DEST
    elif fault == "no_pre":
        tx["meta"]["preTokenBalances"] = []
        info["tokenAmount"]["amount"] = "2000001"
    elif fault == "tx_error":
        tx["meta"]["err"] = {"InstructionError": [0, "Unknown"]}
    row = save(tmp_path, tx)
    if fault == "slot":
        row["slot"] += 1
    if fault == "stale":
        row["raw_sha256"] = "f"*64
    result = read_archived_classification(tmp_path, row)
    assert not result or result["classification_reason"] != "THIRD_PARTY_MINT_CREDIT"


@pytest.mark.parametrize("case", ["matched", "missing", "other_time", "no_expectation", "unexpected_trade",
                                  "positive_expectation"])
def test_unknown_is_resolved_only_with_bound_original_and_independent_exclusion(tmp_path, case):
    tx = original()
    row = save(tmp_path, tx)
    cfg = tmp_path / "cfg"
    config(cfg)
    reference = {"person_id": "frank", "wallet": WALLET, "transactions": [
        {"signature": SIG, "slot": 18, "block_time": AT, "expected_frank_buy": False,
         "expectation_sha256": "c"*64}]}
    target = reference["transactions"][0]
    if case == "other_time":
        target["block_time"] += 1
    if case == "no_expectation":
        del target["expected_frank_buy"]
    if case == "positive_expectation":
        target["expected_frank_buy"] = MINT
    if case == "missing":
        (tmp_path / (SIG+".json.gz")).unlink()
    result = {"unexpected_indexed_signatures": [], "rows": [
        {"signature": SIG, "stages": {"indexed": {"status": "MATCH"}}}]}
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.executescript("CREATE TABLE signatures(wallet,signature,body,raw_hash,block_time);"
                         "CREATE TABLE trades(wallet,signature,side,mint,body);")
        original_label = json.dumps(classify(SIG, tx, WALLET))
        db.execute("INSERT INTO signatures VALUES(?,?,?,?,?)",(WALLET,SIG,original_label,row["raw_sha256"],AT))
        if case == "unexpected_trade":
            db.execute("INSERT INTO trades VALUES(?,?,?,?,?)",(WALLET,SIG,"BUY",MINT,"{}"))
        audit_buys(db, reference, result, cfg, hashlib.sha256(cfg.read_bytes()).hexdigest(), AS_OF,
                   archive_root=tmp_path)
        assert db.execute("SELECT body FROM signatures").fetchone()[0] == original_label
    decision = result["rows"][0]["buy_admission"]
    assert decision["status"] == {"matched":"MATCHED_OUT", "positive_expectation":"MISSED"}.get(case, "UNRESOLVED")
    assert ("archive_exclusion" in decision) == (case == "matched")
