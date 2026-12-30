"""Original-shaped, address-redacted WSOL routes through the public archive reader."""
from copy import deepcopy
import gzip
import hashlib
import json

import pytest

from frank_close_clips import load_amm_clips, load_lifetime_clips, load_native_clips
from mission_agent.mission_control.archived_wallet_facts import read_archived_fact
from mission_agent.mission_control.wallet_cost_fifo import _fee_summary
from mission_agent.mission_control.wallet_close_history import WalletCloseHistory


def replay(tmp_path, wallet, tx):
    raw = json.dumps(tx, sort_keys=True, separators=(",", ":")).encode()
    sig = tx["transaction"]["signatures"][0]
    (tmp_path / (sig + ".json.gz")).write_bytes(gzip.compress(raw))
    row = dict(wallet=wallet, slot=tx["slot"], at=tx["blockTime"], sig=sig,
               raw_sha256=hashlib.sha256(raw).hexdigest())
    return read_archived_fact(tmp_path.resolve(), row)


@pytest.mark.parametrize("case,opening,gross,wrapped,ref", [
    ("residual", 0, 1488447, 7, [0, 23]),
    ("existing", 311703134, 311703134, 310214694, [3, -1]),
    ("pump_sell", 0, 1488440, 0, [3, -1]),
    ("pump_unwrap", 0, 754475, 0, [3, -1]),
])
def test_gross_close_by_account_and_recipient(tmp_path, case, opening, gross, wrapped, ref):
    wallet, tx = load_native_clips()[case]
    original = deepcopy(tx)
    result = replay(tmp_path, wallet, tx)
    assert result["status"] == "VERIFIED"
    fact = result["fact"]
    close, = fact["account_closures"]
    item, = fact["account_close_refunds"]
    assert item["instruction_ref"] == close["instruction_ref"] == ref
    assert item["account"] == close["account"]
    assert item["status"] == "CONFIRMED_CLOSE_REFUND" and item["reason"] is None
    assert item["basis"] == "RECONCILED_NATIVE_ACCOUNT_FLOWS"
    assert item["destination"] == close["owner"] == close["destination"] == wallet
    assert item["amount_raw"] == str(gross)
    assert item["opening_lamports"] == str(opening)
    assert item["wrapped_at_close_raw"] == str(wrapped)
    assert opening + int(item["credits_lamports"]) - int(item["debits_lamports"]) == gross
    history = WalletCloseHistory()
    history.add(result)
    assert history.summary()["closes"] == 1
    fees = _fee_summary([({}, fact)])
    assert fees["close_refund_received_lamports"] == str(gross)
    assert fees["rent_refunded_lamports"] is None
    assert fees["close_refund_unknown_count"] == 0
    assert original == tx


@pytest.mark.parametrize("fault", [
    "missing_receipt", "self_transfer", "counterparty", "bad_authority", "precision",
    "inflated_funding", "late_deposit", "balance_after_close", "unmatched_fee", "unsynced",
    "missing_pump_settlement", "event_owner", "timestamp", "accumulator", "wrong_unwrap",
    "missing_account_snapshot", "duplicate_close", "reordered", "false_program", "unknown_cpi",
])
def test_corrupted_native_paths_never_assign_net_delta(tmp_path, fault):
    case = "residual"
    if fault in ("missing_pump_settlement", "event_owner", "timestamp", "unsynced"):
        case = "pump_sell"
    if fault in ("accumulator", "wrong_unwrap"):
        case = "pump_unwrap"
    if fault == "missing_account_snapshot":
        case = "existing"
    wallet, tx = load_native_clips()[case]
    meta = tx["meta"]
    group = meta["innerInstructions"][-1]["instructions"]
    keys = [q["pubkey"] for q in tx["transaction"]["message"]["accountKeys"]]
    if fault == "missing_receipt":
        del group[7]
    elif fault == "self_transfer":
        info = group[7]["parsed"]["info"]
        info["source"] = info["destination"]
    elif fault == "counterparty":
        src = keys.index(group[7]["parsed"]["info"]["source"])
        meta["postBalances"][src] -= 1
        meta["postBalances"][0] += 1
    elif fault == "bad_authority":
        group[19]["parsed"]["info"]["authority"] = keys[0]
    elif fault == "precision":
        group[7]["parsed"]["info"]["tokenAmount"]["decimals"] = 6
    elif fault == "inflated_funding":
        group[2]["parsed"]["info"]["lamports"] += 1
    elif fault == "late_deposit":
        group.insert(24, deepcopy(group[7]))
    elif fault == "balance_after_close":
        a = keys.index(group[23]["parsed"]["info"]["account"])
        meta["postBalances"][a] = 1
        meta["postBalances"][0] -= 1
    elif fault == "unmatched_fee":
        meta["fee"] += 10
    elif fault == "unsynced":
        del group[7]
    elif fault == "missing_pump_settlement":
        del group[5]
    elif fault == "event_owner":
        group[5]["accounts"] = [wallet]
    elif fault == "timestamp":
        tx["blockTime"] += 1
    elif fault == "accumulator":
        group[9]["accounts"][1] = wallet
    elif fault == "wrong_unwrap":
        group[4]["parsed"]["info"]["amount"] = "147200001"
    elif fault == "missing_account_snapshot":
        meta["preTokenBalances"] = []
    elif fault == "duplicate_close":
        group.append(deepcopy(group[23]))
    elif fault == "reordered":
        group[7], group[19] = group[19], group[7]
    elif fault == "false_program":
        group[19]["programId"] = group[2]["programId"]
    elif fault == "unknown_cpi":
        group[7]["parsed"]["type"] = "opaqueTransfer"
    result = replay(tmp_path, wallet, tx)
    if result["status"] == "VERIFIED":
        items = result["fact"]["account_close_refunds"]
        assert items and all(r["status"] == "UNRESOLVED" and r["amount_raw"] is None for r in items)
        fees = _fee_summary([({}, result["fact"])])
        assert fees["close_refund_received_lamports"] is None
        assert fees["close_refund_unknown_count"] == len(items)
    else:
        assert result["status"] == "UNRESOLVED" and result["fact"] is None


