"""Read-only historical sales. All keys, transaction amounts and ledger data are synthetic."""
import gzip
import json

import pytest

from mission_agent.meme.fomo_crosschain import SOL_ROUTERS
from mission_agent.meme.holder_ranks import LEGACY_TOKEN_PROGRAM, _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.classifier import classify
from mission_agent.signals.policy import USDC
from mission_agent.signals.store import Ledger
from test_frank_swap_amounts import (
    CASH, DEX, HOP, INTERMEDIATE, MINT, OUTPUT, POOL, POOL_CASH, OTHER,
    SIGNATURE, VAULT, VIA, WALLET, original, transfer,
)


def sale(prefix="DF1ow"):
    tx = original("SELL")
    router = next(k for k in SOL_ROUTERS if k.startswith(prefix))
    meta, msg = tx["meta"], tx["transaction"]["message"]
    for name in (router, POOL):
        msg["accountKeys"].append({"pubkey": name, "signer": False})
        for side in ("preBalances", "postBalances"):
            meta[side].append(0)
    outer = msg["instructions"][0]
    accounts = outer["accounts"] + [DEX, POOL, LEGACY_TOKEN_PROGRAM]
    outer.update(programId=router, accounts=accounts)
    inner = meta["innerInstructions"][0]["instructions"]
    for ix in inner:
        ix["stackHeight"] = 3
    call = dict(programId=DEX, stackHeight=2, accounts=accounts.copy())
    inner[:] = [call, *inner[:2], dict(call), *inner[2:]]
    return tx


def check(tx, mint=MINT):
    from mission_agent.mission_control.frank_route_sale import prove_route_sale
    return prove_route_sale(tx, classify(SIGNATURE, tx, WALLET), mint=mint)


def test_archived_unknown_sale_only_in_matching_timeline(tmp_path):
    tx = sale()
    event = classify(SIGNATURE, tx, WALLET)
    ledger = Ledger(tmp_path/"events.sqlite")
    legacy = dict(event, classification="UNKNOWN_NEEDS_REVIEW", trade=None,
                  classification_reason="AMBIGUOUS_USER_EXCHANGE_ASSETS")
    assert ledger.put("frank", legacy, event["evidence"]["raw_transaction_sha256"], "unused")
    path = tmp_path/(SIGNATURE + ".json.gz")
    path.write_bytes(gzip.compress(json.dumps(tx).encode()))
    cfg = tmp_path/"cfg.json"
    cfg.write_text(json.dumps({"version": 1, "records": []}))

    def read(scope="pending", **kwargs):
        return read_buys(tmp_path/"events.sqlite", cfg, scope=scope, days="all", as_of=tx["blockTime"]+1,
                         archive_root=tmp_path, **kwargs)["rows"]

    assert not read() and not read(mint=HOP, timeline=True) and not read("verified", mint=MINT, timeline=True)
    item, = read(mint=MINT, timeline=True)
    assert (item["direction"], item["quantity"], item["received"], item["currency"]) == ("SELL", "4", "10", "USDC")
    assert "spent_usd" not in item and "paid" not in item
    assert item["swap_amounts"] == dict(instruction_index=0, currency="USDC", dex_amount="10",
                                        other_outflow="0.075001", wallet_amount="9.924999")
    assert ledger.db.execute("SELECT count(*) FROM trades").fetchone()[0] == 0
    tx["slot"] += 1
    path.write_bytes(gzip.compress(json.dumps(tx).encode()))
    assert not read(mint=MINT, timeline=True)


