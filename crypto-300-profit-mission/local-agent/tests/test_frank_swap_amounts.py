"""Independent DEX amount vs whole-signature wallet movement, synthetic originals only."""
import hashlib
import json

import pytest

from mission_agent.frank.parser import DEX_PROGRAMS, WSOL
from mission_agent.meme.holder_ranks import LEGACY_TOKEN_PROGRAM, _b58
from mission_agent.mission_control.frank_swap_amounts import has_external_usdc_transfer, prove_swap_amounts
from mission_agent.signals.classifier import classify
from mission_agent.signals.policy import USDC


WALLET, POOL, MINT, HOP, OUTPUT, CASH, VIA, VAULT, POOL_CASH, OTHER, INTERMEDIATE, RECIPIENT = (
    _b58(bytes([i]) * 32) for i in range(1, 13))
SIGNATURE = _b58(b"x" * 64)
DEX = sorted(DEX_PROGRAMS)[0]


def transfer(src, dst, mint, raw, owner):
    info = {"source": src, "destination": dst, "mint": mint, "authority": owner,
            "tokenAmount": {"amount": str(raw), "decimals": 6}}
    return {"programId": LEGACY_TOKEN_PROGRAM, "parsed": {"type": "transferChecked", "info": info}}


def original(direction="BUY", extra=75_001):
    buy = direction == "BUY"
    names = [WALLET, OUTPUT, CASH, VIA, VAULT, POOL_CASH, INTERMEDIATE, OTHER, DEX, LEGACY_TOKEN_PROGRAM]
    accounts = [
        (MINT, WALLET, 0 if buy else 4_000_000, 4_000_000 if buy else 0),
        (USDC, WALLET, 15_000_000, (5_000_000 if buy else 25_000_000) - extra),
        (HOP, WALLET, 0, 0),
        (MINT, POOL, 4_000_000 if buy else 0, 0 if buy else 4_000_000),
        (USDC, POOL, 10_000_000, 20_000_000 if buy else 0),
        (HOP, POOL, 1_000_000, 1_000_000),
        (USDC, RECIPIENT, 0, extra),
    ]
    first = (transfer(CASH, POOL_CASH, USDC, 10_000_000, WALLET) if buy else
             transfer(OUTPUT, VAULT, MINT, 4_000_000, WALLET))
    last = (transfer(VAULT, OUTPUT, MINT, 4_000_000, POOL) if buy else
            transfer(POOL_CASH, CASH, USDC, 10_000_000, POOL))
    inner = [first, transfer(INTERMEDIATE, VIA, HOP, 572_300, POOL),
             transfer(VIA, INTERMEDIATE, HOP, 572_300, WALLET), last]
    outer = [{"programId": DEX, "accounts": names[:7], "parsed": {"type": "swap", "info": {}}}]
    if extra:
        outer.append(transfer(CASH, OTHER, USDC, extra, WALLET))

    def snapshot(side):
        return [{"accountIndex": i, "mint": row[0], "owner": row[1], "programId": LEGACY_TOKEN_PROGRAM,
                 "uiTokenAmount": {"decimals": 6, "amount": str(row[side])}}
                for i, row in enumerate(accounts, 1)]

    return {"slot": 312, "blockTime": 1796190000, "transaction": {"signatures": [SIGNATURE], "message": {
        "accountKeys": [{"pubkey": name, "signer": name == WALLET} for name in names],
        "instructions": outer}}, "meta": {"fee": 5000, "err": None,
        "preBalances": [10000] * len(names), "postBalances": [5000] + [10000] * (len(names) - 1),
        "preTokenBalances": snapshot(2), "postTokenBalances": snapshot(3),
        "innerInstructions": [{"index": 0, "instructions": inner}], "logMessages": []}}


def prove(tx, direction="BUY", event=None, **kw):
    raw = json.dumps(tx, sort_keys=True, separators=(",", ":")).encode()
    identity = {"mint": MINT, "wallet": WALLET, "signature": SIGNATURE, "slot": 312, "block_time": 1796190000,
                "raw_hash": hashlib.sha256(raw).hexdigest(), "direction": direction}
    return prove_swap_amounts(tx, event if event is not None else classify(SIGNATURE, tx, WALLET),
                              **{**identity, **kw})


@pytest.mark.parametrize("direction,net", [("BUY", "10.075001"), ("SELL", "9.924999")])
def test_signed_single_route_separates_outer_transfers(direction, net):
    tx = original(direction)
    event = classify(SIGNATURE, tx, WALLET)
    assert event["trade"]["route_intermediate_evidence_status"] == "UNVERIFIED"
    assert has_external_usdc_transfer(event)
    assert prove(tx, direction, event) == {"currency": "USDC", "instruction_index": 0,
                                         "dex_amount": "10", "other_outflow": "0.075001", "wallet_amount": net}


def test_direct_no_outer_transfer():
    tx = original(extra=0)
    del tx["meta"]["innerInstructions"][0]["instructions"][1:3]
    assert not has_external_usdc_transfer(classify(SIGNATURE, tx, WALLET))
    assert prove(tx) == {"currency": "USDC", "instruction_index": 0, "dex_amount": "10",
                         "other_outflow": "0", "wallet_amount": "10"}


