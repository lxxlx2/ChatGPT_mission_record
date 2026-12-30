"""Token-account recovery, independent of the owner-key scanner.

Minimized, anonymized jsonParsed records retain the observed target key positions,
precision, balances, instruction shapes and failure code. Signatures, public keys,
timestamps and slots are synthetic. No RPC.
"""
from copy import deepcopy

import pytest

from mission_agent.mission_control.recovered_observation import observe
from test_meme_holder_ranks import key, P, P22

ACCOUNT, OWNER, MINT, PEER, AUTH = [key(i) for i in range(890, 895)]
SIG = "1" * 63 + "2"
REF = dict(signature=SIG, slot=12345, blockTime=1700000000, err=None)
TARGET = dict(account=ACCOUNT, wallet=OWNER, mint=MINT, program_id=P22, decimals=6)


def balance(index, amount, program=P22):
    return dict(accountIndex=index, owner=OWNER, mint=MINT, programId=program,
                uiTokenAmount={"amount": amount, "decimals": 6})


def clip(index=1, before="5650919190457", after="5650929190457", program=P22, *, count=24):
    names = [key(900 + i) for i in range(count)]
    names[0], names[index], names[12 if index != 12 else 11], names[-1] = AUTH, ACCOUNT, PEER, program
    keys = [dict(pubkey=name, signer=i == 0, writable=i < count-1) for i, name in enumerate(names)]
    ix = dict(programId=program, parsed=dict(type="transfer", info=dict(
        source=PEER, destination=ACCOUNT, authority=AUTH, amount="10000000")))
    msg = dict(accountKeys=keys, instructions=[ix])
    return dict(slot=REF["slot"], blockTime=REF["blockTime"],
                transaction=dict(signatures=[SIG], message=msg), meta=dict(
                    err=None, preTokenBalances=[balance(index, before, program)],
                    postTokenBalances=[balance(index, after, program)], innerInstructions=[]))


def test_recovered_readonly_reference_close_of_other_account():
    tx = clip(14, "0", "0", count=25)
    msg, meta = tx["transaction"]["message"], tx["meta"]
    msg["accountKeys"][14]["writable"] = False
    msg["instructions"] = [{"programId": key(998)}]
    close = dict(programId=P22, parsed=dict(type="closeAccount", info=dict(
        account=PEER, destination=AUTH, multisigOwner=AUTH, signers=[AUTH])))
    meta["innerInstructions"] = [{"index": 0, "instructions": [close]}]
    meta["preTokenBalances"].append({**balance(12, "0"), "owner": AUTH})
    meta["preBalances"] = [1] * 25
    meta["postBalances"] = [1] * 25
    meta["postBalances"][12] = 0
    row = observe(tx, REF, {**TARGET, "decimals": None})
    assert (row["status"], row["closed"], row["decimals"]) == ("VERIFIED", False, 6)
    assert row["pre"] == row["post"] == row["change_raw"] == "0"
    assert row["classification"] is row["cost_raw"] is None


def test_failed_signature_body_is_bound_but_no_balance_or_transfer():
    tx = clip(12)
    tx["transaction"]["message"]["accountKeys"][12]["writable"] = False
    tx["meta"].update(preTokenBalances=[], postTokenBalances=[], err={"InstructionError": [3, {"Custom": 4}]})
    ref = {**REF, "err": deepcopy(tx["meta"]["err"])}
    row = observe(tx, ref, {**TARGET, "decimals": None})
    assert row["status"] == "FAILED"
    assert all(row[k] is None for k in ("pre", "post", "change_raw", "decimals", "cost_raw", "classification"))
    with pytest.raises(ValueError):
        observe(tx, REF, TARGET)
    with pytest.raises(ValueError):
        observe(tx, ref, {**TARGET, "account": key(4567)})


@pytest.mark.parametrize("program,index,pre,post,units,checked", [
    (P22, 1, "5650919190457", "5650929190457", "10000000", False),
    (P, 2, "5555128513191", "5555168513191", "40000000", False),
    (P22, 5, "4783156506711", "4783174017390", "17510679", True),
])
def test_actual_transfer_without_owner_in_account_keys(program, index, pre, post, units, checked):
    tx = clip(index, pre, post, program)
    msg = tx["transaction"]["message"]
    assert all(k["pubkey"] != OWNER for k in msg["accountKeys"])
    ix = msg["instructions"][0]["parsed"]
    ix["info"]["amount"] = units
    if checked:
        ix["type"] = "transferChecked"
        ix["info"].pop("amount")
        ix["info"].update(mint=MINT, tokenAmount={"amount": units, "decimals": 6})
        msg["accountKeys"][17]["pubkey"] = MINT
    target = {**TARGET, "program_id": program}
    before = deepcopy(tx)
    row = observe(tx, REF, target)
    assert tx == before
    assert (row["status"], row["classification"], row["change_raw"]) == ("VERIFIED", "TRANSFER_IN", units)
    assert (row["pre"], row["post"], row["signature"], row["slot"]) == (pre, post, SIG, REF["slot"])
    assert row["cost_raw"] is None


