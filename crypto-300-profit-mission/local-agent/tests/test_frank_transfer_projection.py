"""Read-only wallet activity, indexed close roles and hash-bound original replay."""
import json
import sqlite3

import pytest

from mission_agent.frank.parser import normalize
from mission_agent.mission_control.archived_wallet_facts import read_archived_fact
from mission_agent.mission_control.wallet_activity_paging import activity_page
from mission_agent.mission_control.wallet_facts import build_fact
from mission_agent.signals.classifier import classify
from test_frank_activity_paging import NOW, make_db
from test_frank_archived_wallet_facts import MINT, OTHER, SIGNATURE, SYSTEM, TOKEN_2022, WALLET, ix, publish, sample
from test_frank_wallet_facts import activity_row, balance, seal_evidence


def _write(path, row, body):
    make_db(path, 0)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO signatures VALUES(?,?,?,?,?,?,?,?)",
                   (row["wallet"], row["sig"], "frank", row["slot"], row["at"], None,
                    row["raw_sha256"], json.dumps(body)))


@pytest.mark.parametrize("kind, expected", [
    ("PASSIVE_RECEIPT_LIKE", "IN"), ("TRANSFER_IN_LIKE", "IN"), ("TRANSFER_OUT_LIKE", "OUT"),
    ("UNKNOWN", None), ("FAILED", None),
])
def test_legacy_transfer_direction_uses_bound_evidence(tmp_path, kind, expected):
    row = dict(activity_row("PASSIVE_TRANSFER", "frank-v7"), at=NOW)
    data = seal_evidence(row, block_time=NOW, mechanical_classification=kind,
                         token_balance_deltas=[balance(MINT, 2, 8, 1 if expected == "OUT" else 9, 6)])
    path = tmp_path / "ledger"
    _write(path, row, {"classification": row["class"], "evidence": data})
    before = path.read_bytes()
    result = activity_page(path, NOW, kind="PASSIVE_TRANSFER")
    assert path.read_bytes() == before
    assert result["total_signatures"] == 1
    assert result["rows"][0]["transfer_direction"] == expected


@pytest.mark.parametrize("credits", [[], [8], [9]])
def test_legacy_out_label_cannot_turn_missing_or_self_or_incoming_balances_into_outflow(tmp_path, credits):
    row = dict(activity_row("PASSIVE_TRANSFER", "frank-v7"), at=NOW)
    changes = ([balance(MINT, 0, 8, 0, 6), balance(MINT, 1, 0, credits[0], 6)] if credits else [])
    data = seal_evidence(row, block_time=NOW, mechanical_classification="TRANSFER_OUT_LIKE",
                         token_balance_deltas=changes)
    path = tmp_path / "ledger"
    _write(path, row, {"classification": row["class"], "evidence": data})
    item, = activity_page(path, NOW, kind="PASSIVE_TRANSFER")["rows"]
    assert item["transfer_direction"] is None


@pytest.mark.parametrize("defect", ["no_proof", "invalid_hash", "other_wallet", "transaction_failed"])
def test_transfer_reason_alone_never_supplies_direction(tmp_path, defect):
    row = dict(activity_row("PASSIVE_TRANSFER"), at=NOW)
    data = seal_evidence(row, block_time=NOW, mechanical_classification="TRANSFER_OUT_LIKE",
                         tx_err="Failed" if defect == "transaction_failed" else None,
                         wallet=OTHER if defect == "other_wallet" else row["wallet"],
                         token_balance_deltas=[balance(MINT, 2, 8, 1, 6)])
    if defect == "invalid_hash":
        data["fee"] += 1
    path = tmp_path / "ledger"
    _write(path, row, {"classification": row["class"], "classification_reason": "VERIFIED_WALLET_OUTFLOW",
                       "evidence": {} if defect == "no_proof" else data})
    result = activity_page(path, NOW, kind="PASSIVE_TRANSFER")
    assert result["rows"][0]["transfer_direction"] is None


def test_new_sol_outflow_index_and_replay_keep_their_own_classification(sample, tmp_path):
    archive, row, tx = sample
    tx["transaction"]["message"]["instructions"] = [
        ix(SYSTEM, "transfer", source=WALLET, destination=OTHER, lamports=42)]
    tx["meta"].update(innerInstructions=[], postBalances=[2995042, 9958, 0])
    # The shared ATA fixture has two signer flags but only the fee payer's
    # signature, and omits the program account. It cannot prove a payment.
    assert classify(SIGNATURE, tx, WALLET)["classification"] == "UNKNOWN_NEEDS_REVIEW"
    tx["transaction"]["message"]["accountKeys"][2]["pubkey"] = SYSTEM
    assert classify(SIGNATURE, tx, WALLET)["classification"] == "UNKNOWN_NEEDS_REVIEW"
    tx["transaction"]["signatures"].append("2" * 88)
    publish(*sample)
    event = classify(SIGNATURE, tx, WALLET)
    assert event["classification_reason"] == "VERIFIED_WALLET_OUTFLOW"
    path = tmp_path / "ledger"
    _write(path, row, event)
    item, = activity_page(path, NOW, kind="PASSIVE_TRANSFER")["rows"]
    assert item["transfer_direction"] == "OUT" and item["trades"] == []
    replay = read_archived_fact(archive, {**row, "class": "UNKNOWN_NEEDS_REVIEW"})
    assert replay["indexed_class"] == "UNKNOWN_NEEDS_REVIEW"
    assert replay["replayed_class"] == "PASSIVE_TRANSFER"
    assert replay["replayed_reason"] == "VERIFIED_WALLET_OUTFLOW"
    assert replay["fact"]["native_transfers"][0]["direction"] == "OUT"
    assert replay["fact"]["economic_exchange"] is None


