"""D08. Replay synthetic V1 originals against an isolated ledger, without dispatch."""
import gzip
import json

import pytest

from mission_agent.hashing import digest
from mission_agent.signals.policy import POLICY_SHA256, USDC
from mission_agent.signals.reconciliation import ReconciliationError, reconcile_snapshot
from scripts.audit_frank_scanner_snapshot import main
from test_frank_rebuild_buys import AS_OF, config
from test_frank_scanner_reconciliation import (
    ACCUM, OTHER, WALLET, checksum, db, emit, inputs, insert, positive, reference, run, signature, tx,
)


def buy(tmp_path, db, index, episode, *, payment="12500000000"):
    sig, slot, at = signature(str(index + 2)), 101 + index, 100 + 100 * index

    def balance(i, mint, amount):
        return dict(accountIndex=i, mint=mint, owner=WALLET,
                    uiTokenAmount=dict(amount=str(amount), decimals=6))

    def move(source, destination, amount):
        return dict(program="spl-token", parsed=dict(type="transfer",
                    info=dict(source=source, destination=destination, amount=amount)))

    keys = [dict(pubkey=k, signer=k == WALLET) for k in (WALLET, "token", "cash", "pool")]
    message = dict(accountKeys=keys, instructions=[dict(programId="JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4")])
    moves = [move("cash", "pool", payment), move("pool", "token", "100000000")]
    meta = dict(err=None, innerInstructions=[dict(index=0, instructions=moves)],
                preTokenBalances=[balance(1, OTHER, index * 100000000), balance(2, USDC, payment)],
                postTokenBalances=[balance(1, OTHER, (index + 1) * 100000000), balance(2, USDC, 0)])
    raw = dict(slot=slot, blockTime=at, transaction=dict(signatures=[sig], message=message), meta=meta)
    (tmp_path / (sig + ".json.gz")).write_bytes(gzip.compress(json.dumps(raw).encode()))
    event = dict(signature=sig, slot=slot, block_time=at, raw_sha256=digest(raw), classification="ACTIVE_TRADE",
                 expectation_sha256="f"*64, expected_signals=[positive(episode=episode)] if index else [])
    insert(db, event, classification="ACTIVE_TRADE")
    db.execute("UPDATE signatures SET raw_hash=?, block_time=? WHERE signature=?", (digest(raw), at, sig))
    return event


def replay(tmp_path, db, *, paid="25000", latest="12500", receipt_hash=None, payment="12500000000"):
    # The ledger fixture states its own claims. Only the two gzipped originals feed the replay.
    policy = "FRANK_LOCAL_SIGNAL_V1"
    episode = digest(dict(policy=policy, person="frank", mint=OTHER, first_buy=signature("2")))
    first = buy(tmp_path, db, 0, episode)
    second = buy(tmp_path, db, 1, episode, payment=payment)
    manifest = reference(first, second, policy_sha256=POLICY_SHA256, signal_replay="ARCHIVED_V1_SINGLE_TARGET_USDC")
    db.execute("UPDATE v1_meta SET value=? WHERE key='policy_hash'", (POLICY_SHA256,))
    identity = dict(policy_id=policy, policy_hash=POLICY_SHA256, person_id="frank", mint=OTHER,
                    episode_id=episode, signal_type=ACCUM, stage="PRECONFIRM")
    sid = digest(identity)
    position = dict(episode_id=episode, buy_count=2, sell_count=0, gross_quote_spent={USDC: paid},
                    current_token_quantity="200", gross_token_bought="200000000", gross_token_sold="0",
                    current_token_position="200000000", first_buy_at=100, last_buy_at=200)
    body = dict(identity, signal_id=sid, triggering_signature=signature("3"), latest_trade_signature=signature("3"),
                latest_buy_signature=signature("3"), triggered_at=200, first_trigger_at=200, delivery_mode="LIVE",
                quote_asset=USDC, latest_buy="100", latest_quote_amount=latest, position=position)
    db.execute("INSERT INTO signals VALUES(?,?,?,?,?,?,?,?,?)",
               (sid, "frank", OTHER, episode, ACCUM, "PRECONFIRM", "200", digest(body), json.dumps(body)))
    receipt = dict(signal_id=sid, status="COMMAND_ACCEPTED", content_hash=receipt_hash or digest(body))
    db.execute("INSERT INTO outbox(signal_id,channel,status,attempts,receipt) VALUES(?, 'local','COMMAND_ACCEPTED',1,?)",
               (sid, json.dumps(receipt)))
    cfg = tmp_path / "qualifications.json"
    config(cfg)
    return reconcile_snapshot(*inputs(tmp_path, db, manifest), scanner_source_id="primary_scanner",
                              buy_qualifications=(cfg, checksum(cfg), AS_OF), buy_archive_root=tmp_path.resolve())