def test_split_input_same_mint_aggregates_and_keeps_two_other_debits():
    tx = sale("JUP6")
    meta, msg = tx["meta"], tx["transaction"]["message"]
    inner = meta["innerInstructions"][0]["instructions"]
    inner[1]["parsed"]["info"]["tokenAmount"]["amount"] = "3000000"
    inner[2]["parsed"]["info"]["tokenAmount"]["amount"] = "500000"
    inner[3:3] = [dict(inner[0]), dict(transfer(OUTPUT, VAULT, MINT, 1_000_000, WALLET), stackHeight=3),
                  dict(transfer(INTERMEDIATE, VIA, HOP, 72_300, POOL), stackHeight=3)]
    msg["instructions"][0]["accounts"].append(OTHER)
    inner.append(dict(transfer(CASH, OTHER, USDC, 25_000, WALLET), stackHeight=2))
    msg["instructions"][1]["parsed"]["info"]["tokenAmount"]["amount"] = "50001"
    # Outer recipient must be separate from the router.
    outside = _b58(b"q"*32)
    msg["instructions"][1]["parsed"]["info"]["destination"] = outside
    msg["accountKeys"].append({"pubkey": outside, "signer": False})
    for side in ("pre", "post"):
        meta[side+"Balances"].append(0)
        rows = meta[side+"TokenBalances"]
        rows.append(dict(rows[-1], accountIndex=len(msg["accountKeys"])-1,
                         uiTokenAmount={"decimals": 6, "amount": "50001" if side == "post" else "0"}))
    meta["postTokenBalances"][6]["uiTokenAmount"]["amount"] = "25000"
    item = check(tx)
    assert item["quantity"] == "4" and item["received"] == "9.975"
    assert item["swap_amounts"] == dict(instruction_index=0, currency="USDC", dex_amount="9.975",
                                        other_outflow="0.050001", wallet_amount="9.924999",
                                        route_inflow="10", route_outflow="0.025")


@pytest.mark.parametrize("fault", ["authority", "router", "program", "child", "incomplete", "inventory",
                                   "wrong_account", "plain", "mixed", "duplicate", "inconsistent", "signer"])
