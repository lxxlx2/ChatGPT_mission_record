"""Independent DEX amount vs whole-signature wallet movement, synthetic originals only."""
import hashlib
import json

import pytest

from mission_agent.frank.parser import DEX_PROGRAMS, WSOL
from mission_agent.meme.holder_ranks import LEGACY_TOKEN_PROGRAM, _b58
from mission_agent.mission_control.frank_swap_amounts import has_external_usdc_transfer, prove_swap_amounts
from mission_agent.signals.classifier import USDT, classify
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


@pytest.mark.parametrize("direction", ["BUY", "SELL"])
@pytest.mark.parametrize("asset,symbol,dp", [(USDC, "USDC", 6), (WSOL, "SOL", 9),
                                            (USDT, "USDT", 6)])
@pytest.mark.parametrize("outer", [0, 75001])
def test_internal_round_trip_separate_from_outer_transfers(direction, asset, symbol, dp, outer):
    # Add two opposite movements while keeping the net settlement unchanged.
    tx = original(direction, extra=outer)
    meta = tx["meta"]
    inner = meta["innerInstructions"][0]["instructions"]
    inner.extend([transfer(CASH, POOL_CASH, USDC, 21001, WALLET),
                  transfer(POOL_CASH, CASH, USDC, 21001, POOL)])
    for side in ("preTokenBalances", "postTokenBalances"):
        for row in meta[side]:
            if row["mint"] == USDC:
                row["mint"] = asset
                row["uiTokenAmount"]["decimals"] = dp
    for ix in inner + tx["transaction"]["message"]["instructions"][1:]:
        info = ix["parsed"]["info"]
        if info["mint"] == USDC:
            info["mint"] = asset
            info["tokenAmount"]["decimals"] = dp
    amounts = prove(tx, direction)
    assert amounts and amounts["currency"] == symbol
    small, large = ("0.021001", "10.021001") if dp == 6 else ("0.000021001", "0.010021001")
    assert (amounts["route_inflow"], amounts["route_outflow"]) == (
        (large, small) if direction == "SELL" else (small, large))
    assert amounts["dex_amount"] == ("10" if dp == 6 else "0.01")
    assert amounts["other_outflow"] == (("0.075001" if dp == 6 else "0.000075001") if outer else "0")
    inner[-1]["parsed"]["info"]["tokenAmount"]["amount"] = "21000"
    assert prove(tx, direction) is None


@pytest.mark.parametrize("fault", [None, "legacy", "inventory", "vault", "unrelated", "debit", "wrong_quote"])
def test_checked_intermediate_with_two_reconciled_net_credits(fault):
    """The quote has two directions. A Token-2022 hop receives net of withholding."""
    from mission_agent.meme.holder_ranks import TOKEN_2022_PROGRAM
    tx = original("SELL", extra=0)
    meta, msg = tx["meta"], tx["transaction"]["message"]
    program = LEGACY_TOKEN_PROGRAM if fault == "legacy" else TOKEN_2022_PROGRAM
    second = _b58(b"y"*32)
    msg["accountKeys"].append(dict(pubkey=second, signer=False))
    msg["instructions"][0]["accounts"].extend([second, OTHER])
    inner = meta["innerInstructions"][0]["instructions"]
    inner[1:3] = [transfer(INTERMEDIATE, VIA, HOP, 600_000, POOL),
                  transfer(VIA, second, HOP, 588_000, WALLET)]
    for ix in inner[1:3]:
        ix["programId"] = program
    inner.append(transfer(CASH, OTHER, USDC, 200, WALLET))
    for key in ("pre", "post"):
        meta[key+"Balances"].append(0)
        rows = meta[key+"TokenBalances"]
        rows[2]["programId"] = rows[5]["programId"] = program
        rows.append(dict(rows[5], accountIndex=len(msg["accountKeys"])-1,
                         uiTokenAmount=dict(decimals=6, amount="0" if key == "pre" else "576240")))
    after = meta["postTokenBalances"]
    after[1]["uiTokenAmount"]["amount"] = "24999800"
    after[5]["uiTokenAmount"]["amount"] = "400000"
    after[6]["uiTokenAmount"]["amount"] = "200"
    if fault == "inventory":
        after[2]["uiTokenAmount"]["amount"] = "1"
    elif fault == "vault":
        after[7]["uiTokenAmount"]["amount"] = "576241"
    elif fault == "unrelated":
        after[5]["uiTokenAmount"]["amount"] = "399999"
    elif fault == "debit":
        inner[1], inner[2] = inner[2], inner[1]
    elif fault == "wrong_quote":
        after[1]["uiTokenAmount"]["amount"] = "24999799"
    amounts = prove(tx, "SELL")
    if fault:
        assert amounts is None
    else:
        assert amounts == dict(currency="USDC", instruction_index=0, dex_amount="9.9998",
                               route_inflow="10", route_outflow="0.0002", other_outflow="0", wallet_amount="9.9998")


