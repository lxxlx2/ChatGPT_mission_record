"""Archived Token-2022 balance reconciliation.

The five clips retain connected transfer quantities, pre/post raw balances,
decimals and instruction order from saved originals. Account references are
local ordinals. No signature, wallet, routing payload or live endpoint.
"""
import json
from pathlib import Path

import pytest

from mission_agent.mission_control.archived_token_receipts import reconcile_receipts
from test_frank_wallet_close_history import replay
from test_meme_holder_ranks import key, P22

WALLET, ACCOUNT, MINT = [key(i) for i in range(500, 503)]


def clip(label):
    src = Path(__file__).with_name("fixtures") / "frank_token_2022_credits.json"
    case = json.loads(src.read_text())[label]
    names = [key(500 + i) for i in range(case["addresses"])]
    snapshots = {}
    instructions = []

    def amount(raw):
        return {"amount": raw, "decimals": case["decimals"]}

    for side in ("pre", "post"):
        for index, owner, raw in case[side]:
            snapshots.setdefault(index, {})[side] = [{
                "owner": names[owner], "mint": MINT, "programId": P22, "accountIndex": index,
                "uiTokenAmount": amount(raw)}]
    for i, j, kind, account, *args in case["operations"]:
        info = {"account": names[account]}
        if kind.startswith("transfer"):
            dest, raw, fee = args
            info = {"source": names[account], "destination": names[dest], "mint": MINT,
                    "tokenAmount": amount(raw)}
            if fee is not None:
                info["feeAmount"] = amount(fee)
        elif kind.startswith("initializeAccount"):
            info.update(mint=MINT, owner=names[args[0]])
        elif kind == "harvestWithheldTokensToMint":
            info = {"sourceAccounts": [names[account]], "mint": MINT}
        instructions.append(([i, j], {"programId": P22, "parsed": {"type": kind, "info": info}}))
    return instructions, names, snapshots, WALLET


def destination(*args):
    return next(x for x in reconcile_receipts(*args) if x["account"] == ACCOUNT)


@pytest.mark.parametrize("name,gross,actual,outgoing,explicit", [
    ("split", "790224579829", "766517842433", "0", None),
    ("temporary", "5084209815", "5058788765", "5058788765", None),
    ("forwarded", "396902574", "396108768", "396108768", None),
    ("checked", "2347177829607", "2276762494718", "0", "70415334889"),
    ("peer", "3291357291345", "3258443718431", "0", None),
])
def test_saved_connected_credits(name, gross, actual, outgoing, explicit):
    rec = destination(*clip(name))
    assert rec["status"] == "VERIFIED"
    assert (rec["gross_raw"], rec["received_raw"], rec["outgoing_raw"]) == (gross, actual, outgoing)
    assert rec["balance_change_raw"] == str(int(actual) - int(outgoing))
    assert rec["difference_raw"] == str(int(gross) - int(actual))
    assert rec["explicit_fee_raw"] == explicit
    assert rec["wallet_owned"] == (name != "peer")
    assert rec["closed"] == (name == "temporary")
    if name in ("temporary", "split"):
        assert [x["received_raw"] for x in rec["legs"]] == [None, None]
    else:
        assert sum(int(x["received_raw"]) for x in rec["legs"]) == int(actual)


@pytest.mark.parametrize("problem", ["post", "source", "duplicate", "mint", "program", "owner",
                                     "decimals", "impossible", "order", "negative", "uninitialized", "fee"])
def test_missing_or_conflicting_evidence_is_not_zero(problem):
    ops, names, balances, wallet = clip("split")
    info = ops[-1][1]["parsed"]["info"]
    if problem == "post":
        balances.pop(1)
    elif problem == "source":
        balances[4].pop("pre")
    elif problem == "duplicate":
        balances[1]["post"] *= 2
    elif problem == "mint":
        info["mint"] = key(88)
    elif problem == "program":
        balances[3]["post"][0]["programId"] = key(100)
    elif problem == "owner":
        balances[1]["post"][0]["owner"] = key(100)
    elif problem == "decimals":
        info["tokenAmount"]["decimals"] = True
    elif problem == "impossible":
        balances[1]["post"][0]["uiTokenAmount"]["amount"] = "790224579830"
    elif problem == "order":
        ops.reverse()
    elif problem == "negative":
        info["tokenAmount"]["amount"] = "-1"
    elif problem == "uninitialized":
        ops.pop(1)
    elif problem == "fee":
        ops[-1][1]["parsed"]["type"] = "transferCheckedWithFee"
        info["feeAmount"] = {"amount": "23706737397", "decimals": 6}
    value = destination(ops, names, balances, wallet)
    assert value["status"] == "UNRESOLVED" and value["received_raw"] is None
    assert value["explicit_fee_raw"] is None and value["difference_raw"] is None