def test_unproven_sales_are_not_published(fault):
    tx = sale()
    meta, msg = tx["meta"], tx["transaction"]["message"]
    inner = meta["innerInstructions"][0]["instructions"]
    if fault == "authority":
        inner[1]["parsed"]["info"]["authority"] = POOL
    elif fault == "router":
        msg["instructions"][0]["programId"] = POOL
    elif fault == "program":
        inner[0]["programId"] = POOL
    elif fault == "child":
        inner[0]["accounts"].remove(OUTPUT)
    elif fault == "incomplete":
        inner.pop(5)
    elif fault == "inventory":
        inner[:3], inner[3:] = inner[3:], inner[:3]
    elif fault == "wrong_account":
        inner[5]["parsed"]["info"]["destination"] = OTHER
    elif fault == "plain":
        inner[:] = [dict(inner[1], stackHeight=2), dict(inner[5], stackHeight=2)]
    elif fault == "mixed":
        inner.extend([dict(inner[0]), dict(transfer(CASH, POOL_CASH, USDC, 50, WALLET), stackHeight=3),
                      dict(transfer(VAULT, OUTPUT, MINT, 50, POOL), stackHeight=3)])
        for index, diff in ((0, 50), (1, -50), (3, -50), (4, 50)):
            units = meta["postTokenBalances"][index]["uiTokenAmount"]
            units["amount"] = str(int(units["amount"]) + diff)
    elif fault == "duplicate":
        meta["innerInstructions"].append({"index": 0, "instructions": []})
    elif fault == "inconsistent":
        meta["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "25000000"
    elif fault == "signer":
        msg["accountKeys"][0]["signer"] = False
    assert check(tx) is None


def custody():
    tx = sale("proVF4")
    meta, msg = tx["meta"], tx["transaction"]["message"]
    actor, holding, settlement = [_b58(bytes([i])*32) for i in range(78, 81)]
    accounts = msg["instructions"][0]["accounts"]
    for key in (actor, holding, settlement):
        msg["accountKeys"].append({"pubkey": key, "signer": False})
        accounts.append(key)
        for side in ("pre", "post"):
            meta[side+"Balances"].append(0)
            rows = meta[side+"TokenBalances"]
            if key != actor:
                rows.append(dict(rows[0 if key == holding else 1], accountIndex=len(msg["accountKeys"])-1,
                                 owner=actor, uiTokenAmount={"decimals": 6, "amount": "0"}))
    inner = meta["innerInstructions"][0]["instructions"]
    inner[:] = [
        dict(transfer(OUTPUT, holding, MINT, 4_000_000, WALLET), stackHeight=2),
        dict(programId=DEX, stackHeight=2, accounts=accounts.copy()),
        dict(transfer(holding, VAULT, MINT, 4_000_000, actor), stackHeight=3),
        dict(transfer(POOL_CASH, settlement, USDC, 10_000_000, POOL), stackHeight=3),
        dict(transfer(settlement, CASH, USDC, 10_000_000, actor), stackHeight=2),
    ]
    return tx


@pytest.mark.parametrize("fault", [None, "unsettled", "swap_authority", "pool", "credit_first", "no_pool"])
def test_router_custody_must_move_through_proven_pool_and_return_to_signer(fault):
    tx = custody()
    inner = tx["meta"]["innerInstructions"][0]["instructions"]
    if fault == "unsettled":
        inner[-1]["parsed"]["info"]["tokenAmount"]["amount"] = "9999999"
    elif fault == "swap_authority":
        inner[2]["parsed"]["info"]["authority"] = WALLET
    elif fault == "pool":
        inner[1]["programId"] = POOL
    elif fault == "credit_first":
        inner.insert(1, inner.pop())
    elif fault == "no_pool":
        del inner[1:4]
    if fault:
        assert check(tx) is None
    else:
        item = check(tx)
        assert (item["received"], item["quantity"], item["swap_amounts"]["wallet_amount"]) == (
            "10", "4", "9.924999")


@pytest.mark.parametrize("fault", [None, "diverted", "unbalanced", "existing_funds", "missing_close"])
def test_existing_wrapped_sol_returns_to_signer_but_cannot_fund_a_sale(fault):
    from mission_agent.frank.parser import WSOL
    from mission_agent.signals.route_buy import SYSTEM

    tx = sale("JUP6")
    meta, msg = tx["meta"], tx["transaction"]["message"]
    outer = msg["instructions"]
    # A sponsor pays the transaction fee and receives the rent deposit.
    payer = _b58(b"p"*32)
    msg["accountKeys"].insert(0, {"pubkey": payer, "signer": True})
    meta["preBalances"].insert(0, 5000)
    meta["postBalances"].insert(0, 10000)
    meta["postBalances"][1] = 10090 if fault != "unbalanced" else 10089
    meta["preBalances"][4], meta["postBalances"][4] = 10090, 0
    for side in ("preTokenBalances", "postTokenBalances"):
        for row in meta[side]:
            row["accountIndex"] += 1
            if row["mint"] == HOP:
                row["mint"] = WSOL
                row["uiTokenAmount"]["decimals"] = 9
    meta["preTokenBalances"][2]["uiTokenAmount"]["amount"] = "90"
    meta["postTokenBalances"].pop(2)
    inner = meta["innerInstructions"][0]["instructions"]
    for ix in (inner[2], inner[4]):
        info = ix["parsed"]["info"]
        info["mint"] = WSOL
        info["tokenAmount"]["decimals"] = 9
    if fault == "existing_funds":
        inner[4]["parsed"]["info"]["tokenAmount"]["amount"] = "572301"
        meta["postTokenBalances"][4]["uiTokenAmount"]["amount"] = "1000001"
        meta["postBalances"][1] -= 1
    if fault != "missing_close":
        outer.append(dict(programId=LEGACY_TOKEN_PROGRAM, parsed=dict(type="closeAccount", info=dict(
            account=VIA, owner=WALLET, destination=POOL if fault == "diverted" else WALLET))))
    outer.append(dict(programId=SYSTEM, parsed=dict(type="transfer", info=dict(
        source=WALLET, destination=payer, lamports=10000))))
    if fault:
        assert check(tx) is None
    else:
        assert check(tx)["received"] == "10"


def test_sale_pages_pin_originals_at_the_same_second_and_exclude_indexed_duplicates(tmp_path):
    database, cfg = tmp_path/"fixture.sqlite", tmp_path/"cfg.json"
    ledger = Ledger(database)
    cfg.write_text(json.dumps({"version": 1, "records": [
        {"chain": "solana", "mint": MINT, "name": "Test", "source": "offline",
         "status": "VERIFIED_MEME", "observed_at": 1796190000}
    ]}))

    def add(n, *, indexed=False):
        tx = original("SELL") if indexed else sale()
        signature = _b58(bytes([n])*64)
        tx["transaction"]["signatures"][0] = signature
        parsed = classify(signature, tx, WALLET)
        if not indexed:
            parsed.update(classification="UNKNOWN_NEEDS_REVIEW", trade=None,
                          classification_reason="AMBIGUOUS_USER_EXCHANGE_ASSETS")
        else:
            assert parsed["trade"]["direction"] == "SELL"
        assert ledger.put("frank", parsed, parsed["evidence"]["raw_transaction_sha256"], "unused")
        (tmp_path/(signature+".json.gz")).write_bytes(gzip.compress(json.dumps(tx).encode()))
        return signature

    def page(cursor=None):
        return read_buys(database, cfg, scope="verified", days="all", mint=MINT, timeline=True,
                         as_of=1796190001, archive_root=tmp_path, cursor=cursor)

    expected = {add(i, indexed=i == 1) for i in range(1, 32)}
    first = page()
    assert len(first["rows"]) == 30 and first["next_cursor"]
    add(32)
    last = page(first["next_cursor"])
    assert len(last["rows"]) == 1 and last["next_cursor"] is None
    rows = first["rows"] + last["rows"]
    assert all(r["direction"] == "SELL" for r in rows)
    assert {r["signature"] for r in rows} == expected


def test_unknown_nested_program_cannot_supply_the_receipt():
    tx = sale()
    inner = tx["meta"]["innerInstructions"][0]["instructions"]
    inner.insert(-1, dict(inner[3], programId=POOL, stackHeight=3))
    inner[-1]["stackHeight"] = 4
    assert check(tx) is None


def test_legacy_pump_proceeds_require_matching_mint_seller_amount_and_event():
    from mission_agent.frank.parser import WSOL
    from mission_agent.meme.history_classification import PUMP_SELL_V3, PUMP_TRADE_EVENT
    from mission_agent.meme.holder_ranks import b58decode32, find_program_address
    from mission_agent.meme.launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
    from mission_agent.mission_control.frank_route_sale import _pump_output

    accounts = [POOL, MINT, WSOL, LEGACY_TOKEN_PROGRAM, LEGACY_TOKEN_PROGRAM,
                pump_bonding_curve_address(MINT)[0], VAULT, VIA, WALLET, OUTPUT]
    call = dict(accounts=accounts, data=_b58(PUMP_SELL_V3 + (100).to_bytes(8, "little") + bytes(8)))
    event = dict(programId=PUMP_PROGRAM, stackHeight=3,
                 accounts=[find_program_address([b"__event_authority"], PUMP_PROGRAM)[0]])
    data = bytearray(399)
    data[:16] = PUMP_TRADE_EVENT
    data[16:48] = b58decode32(MINT)
    data[65:97] = b58decode32(WALLET)
    data[266:274] = b"\x04\0\0\0sell"
    for index, value in ((48, 500), (56, 100), (177, 10), (225, 5), (343, 500)):
        data[index:index+8] = value.to_bytes(8, "little")

    def proceeds(encoded):
        return _pump_output(call, dict(event, data=_b58(encoded)), MINT, WALLET, OUTPUT, VAULT, 100)

    assert proceeds(bytes(data)) == 485
    for offset in (0, 16, 48, 56, 64, 65, 270, 343):
        changed = data.copy()
        changed[offset] ^= 1
        with pytest.raises(ValueError):
            proceeds(bytes(changed))