def test_close_requires_exact_lifetime_and_pre_balance_owner_not_delegate():
    from test_frank_token_closures import ACCOUNT as address, AUTHORITY, MINT as mint, WALLET, fragment
    tx = fragment("delegated")
    tx.update(slot=REF["slot"], blockTime=REF["blockTime"])
    tx["transaction"]["signatures"] = [SIG]
    target = dict(wallet=WALLET, account=address, program_id=P, mint=mint, decimals=0)
    row = observe(tx, REF, target)
    assert row["status"] == "VERIFIED" and row["closed"] is True
    assert row["pre"] == "0" and row["post"] is row["change_raw"] is row["cost_raw"] is None
    with pytest.raises(ValueError):
        observe(tx, REF, {**target, "wallet": AUTHORITY})
    tx["meta"]["innerInstructions"] = []
    row = observe(tx, REF, target)
    assert row["status"] == "PARTIAL" and row["closed"] is None


@pytest.mark.parametrize("error", [
    "slot", "time", "signature", "err", "absent_error", "dup_key", "dup_balance", "index",
    "out_of_range", "owner", "program", "mint", "precision", "bool_precision", "negative",
    "overflow", "int", "fraction", "leading_zero", "writable", "empty", "bad_request",
])
def test_nonmatching_or_corrupt_body_rejected(error):
    tx = clip()
    meta, keys = tx["meta"], tx["transaction"]["message"]["accountKeys"]
    row = meta["preTokenBalances"][0]
    amount = row["uiTokenAmount"]
    if error == "slot":
        tx["slot"] += 1
    elif error == "time":
        tx["blockTime"] += 1
    elif error == "signature":
        tx["transaction"]["signatures"].insert(0, "1" * 64)
    elif error == "err":
        meta["err"] = "BlockhashNotFound"
    elif error == "absent_error":
        del meta["err"]
    elif error == "dup_key":
        keys.append(keys[1])
    elif error == "dup_balance":
        meta["preTokenBalances"].append(deepcopy(row))
    elif error == "index":
        row["accountIndex"] = True
    elif error == "out_of_range":
        row["accountIndex"] = len(keys)
    elif error in ("owner", "mint"):
        row[error] = key(3231)
    elif error == "program":
        row["programId"] = P
    elif error in ("precision", "bool_precision"):
        amount["decimals"] = True if error == "bool_precision" else 7
    elif error == "writable":
        keys[1]["writable"] = False
    elif error == "empty":
        tx["transaction"]["signatures"] = []
    elif error == "bad_request":
        tx = None
    else:
        amount["amount"] = {"negative": "-1", "overflow": str(2**64), "int": 15, "fraction": "0.123",
                            "leading_zero": "001"}[error]
    with pytest.raises(ValueError):
        observe(tx, REF, TARGET)


@pytest.mark.parametrize("side", ["pre", "post", "both"])
def test_missing_balance_never_assumed_zero(side):
    tx = clip()
    for phase in ("pre", "post"):
        if side in (phase, "both"):
            tx["meta"][phase + "TokenBalances"] = []
            tx["meta"][phase + "Balances"] = [0] * 24
    row = observe(tx, REF, TARGET)
    assert row["status"] == "PARTIAL" and row["change_raw"] is row["cost_raw"] is None
    assert row["pre"] == ("5650919190457" if side == "post" else None)
    assert row["post"] == ("5650929190457" if side == "pre" else None)


@pytest.mark.parametrize("unproven", ["wrong_program", "wrong_amount", "wrong_target", "missing_inner", "unknown"])
def test_no_guess_from_net_change(unproven):
    tx = clip()
    ix = tx["transaction"]["message"]["instructions"][0]
    if unproven == "wrong_program":
        ix["programId"] = P
    elif unproven == "wrong_amount":
        ix["parsed"]["info"]["amount"] = "9999999"
    elif unproven == "wrong_target":
        ix["parsed"]["info"]["destination"] = PEER
    elif unproven == "missing_inner":
        tx["meta"]["innerInstructions"] = None
    elif unproven == "unknown":
        ix["parsed"]["type"] = "unsupported"
    row = observe(tx, REF, TARGET)
    assert row["change_raw"] == "10000000"
    assert row["classification"] is row["cost_raw"] is None


def test_inner_checked_fee_and_outbound_amount_are_not_buy_sell():
    tx = clip(before="0", after="997")
    msg = tx["transaction"]["message"]
    msg["accountKeys"][17]["pubkey"] = MINT
    ix = msg["instructions"].pop()
    msg["instructions"] = [{"programId": key(998)}]
    ix["parsed"].update(type="transferCheckedWithFee", info=dict(
        source=PEER, destination=ACCOUNT, authority=AUTH, mint=MINT,
        tokenAmount=dict(amount="1000", decimals=6), feeAmount=dict(amount="3", decimals=6)))
    tx["meta"]["innerInstructions"] = [{"index": 0, "instructions": [ix]}]
    row = observe(tx, REF, TARGET)
    assert row["classification"] == "TRANSFER_IN" and row["change_raw"] == "997"
    ix["parsed"]["info"].update(destination=PEER, source=ACCOUNT)
    tx["meta"]["preTokenBalances"][0]["uiTokenAmount"]["amount"] = "1997"
    row = observe(tx, REF, TARGET)
    assert row["classification"] == "TRANSFER_OUT" and row["change_raw"] == "-1000"
    assert row["cost_raw"] is None