def test_known_single_residual_not_proportional_split():
    ops, names, balances, wallet = clip("split")
    ops[-1][1]["parsed"]["type"] = "transferCheckedWithFee"
    ops[-1][1]["parsed"]["info"]["feeAmount"] = {"amount": "23000000000", "decimals": 6}
    rec = destination(ops, names, balances, wallet)
    assert [r["received_raw"] for r in rec["legs"]] == ["37170592110", "729347250323"]
    assert rec["explicit_fee_raw"] is None


@pytest.mark.parametrize("op,change", [("mintTo", 20), ("burn", -20)])
def test_supply_change_does_not_enter_transfer_amount(op, change):
    ops, names, balances, wallet = clip("split")
    ops.append(([2, 39], {"programId": P22, "parsed": {"type": op, "info": {
        "account": ACCOUNT, "mint": MINT, "amount": "20"}}}))
    balances[1]["post"][0]["uiTokenAmount"]["amount"] = str(766517842433 + change)
    value = destination(ops, names, balances, wallet)
    assert value["supply_change_raw"] == str(change)
    assert value["received_raw"] == "766517842433"


def test_full_replay_gross_legs_and_failed_transaction(tmp_path):
    ops, names, balances, wallet = clip("split")
    names.extend([P22, key(902)])
    meta = {"err": None, "innerInstructions": [], "preBalances": [1]*len(names), "postBalances": [1]*len(names)}
    for side in ("pre", "post"):
        meta[side+"TokenBalances"] = [b for pair in balances.values() for b in pair.get(side, [])]
    tx = {"slot": 11, "meta": meta, "transaction": {"message": {
        "accountKeys": [{"pubkey": s, "writable": True} for s in names],
        "instructions": [op for _, op in ops]}}}
    fact = replay(tmp_path, tx, wallet)["fact"]
    credit, = fact["token_2022_receipts"]
    assert credit["received_raw"] == "766517842433"
    assert [leg["raw_amount"] for leg in fact["token_transfers"]] == ["37877329506", "752347250323"]
    assert all(leg["destination_received_raw"] is None for leg in fact["token_transfers"])
    assert fact["economic_exchange"] is None
    meta["err"] = {"InstructionError": [2, "Custom"]}
    failed = replay(tmp_path, tx, wallet, tag=4)["fact"]
    assert not failed.get("token_2022_receipts")
    assert all("destination_received_raw" not in leg for leg in failed["token_transfers"])


def test_unbound_close_and_missing_lifetime_cannot_fill_a_receipt():
    ops, names, balances, wallet = clip("temporary")
    assert destination(ops[:-1], names, balances, wallet)["received_raw"] is None
    assert destination(ops + ops[:2], names, balances, wallet)["received_raw"] is None
    # An operation for the wrong mint cannot witness a withheld-token harvest.
    ops[-2][1]["parsed"]["info"]["mint"] = key(910)
    assert destination(ops, names, balances, wallet)["received_raw"] is None


def test_huge_values_and_proven_zero_are_exact():
    ops, names, balances, wallet = clip("split")
    ops.pop()
    n = 2**64 - 1
    ops[-1][1]["parsed"]["info"]["tokenAmount"]["amount"] = str(n)
    balances[3]["pre"][0]["uiTokenAmount"]["amount"] = str(n)
    balances[3]["post"][0]["uiTokenAmount"]["amount"] = "0"
    for raw in ("0", str(n - 1)):
        balances[1]["post"][0]["uiTokenAmount"]["amount"] = raw
        result = destination(ops, names, balances, wallet)
        assert result["received_raw"] == raw == result["legs"][0]["received_raw"]
        assert result["explicit_fee_raw"] is None