def test_replay_matches_amounts_and_command_but_does_not_claim_receipt_by_user(tmp_path, db):
    result = replay(tmp_path, db)
    evidence = result["signal_evidence"]
    assert evidence["status"] == "MATCHED_WITHIN_SUPPLIED_WINDOW"
    assert evidence["counts"] == dict(negative_signatures=1, positive_signatures=1, signals=1,
                                      amounts_matched=1, local_commands=1)
    assert result["rows"][1]["channels"][0]["dispatch"] == "COMMAND_ACCEPTED"
    assert evidence["recipient_delivery"] == result["recipient_delivery"] == "NOT_VERIFIED"


@pytest.mark.parametrize("changes, issue", [
    ({"paid": "999999999.99"}, "SIGNAL_FACT_MISMATCH"),
    ({"latest": "12500.000001"}, "SIGNAL_FACT_MISMATCH"),
    ({"latest": None}, "SIGNAL_FACT_MISMATCH"),
    ({"receipt_hash": "0"*64}, "LOCAL_RECEIPT_MISMATCH"),
    ({"payment": "12499999999"}, "REPLAY_TRIGGER_MISMATCH"),
])
def test_chain_of_evidence_survives_recomputed_body_and_receipt_hashes(tmp_path, db, changes, issue):
    result = replay(tmp_path, db, **changes)
    assert result["stages"]["signal"]["MATCH"] == result["stages"]["outbox"]["MATCH"] == 1
    assert result["status"] == result["signal_evidence"]["status"] == "GAPS"
    assert result["signal_evidence"]["issues"] == {issue: 1}
    assert result["recipient_delivery"] == "NOT_VERIFIED"


def test_replay_requires_original_payment_proof(tmp_path, db):
    with pytest.raises(ReconciliationError, match="SIGNAL_REPLAY_ORIGINALS_REQUIRED"):
        replay(tmp_path, db, payment="0")


def test_dry_run_cannot_substitute_for_a_live_command(tmp_path, db):
    event = tx(classification="ACTIVE_TRADE", expectation_sha256="f"*64, expected_signals=[positive()])
    insert(db, event, classification="ACTIVE_TRADE")
    emit(db, event)
    db.execute("UPDATE outbox SET status='DRY_RUN_AUDIT'")
    result = run(tmp_path, db, reference(event))
    assert result["status"] == "GAPS"
    assert result["signal_evidence"]["issues"] == {"DRY_RUN_IS_NOT_LIVE": 1}
    assert result["rows"][0]["channels"][0]["dispatch"] == "DRY_RUN_AUDIT"


def test_identity_only_reference_cannot_certify_amounts_or_command(tmp_path, db, capsys):
    event = tx(classification="ACTIVE_TRADE", expectation_sha256="f"*64, expected_signals=[positive()])
    insert(db, event, classification="ACTIVE_TRADE")
    emit(db, event)
    snapshot, pin, ref, ref_pin = inputs(tmp_path, db, reference(event))
    assert main(["--snapshot", str(snapshot), "--snapshot-sha256", pin, "--reference", str(ref),
                 "--reference-sha256", ref_pin, "--scanner-source-id", "primary_scanner"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == report["signal_evidence"]["status"] == "PARTIAL"
    assert report["signal_evidence"]["rule_replay"] == report["recipient_delivery"] == "NOT_VERIFIED"


def test_resealed_incomplete_position_is_a_conflict_even_without_replay(tmp_path, db):
    event = tx(classification="ACTIVE_TRADE", expectation_sha256="f"*64, expected_signals=[positive()])
    insert(db, event, classification="ACTIVE_TRADE")
    emit(db, event)
    body = json.loads(db.execute("SELECT body FROM signals").fetchone()[0])
    body["position"] = dict(gross_quote_spent={"USDC": "999999999.99"}, observed_current_raw="123456789")
    db.execute("UPDATE signals SET body=?, content_hash=?", (json.dumps(body), digest(body)))
    result = run(tmp_path, db, reference(event))
    assert result["stages"]["signal"]["MATCH"] == 1
    assert result["status"] == "GAPS"
    assert result["signal_evidence"]["issues"] == {"INCOMPLETE_SIGNAL_POSITION": 1}