def _jupiter_setup_sale(count):
    from mission_agent.meme.fomo_crosschain import SOL_ROUTERS
    from mission_agent.meme.historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
    from mission_agent.signals.route_buy import SYSTEM

    tx = original("SELL")
    msg, meta = tx["transaction"]["message"], tx["meta"]
    router = next(p for p in SOL_ROUTERS if p.startswith("JUP6"))
    payer = _b58(b"p" * 32)
    # The fee payer and monitored signer can differ.
    msg["accountKeys"].insert(0, dict(pubkey=payer, signer=True))
    tx["transaction"]["signatures"].append(_b58(b"g" * 64))
    for name in (MINT, USDC, SYSTEM, ASSOCIATED_TOKEN_PROGRAM, router):
        if not any(k["pubkey"] == name for k in msg["accountKeys"]):
            msg["accountKeys"].append(dict(pubkey=name, signer=False))
    for side in ("pre", "post"):
        for row in meta[side+"TokenBalances"]:
            row["accountIndex"] += 1
        meta[side+"Balances"] = [10_000] * len(msg["accountKeys"])
    meta["postBalances"][0] -= meta["fee"]
    route = msg["instructions"][0]
    route["programId"] = router
    setup = []
    for key, mint in ((CASH, USDC), (OUTPUT, MINT))[:count]:
        setup.append(dict(programId=router, data="ExB52vNjYms",
                          accounts=[payer, key, WALLET, mint, ASSOCIATED_TOKEN_PROGRAM,
                                    SYSTEM, LEGACY_TOKEN_PROGRAM, payer]))
    msg["instructions"][:0] = setup
    meta["innerInstructions"][0]["index"] = count
    raw = json.dumps(tx)
    for key, mint in ((CASH, USDC), (OUTPUT, MINT)):
        raw = raw.replace(key, canonical_token_account(WALLET, mint, LEGACY_TOKEN_PROGRAM))
    return json.loads(raw)


@pytest.mark.parametrize("fault", [None, "several", "data", "authority", "payer", "tail", "program", "mint",
                                   "token", "system", "cpi", "post", "owner_changed", "missing_before"])
def test_jupiter_setup_is_not_a_second_trade_only_with_bound_existing_ata(fault):
    count = 2 if fault == "several" else 1
    tx = _jupiter_setup_sale(count)
    msg, meta = tx["transaction"]["message"], tx["meta"]
    setup = msg["instructions"][0]
    if fault == "data":
        setup["data"] += "a"
    elif fault == "authority":
        setup["accounts"][2] = POOL
    elif fault == "payer":
        setup["accounts"][0] = setup["accounts"][-1] = WALLET
    elif fault == "tail":
        setup["accounts"][-1] = WALLET
    elif fault == "program":
        setup["accounts"][4] = LEGACY_TOKEN_PROGRAM
    elif fault == "mint":
        setup["accounts"][3] = MINT
    elif fault == "token":
        setup["accounts"][6] = setup["accounts"][4]
    elif fault == "system":
        setup["accounts"][5] = LEGACY_TOKEN_PROGRAM
    elif fault == "cpi":
        meta["innerInstructions"].insert(0, dict(index=0, instructions=[
            dict(programId=LEGACY_TOKEN_PROGRAM, parsed={"type": "getAccountDataSize"})]))
    elif fault == "post":
        msg["instructions"][:2] = msg["instructions"][1::-1]
        meta["innerInstructions"][0]["index"] = 0
    elif fault == "owner_changed":
        meta["postTokenBalances"][1]["owner"] = POOL
    elif fault == "missing_before":
        meta["preTokenBalances"].pop(1)
    amounts = prove(tx, "SELL")
    if fault not in (None, "several"):
        assert amounts is None
    else:
        assert amounts == dict(currency="USDC", instruction_index=count, dex_amount="10",
                               wallet_amount="9.924999", other_outflow="0.075001")