def _close(sample, holder, authority, destination):
    _, row, tx = sample
    message = tx["transaction"]["message"]
    account = message["accountKeys"][2]["pubkey"]
    close = ix(TOKEN_2022, "closeAccount", account=account, owner=authority, destination=destination)
    message["instructions"] = [close]
    pre = dict(accountIndex=2, mint=MINT, owner=holder, programId=TOKEN_2022,
               uiTokenAmount={"amount": "0", "decimals": 6})
    tx["meta"].update(preBalances=[90000, 15000, 2039280], innerInstructions=[],
                      postBalances=[85000, 2054280, 0] if destination == WALLET else [2124280, 15000, 0],
                      preTokenBalances=[pre] if holder else [])
    row["class"] = "UNKNOWN_NEEDS_REVIEW"
    publish(*sample)
    return close


@pytest.mark.parametrize("holder, authority, recipient, roles", [
    (WALLET, OTHER, OTHER, ("WALLET", "OTHER", "OTHER")),
    (OTHER, WALLET, OTHER, ("OTHER", "WALLET", "OTHER")),
    (OTHER, OTHER, WALLET, ("OTHER", "OTHER", "WALLET")),
    (OTHER, OTHER, OTHER, ("OTHER", "OTHER", "OTHER")),
    (None, WALLET, WALLET, ("UNRESOLVED", "WALLET", "WALLET")),
])
def test_close_holder_is_independent_of_authority_and_recipient(sample, holder, authority, recipient, roles):
    archive, row, tx = sample
    _close(sample, holder, authority, recipient)
    data = normalize(SIGNATURE, tx, WALLET)
    indexed = build_fact(dict(row, parser_version=data["parser_version"]), data, [])
    if WALLET in (authority, recipient):
        leg, = indexed["account_closures"]
        assert leg["owner"] is None and leg["owner_role"] == "UNRESOLVED"
        assert leg["close_authority"] == authority and leg["status"] == "PENDING"
    else:
        assert indexed["account_closures"] == []
    replay = read_archived_fact(archive, row)["fact"]
    item, = replay["account_closures"]
    assert item["owner"] == holder and item["mint"] == (MINT if holder else None)
    assert item["close_authority"] == authority and item["destination"] == recipient
    assert (item["owner_role"], item["close_authority_role"], item["destination_role"]) == roles
    assert item["status"] == ("CONFIRMED" if holder else "PENDING")
    assert item["closed_at_transaction_end"] == (True if holder else None)
    assert item["response_sha256"] == row["raw_sha256"]
    if indexed["account_closures"]:
        assert item["leg_id"] == leg["leg_id"]
    assert len(replay["account_close_refunds"]) == int(WALLET in (authority, recipient))


def test_failed_close_only_records_an_attempt(sample):
    archive, row, tx = sample
    _close(sample, OTHER, WALLET, WALLET)
    tx["meta"]["err"] = {"InstructionError": [0, "Custom"]}
    publish(*sample)
    fact = read_archived_fact(archive, row)["fact"]
    item, = fact["account_closures"]
    assert item["instruction_effect"] == "ATTEMPT_ONLY"
    assert item["owner"] is None and item["closed_at_transaction_end"] is None
    assert fact["account_close_refunds"][0]["amount_raw"] is None


def test_batch_reinitialized_close_preserves_both_lifetimes(sample):
    archive, row, tx = sample
    first = _close(sample, OTHER, OTHER, OTHER)["parsed"]
    message = tx["transaction"]["message"]
    message["accountKeys"].append(dict(pubkey=MINT, signer=False))
    account = first["info"]["account"]
    create = ix(TOKEN_2022, "initializeAccount3", account=account, owner=WALLET, mint=MINT)
    last = ix(TOKEN_2022, "closeAccount", account=account, owner=WALLET, destination=OTHER)
    message["instructions"] = [ix(TOKEN_2022, "batch", instructions=[first, create["parsed"], last["parsed"]])]
    tx["meta"]["preBalances"].append(1)
    tx["meta"]["postBalances"].append(1)
    publish(*sample)
    fact = read_archived_fact(archive, row)["fact"]
    a, b = fact["account_closures"]
    assert (a["owner"], b["owner"]) == (OTHER, WALLET)
    assert a["instruction_ref"] == [0, -1, 0] and b["instruction_ref"] == [0, -1, 2]
    assert a["leg_id"] != b["leg_id"]
    assert a["closed_at_transaction_end"] is False and b["closed_at_transaction_end"] is True