def test_confirmed_and_unknown_have_distinct_totals(tmp_path):
    wallet, tx = load_native_clips()["residual"]
    ok = replay(tmp_path, wallet, tx)["fact"]
    wallet, tx = load_native_clips()["existing"]
    tx["meta"]["fee"] += 1
    unresolved = replay(tmp_path, wallet, tx)["fact"]
    fees = _fee_summary([({}, ok), ({}, unresolved)])
    assert fees["close_refund_received_lamports"] == "1488447" and fees["close_refund_unknown_count"] == 1
    assert fees["rent_refunded_lamports"] is None


@pytest.mark.parametrize("case,gross,wrapped,event", [
    ("amm_assign", 2039280, 0, 15), ("amm_create", 97969202, 95929922, 0),
])
def test_pump_swap_volume_is_separate_from_wrapped_close(tmp_path, case, gross, wrapped, event):
    wallet, tx = load_amm_clips()[case]
    fact = replay(tmp_path, wallet, tx)["fact"]
    item, = fact["account_close_refunds"]
    assert item["instruction_ref"] == [5, -1]
    assert item["amount_raw"] == str(gross) and item["wrapped_at_close_raw"] == str(wrapped)
    assert _fee_summary([({}, fact)])["close_refund_received_lamports"] == str(gross)
    group, = [g["instructions"] for g in tx["meta"]["innerInstructions"] if g["index"] == 4]
    group[event]["accounts"] = [wallet]
    changed = replay(tmp_path, wallet, tx)["fact"]
    assert changed["account_close_refunds"][0]["amount_raw"] is None


@pytest.mark.parametrize("case,expected", [
    ("dual", [([2, 27], "1488440"), ([3, 0], "1443759085")]),
    ("other_owner", [([4, 2], "2039280")]),
    ("amm_unwrap", [([5, -1], "959528853")]),
    ("sell_v2", [([5, -1], "2039280")]),
    ("buy_v2", [([5, -1], "2039280")]),
    ("reopened", [([2, 15], "2049859231"), ([2, 35], "1488441")]),
])
def test_multi_account_and_independent_lifetimes(tmp_path, case, expected):
    wallet, tx = load_lifetime_clips()[case]
    result = replay(tmp_path, wallet, tx)
    assert result["status"] == "VERIFIED"
    fact = result["fact"]
    received = [item for item in fact["account_close_refunds"] if item["destination_role"] == "WALLET"]
    assert [(r["instruction_ref"], r["amount_raw"]) for r in received] == expected
    assert all(r["basis"] == "RECONCILED_NATIVE_ACCOUNT_FLOWS" for r in received)
    history = WalletCloseHistory()
    history.add(result)
    if case == "other_owner":
        c, = fact["account_closures"]
        assert c["owner"] == c["close_authority"] != wallet and c["destination"] == wallet
        assert history.summary()["closes"] == 0
    if case == "reopened":
        first, second = received
        assert first["account"] == second["account"] and second["opening_lamports"] == "0"
        assert second["credits_lamports"] == "1488441" and second["wrapped_at_close_raw"] == "1"
        assert history.summary()["closes"] == 2 and history.summary()["reinitialized_after_close"] == 1
        funding = [q for q in fact["account_funding"]["items"] if q["account"] == first["account"]]
        assert [(q["funding_instruction_ref"], q["payer_role"]) for q in funding] == [
            ([2, 8], "OTHER"), ([2, 29], "WALLET")]


def test_two_initializations_without_a_proved_close_are_not_two_lifetimes(tmp_path):
    wallet, tx = load_lifetime_clips()["reopened"]
    group, = [g["instructions"] for g in tx["meta"]["innerInstructions"] if g["index"] == 2]
    del group[15]
    fact = replay(tmp_path, wallet, tx)["fact"]
    item, = fact["account_close_refunds"]
    assert item["status"] == "UNRESOLVED" and item["amount_raw"] is None
    rows = [q for q in fact["account_funding"]["items"] if q["account"] == item["account"]]
    assert len(rows) == 2 and all(q["amount_raw"] is None for q in rows)