@pytest.mark.parametrize("fault", [None, "authority", "mint", "precision", "nonzero"])
def test_zero_checked_quote_debit_still_requires_full_evidence(fault):
    tx = original("SELL")
    zero = transfer(CASH, OTHER, USDC, 0, WALLET)
    tx["transaction"]["message"]["instructions"].append(zero)
    info = zero["parsed"]["info"]
    if fault == "authority":
        info["authority"] = POOL
    elif fault == "mint":
        info["mint"] = USDT
    elif fault == "precision":
        info["tokenAmount"]["decimals"] = 9
    elif fault == "nonzero":
        info["tokenAmount"]["amount"] = "1"
    amounts = prove(tx, "SELL")
    if fault:
        assert amounts is None
    else:
        assert amounts == dict(currency="USDC", instruction_index=0, dex_amount="10",
                               wallet_amount="9.924999", other_outflow="0.075001")


@pytest.mark.parametrize("fault", [
    None, "wallet", "mint", "outside", "missing", "reserve", "negative", "zero",
    "value", "reverse", "wallet_funds", "wrong_authority", "no_debit",
])
def test_non_wallet_wsol_sync_is_bound_to_route_and_native_reserve(fault):
    from mission_agent.signals.route_buy import SYSTEM

    tx = original("SELL", extra=0)
    msg, meta = tx["transaction"]["message"], tx["meta"]
    account, downstream = _b58(b"w" * 32), _b58(b"d" * 32)
    index = len(msg["accountKeys"])
    added = [account, downstream, POOL, RECIPIENT, SYSTEM]
    msg["accountKeys"].extend(dict(pubkey=key, signer=False) for key in added)
    msg["instructions"][0]["accounts"].extend(added[1:] if fault == "outside" else added)
    wrap = dict(programId=SYSTEM, stackHeight=2, parsed=dict(type="transfer", info={
        "source": WALLET if fault == "wallet_funds" else POOL,
        "destination": account, "lamports": 50_000}))
    sync = dict(programId=LEGACY_TOKEN_PROGRAM, stackHeight=2,
                parsed=dict(type="syncNative", info={"account": account}))
    debit = dict(programId=LEGACY_TOKEN_PROGRAM, stackHeight=3, parsed=dict(type="transfer", info={
        "source": account, "destination": downstream,
        "amount": "49999" if fault == "value" else "50000",
        "authority": RECIPIENT if fault == "wrong_authority" else POOL}))
    steps = [sync, wrap] if fault == "reverse" else [wrap, sync]
    if fault != "no_debit":
        steps += [dict(programId=DEX, stackHeight=2, accounts=[account, downstream, POOL]), debit]
    meta["innerInstructions"][0]["instructions"][1:1] = steps
    reserve = {"negative": -1, "zero": 0}.get(fault, 2_039_280)
    for side in ("pre", "post"):
        vault = 1_000_000 + (50_000 if side == "post" else 0)
        meta[side+"Balances"].extend([
            700_000 + reserve + int(fault == "reserve" and side == "post"),
            vault + 2_039_280, 800_000, 0, 0])
        meta[side+"TokenBalances"].append(dict(
            accountIndex=index+1, owner=RECIPIENT, mint=WSOL, programId=LEGACY_TOKEN_PROGRAM,
            uiTokenAmount={"decimals": 9, "amount": str(vault)}))
        if fault == "missing" and side == "pre":
            continue
        meta[side+"TokenBalances"].append(dict(
            accountIndex=index, owner=WALLET if fault == "wallet" else POOL,
            mint=HOP if fault == "mint" else WSOL, programId=LEGACY_TOKEN_PROGRAM,
            uiTokenAmount={"decimals": 9, "amount": "700000"}))
    amounts = prove(tx, "SELL")
    if fault:
        assert amounts is None
    else:
        assert amounts == dict(currency="USDC", instruction_index=0, dex_amount="10",
                               wallet_amount="10", other_outflow="0")