def test_two_separate_outflows_never_increase_the_purchase_cost():
    tx = original()
    outer = tx["transaction"]["message"]["instructions"]
    outer[1:] = [transfer(CASH, OTHER, USDC, 42_001, WALLET), transfer(CASH, OTHER, USDC, 33_000, WALLET)]
    assert prove(tx) == {"currency": "USDC", "instruction_index": 0,
                         "dex_amount": "10", "other_outflow": "0.075001", "wallet_amount": "10.075001"}


@pytest.mark.parametrize("fault", [None, "unclosed", "unbalanced", "wrong_owner"])
def test_transient_wsol_requires_wallet_initialization_closure_and_conservation(fault):
    tx = original()
    meta = tx["meta"]
    for key in ("preTokenBalances", "postTokenBalances"):
        meta[key].pop(2)
        vault = next(row for row in meta[key] if row["mint"] == HOP)
        vault.update(mint=WSOL)
        vault["uiTokenAmount"]["decimals"] = 9
    inner = meta["innerInstructions"][0]["instructions"]
    for ix in inner[1:3]:
        info = ix["parsed"]["info"]
        info["mint"] = WSOL
        info["tokenAmount"]["decimals"] = 9
    if fault == "unbalanced":
        inner[2]["parsed"]["info"]["tokenAmount"]["amount"] = "572299"
    owner = POOL if fault == "wrong_owner" else WALLET
    inner.insert(0, {"programId": LEGACY_TOKEN_PROGRAM, "parsed": {"type": "initializeAccount3",
                     "info": {"account": VIA, "mint": WSOL, "owner": owner}}})
    if fault != "unclosed":
        inner.append({"programId": LEGACY_TOKEN_PROGRAM, "parsed": {"type": "closeAccount",
                      "info": {"account": VIA, "owner": WALLET, "destination": WALLET}}})
    if fault:
        assert prove(tx) is None
    else:
        assert prove(tx)["dex_amount"] == "10"


@pytest.mark.parametrize("error", [
    "spend_existing_hop", "unbalanced_hop", "wrong_owner", "target_mismatch", "missing_payment", "no_signer",
    "other_dex", "unknown_program", "duplicate_group", "changed_authority", "mixed_payment", "duplicate_account",
    "outer_to_route", "wrong_decimals", "unparsed_transfer", "unlinked_destination", "missing_pre", "wrong_mint",
])
def test_fail_closed_for_partial_or_ambiguous_route(error):
    tx = original()
    msg, meta = tx["transaction"]["message"], tx["meta"]
    outer = msg["instructions"]
    inner = meta["innerInstructions"][0]["instructions"]
    if error == "spend_existing_hop":
        for key in ["preTokenBalances", "postTokenBalances"]:
            meta[key][2]["uiTokenAmount"]["amount"] = "600000"
        inner[1], inner[2] = inner[2], inner[1]
    elif error == "unbalanced_hop":
        inner[2]["parsed"]["info"]["tokenAmount"]["amount"] = "572299"
    elif error == "wrong_owner":
        meta["preTokenBalances"][1]["owner"] = POOL
    elif error == "target_mismatch":
        inner[-1]["parsed"]["info"]["tokenAmount"]["amount"] = "4000001"
    elif error == "missing_payment":
        inner.pop(0)
    elif error == "no_signer":
        msg["accountKeys"][0]["signer"] = False
    elif error == "other_dex":
        outer.append(outer[0])
    elif error == "unknown_program":
        outer[0]["programId"] = POOL
        inner.append({"programId": DEX, "parsed": {"type": "swap"}})
    elif error == "duplicate_group":
        meta["innerInstructions"].append({"index": 0, "instructions": []})
    elif error == "changed_authority":
        outer[-1]["parsed"]["info"]["authority"] = POOL
    elif error == "mixed_payment":
        inner.pop(2)
        meta["postTokenBalances"][2]["uiTokenAmount"]["amount"] = "572300"
    elif error == "duplicate_account":
        meta["preTokenBalances"].append(meta["preTokenBalances"][0])
    elif error == "outer_to_route":
        outer[0]["accounts"].append(OTHER)
    elif error == "wrong_decimals":
        inner[1]["parsed"]["info"]["tokenAmount"]["decimals"] = 9
    elif error == "unparsed_transfer":
        inner.append({"programId": LEGACY_TOKEN_PROGRAM, "data": "unparsed"})
    elif error == "unlinked_destination":
        outer[0]["accounts"].remove(POOL_CASH)
    elif error == "missing_pre":
        meta["preTokenBalances"].pop(0)
    elif error == "wrong_mint":
        outer[1]["parsed"]["info"]["mint"] = MINT
    assert prove(tx) is None


def test_original_binding_and_targets_cannot_be_substituted():
    tx = original()
    event = classify(SIGNATURE, tx, WALLET)
    assert prove(tx, event=event)
    for replacement in ({"mint": HOP}, {"signature": _b58(b"y" * 64)}, {"wallet": POOL},
                        {"raw_hash": "2" * 64}, {"slot": 313}, {"block_time": 1796190001}, {"direction": "SELL"}):
        assert prove(tx, event=event, **replacement) is None
    tx["meta"]["fee"] += 1
    assert prove_swap_amounts(tx, event, mint=MINT, signature=SIGNATURE, slot=312, wallet=WALLET,
                              block_time=1796190000, direction="BUY",
                              raw_hash=event["evidence"]["raw_transaction_sha256"]) is None
