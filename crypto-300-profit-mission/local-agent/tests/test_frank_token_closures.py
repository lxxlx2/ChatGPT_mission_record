"""Three minimized archived CPI fragments plus synthetic counterexamples.

The fixture retains only SPL lifetime operations, address equality within each
fragment, pre/post identities and whether the account had lamports. Transaction
envelopes, account indexes, quantities, signatures and addresses are synthetic.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from mission_agent.meme.historical_accounts import (
    HistoricalAccountEvidenceError, bind_seeded_ata_transaction, observe_token_accounts,
)
from mission_agent.meme.token_closures import observe_token_closures
from test_meme_holder_ranks import key, P, P22

FRAGMENTS = Path(__file__).with_name("fixtures") / "frank_token_closures.json"
WALLET, ACCOUNT, MINT, AUTHORITY, REFUND, ROUTER, OTHER = [key(i) for i in range(301, 308)]
NAMES = [WALLET, ACCOUNT, MINT, AUTHORITY, REFUND, ROUTER, OTHER, P, P22]
SIG = "fixture"


def fragment(label):
    aliases = dict(wallet=WALLET, account=ACCOUNT, mint=MINT, authority=AUTHORITY, refund=REFUND, spl=P)

    def expand(value):
        if isinstance(value, list):
            return [expand(x) for x in value]
        if isinstance(value, dict):
            return {k: expand(v) for k, v in value.items()}
        return aliases.get(value, value)

    data = expand(json.loads(FRAGMENTS.read_text())[label])
    meta = {"err": None, "innerInstructions": [{"index": 0, "instructions": data["innerInstructions"]}]}
    for phase in ("pre", "post"):
        balances = meta[phase + "Balances"] = [1] * len(NAMES)
        balances[1] = int(data[phase + "Funded"])
        rows = meta[phase + "TokenBalances"] = data[phase + "TokenBalances"]
        for row in rows:
            row.update(accountIndex=NAMES.index(row["accountIndex"]), uiTokenAmount={"amount": "0", "decimals": 0})
    message = {"accountKeys": [{"pubkey": name} for name in NAMES], "instructions": [{"programId": ROUTER}]}
    return {"slot": 123, "meta": meta, "transaction": {"signatures": [SIG], "message": message}}


def steps(tx):
    return tx["meta"]["innerInstructions"][0]["instructions"]


def ix(op, program=P, **fields):
    return {"programId": program, "parsed": {"type": op, "info": {"account": ACCOUNT, **fields}}}


def close(owner=WALLET, program=P):
    return ix("closeAccount", program, owner=owner, destination=REFUND)


def observe(tx):
    return observe_token_closures(tx, SIG, expected_slot=123)


def legacy(tx):
    rows = observe_token_accounts(tx, SIG, MINT, WALLET, 0)
    seeded = bind_seeded_ata_transaction(tx, SIG, 123, WALLET, MINT, P, ACCOUNT, 0)
    assert len(rows) == 1 and rows[0]["balance_phase"] == "pre"
    assert seeded["closed_at_transaction_end"] == (
        rows[0]["closure_at_transaction_end"] == "CONFIRMED_CLOSED_AT_TRANSACTION_END")
    return seeded["closed_at_transaction_end"]


@pytest.mark.parametrize("label,holder,authority,dest,basis,inner,reopened", [
    ("temporary", WALLET, WALLET, REFUND, "INITIALIZE_ACCOUNT", 2, False),
    ("delegated", WALLET, AUTHORITY, REFUND, "PRE_TOKEN_BALANCE", 0, False),
    ("reopened", AUTHORITY, AUTHORITY, AUTHORITY, "PRE_TOKEN_BALANCE", 0, True),
])
def test_archived_fragments(label, holder, authority, dest, basis, inner, reopened):
    tx = fragment(label)
    original = deepcopy(tx)
    row, = observe(tx)
    assert row["status"] == "CONFIRMED" and row["reason"] is None
    assert (row["signature"], row["slot"], row["account"], row["program_id"], row["mint"]) == (
        SIG, 123, ACCOUNT, P, MINT)
    assert (row["outer_index"], row["inner_index"], row["batch_index"]) == (0, inner, None)
    assert (row["owner"], row["close_authority"], row["destination"]) == (holder, authority, dest)
    assert row["owner_basis"] == basis
    assert row["initialized_in_transaction"] == (label == "temporary")
    assert row["reinitialized_after_close"] is reopened
    assert row["closed_at_transaction_end"] is (not reopened)
    assert tx == original
    assert row["response_sha256"] == hashlib.sha256(
        json.dumps(original, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    records = observe_token_accounts(tx, SIG, MINT, holder, 0)
    if label == "temporary":
        assert records == []
    elif reopened:
        assert [r["balance_phase"] for r in records] == ["pre", "post"]
        assert all(r["closure_at_transaction_end"] == "NOT_PROVEN" for r in records)
    else:
        assert legacy(tx)


def test_multiple_lifetimes_across_cpi_outer_and_spl_batch():
    tx = fragment("delegated")
    outer = tx["transaction"]["message"]["instructions"]
    outer.extend([
        ix("initializeAccount2", P22, mint=OTHER, owner=REFUND),
        {"programId": P22, "parsed": {"type": "batch", "info": {"instructions": [
            close(REFUND, P22)["parsed"],
            ix("initializeAccount3", P22, mint=MINT, owner=AUTHORITY)["parsed"],
            close(AUTHORITY, P22)["parsed"],
        ]}}},
    ])
    rows = observe(tx)
    assert [(r["outer_index"], r["inner_index"], r["batch_index"]) for r in rows] == [
        (0, 0, None), (2, None, 0), (2, None, 2)]
    assert [(r["owner"], r["mint"], r["program_id"], r["closed_at_transaction_end"]) for r in rows] == [
        (WALLET, MINT, P, False), (REFUND, OTHER, P22, False), (AUTHORITY, MINT, P22, True)]
    assert all(r["status"] == "CONFIRMED" for r in rows)
    assert not legacy(tx)


def test_set_authority_tracks_holder_and_delegate_independently():
    tx = fragment("delegated")
    steps(tx)[:0] = [
        ix("setAuthority", authorityType="closeAccount", authority=WALLET, newAuthority=AUTHORITY),
        ix("setAuthority", authorityType="accountOwner", authority=WALLET, newAuthority=OTHER),
    ]
    row, = observe(tx)
    assert (row["owner"], row["owner_basis"], row["close_authority"]) == (OTHER, "SET_AUTHORITY", AUTHORITY)
    assert not legacy(tx)
    steps(tx).insert(-1, ix("setAuthority", authorityType="closeAccount", authority=AUTHORITY, newAuthority=None))
    assert observe(tx)[0]["status"] == "PENDING"
    steps(tx)[-1] = close(OTHER)
    assert observe(tx)[0]["owner"] == OTHER


def test_multisig_and_foreign_program_lookalikes():
    tx = fragment("delegated")
    steps(tx)[:] = [
        ix("initializeAccount", ROUTER, mint=OTHER, owner=OTHER),
        ix("setAuthority", ROUTER, authorityType="accountOwner", authority=WALLET, newAuthority=OTHER),
        close(OTHER, ROUTER),
        ix("closeAccount", multisigOwner=AUTHORITY, destination=REFUND, signers=[OTHER]),
    ]
    row, = observe(tx)
    assert (row["owner"], row["close_authority"], row["inner_index"]) == (WALLET, AUTHORITY, 3)
    assert legacy(tx)


@pytest.mark.parametrize("mutation", [
    "absent", "immutable_only", "foreign", "late", "malformed", "wrong_program", "duplicate",
    "wrong_mint_key", "bad_authority", "bad_refund", "conflicting_authorities", "unknown_pre",
])
def test_no_inferred_holder_from_fake_initialization_or_close_parties(mutation):
    tx = fragment("temporary")
    ops = steps(tx)
    info = ops[-1]["parsed"]["info"]
    if mutation == "absent":
        ops[:2] = [ix("createIdempotent", ROUTER, wallet=WALLET, mint=MINT)]
    elif mutation == "immutable_only":
        del ops[1]
    elif mutation == "foreign":
        ops[1]["programId"] = ROUTER
    elif mutation == "late":
        ops.append(ops.pop(1))
    elif mutation == "malformed":
        ops[1]["parsed"]["info"].pop("owner")
    elif mutation == "wrong_program":
        ops[1]["programId"] = P22
    elif mutation == "duplicate":
        ops.insert(0, deepcopy(ops[1]))
    elif mutation == "wrong_mint_key":
        ops[1]["parsed"]["info"]["mint"] = key(999)
    elif mutation == "bad_authority":
        info["owner"] = AUTHORITY
    elif mutation == "bad_refund":
        info["destination"] = ACCOUNT
    elif mutation == "conflicting_authorities":
        info["multisigOwner"] = AUTHORITY
    else:
        del tx["meta"]["preTokenBalances"]
    row, = observe(tx)
    assert row["status"] == "PENDING" and row["reason"]
    assert row["owner"] is row["owner_basis"] is row["closed_at_transaction_end"] is None
    assert row["destination"] == info["destination"] and row["account"] == ACCOUNT


@pytest.mark.parametrize("mutation", [
    "repeat", "opaque", "indexed_opaque", "unspecified_opaque", "owner_change", "program_change",
    "double_init", "bad_reopen", "missing_post_lamports", "no_initial_lamports", "unknown_inner",
    "unknown_target", "unknown_destination",
])
def test_inconsistent_closes_do_not_certify_pre_balances(mutation):
    tx = fragment("delegated")
    ops = steps(tx)
    if mutation == "repeat":
        ops.append(close())
    elif mutation == "opaque":
        ops.insert(0, {"programId": P, "accounts": [ACCOUNT], "data": "opaque"})
    elif mutation == "indexed_opaque":
        ops.insert(0, {"programIdIndex": NAMES.index(P), "accounts": [1], "data": "opaque"})
    elif mutation == "unspecified_opaque":
        ops.insert(0, {"programId": P})
    elif mutation == "owner_change":
        ops.insert(0, ix("setAuthority", authorityType="accountOwner", authority=OTHER, newAuthority=WALLET))
    elif mutation == "program_change":
        ops.insert(0, ix("setAuthority", P22, authorityType="closeAccount", authority=WALLET, newAuthority=AUTHORITY))
    elif mutation == "unknown_target":
        change = ix("setAuthority", authorityType="accountOwner", authority=WALLET, newAuthority=OTHER)
        del change["parsed"]["info"]["account"]
        ops.insert(0, change)
    elif mutation == "unknown_destination":
        for key_info in tx["transaction"]["message"]["accountKeys"]:
            key_info["signer"] = key_info["pubkey"] == WALLET
        ops[0]["parsed"]["info"]["destination"] = key(999)
    elif mutation == "double_init":
        ops.insert(0, ix("initializeAccount3", mint=MINT, owner=WALLET))
    elif mutation == "bad_reopen":
        ops.append(ix("initializeAccount", mint=MINT, owner=WALLET))
    elif mutation == "missing_post_lamports":
        del tx["meta"]["postBalances"]
    elif mutation == "no_initial_lamports":
        tx["meta"]["preBalances"][1] = 0
    else:
        tx["transaction"]["message"]["instructions"] = list(ops)
        tx["meta"]["innerInstructions"] = None
    rows = observe(tx)
    assert len(rows) == (2 if mutation == "repeat" else 1)
    assert all(r["status"] == "PENDING" and r["owner"] is None for r in rows)
    assert not legacy(tx)


@pytest.mark.parametrize("field", ["programId", "owner", "mint"])
def test_post_recreation_must_match_final_identity(field):
    tx = fragment("reopened")
    tx["meta"]["postTokenBalances"][0][field] = P22 if field == "programId" else OTHER
    assert observe(tx)[0]["status"] == "PENDING"


def test_unrelated_opaque_account_does_not_hide_other_evidence():
    tx = fragment("delegated")
    steps(tx).insert(0, {"programId": P, "accounts": [OTHER], "data": "opaque"})
    assert observe(tx)[0]["status"] == "CONFIRMED"


def test_failed_transaction_and_identity_checks():
    tx = fragment("temporary")
    tx["meta"]["err"] = {"InstructionError": [0, "failed"]}
    assert observe(tx) == []
    tx["meta"]["err"] = None
    with pytest.raises(HistoricalAccountEvidenceError, match="IDENTITY"):
        observe_token_closures(tx, "wrong")
    with pytest.raises(HistoricalAccountEvidenceError, match="SLOT"):
        observe_token_closures(tx, SIG, expected_slot=124)
    tx["meta"]["innerInstructions"] *= 2
    with pytest.raises(HistoricalAccountEvidenceError, match="ORDER"):
        observe(tx)


@pytest.mark.parametrize("case", ["duplicate_group", "unbound_program", "bad_batch"])
def test_balance_survives_unprovable_close_order(case):
    tx = fragment("delegated")
    if case == "duplicate_group":
        tx["meta"]["innerInstructions"] *= 2
    elif case == "unbound_program":
        steps(tx)[0]["programIdIndex"] = NAMES.index(P22)
    else:
        steps(tx).insert(0, ix("batch", instructions=[]))
    with pytest.raises(HistoricalAccountEvidenceError):
        observe(tx)
    before, = observe_token_accounts(tx, SIG, MINT, WALLET, 0)
    assert before["balance_phase"] == "pre" and before["raw"] == "0"
    assert before["closure_at_transaction_end"] == "NOT_PROVEN"
    seeded = bind_seeded_ata_transaction(tx, SIG, 123, WALLET, MINT, P, ACCOUNT, 0)
    assert not seeded["closed_at_transaction_end"]
    assert not seeded["positive_owner_delta"]
