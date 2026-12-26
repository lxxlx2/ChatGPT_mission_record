"""Signed mixed swaps must be separated by instruction, never by quote net flow."""
from copy import deepcopy

import pytest

from mission_agent.signals.buy_admission import prove_buy
from mission_agent.signals.classifier import classify, transaction_market_trades
from test_frank_multiple_buys import MINT, UNKNOWN, SIGNATURE, USDC, USDT, WALLET, _purchase


def mixed_tx(mints=(MINT, UNKNOWN), sells=(0,), *, parsed=True, quotes=None):
    tx = _purchase(mints, parsed=parsed, quotes=quotes)
    meta = tx["meta"]
    for ix in sells:
        for account in (2 * ix, 2 * ix + 1):
            pre, post = meta["preTokenBalances"], meta["postTokenBalances"]
            pre[account], post[account] = post[account], pre[account]
        instructions = meta["innerInstructions"][ix]["instructions"]
        instructions.reverse()
        for i, instruction in enumerate(instructions):
            info = instruction["parsed"]["info"]
            info["source"], info["destination"] = info["destination"], info["source"]
            info["authority"] = WALLET if i == 0 else info["source"]
        if parsed:
            tx["transaction"]["message"]["instructions"][ix]["parsed"]["type"] = "sell"
        meta["logMessages"][7 * ix + 1] = "Program log: Instruction: Sell"
    return tx


def _buy(event, mint, index=None):
    return prove_buy(event, wallet=WALLET, signature=SIGNATURE, slot=event["slot"],
                     block_time=event["block_time"], raw_hash=event["evidence"]["raw_transaction_sha256"],
                     mint=mint, leg_index=index)


@pytest.mark.parametrize("sold,parsed", [(0, False), (1, True)])
def test_mixed_legs_preserve_signed_payment_and_only_admit_the_purchase(sold, parsed):
    tx = mixed_tx(sells=[sold], parsed=parsed, quotes=[USDC, USDT])
    tx["meta"]["innerInstructions"].reverse()
    event = classify(SIGNATURE, tx, WALLET)
    assert event["classification"] == "ACTIVE_TRADE"
    assert event["trade"] is None
    from mission_agent.signals.buy_admission import proven_trade_leg
    for index, mint in enumerate((MINT, UNKNOWN)):
        expected = "SELL" if sold == index else "BUY"
        leg = proven_trade_leg(event, mint, index, expected)
        assert leg == event["trade_legs"][index]
        assert leg["quote_legs"] == [{"asset": (USDC, USDT)[index], "decimals": 6,
                                      "raw_delta": ("" if sold == index else "-") + str((12000 + index) * 10**6)}]
        assert int(leg["referenced_post_raw"]) - int(leg["referenced_pre_raw"]) == (
            (-1 if sold == index else 1) * (index + 1) * 10**6)
        if sold == index:
            assert _buy(event, mint, index) is None and _buy(event, mint) is None
        else:
            assert _buy(event, mint, index)["paid"] == str(12000 + index)
            assert _buy(event, mint)["quantity"] == str(index + 1)


def test_reused_quote_account_and_sale_funding_buy_never_allocate_the_net_debit():
    tx = mixed_tx()
    meta = tx["meta"]
    receive, pay = [g["instructions"][idx]["parsed"]["info"] for g, idx
                    in zip(meta["innerInstructions"], (1, 0))]
    pay["source"] = receive["destination"]
    for rows in (meta["preTokenBalances"], meta["postTokenBalances"]):
        del rows[2]
    meta["preTokenBalances"][0]["uiTokenAmount"]["amount"] = "1000000"
    meta["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "0"
    event = classify(SIGNATURE, tx, WALLET)
    assert _buy(event, UNKNOWN, 1)["paid"] == "12001"
    assert event["trade_legs"][0]["quote_amount_raw"] == "12000000000"
    meta["preTokenBalances"][0]["uiTokenAmount"]["amount"] = "999999"
    assert classify(SIGNATURE, tx, WALLET)["classification"] == "UNKNOWN_NEEDS_REVIEW"


def test_two_sales_same_mint_create_one_positive_market_credit():
    event = classify(SIGNATURE, mixed_tx((MINT, UNKNOWN, MINT), (0, 2)), WALLET)
    sell, buy = transaction_market_trades(event)
    assert sell["direction"] == "SELL" and sell["leg_indices"] == [0, 2]
    assert sell["quote_legs"] == [{"asset": USDC, "raw_delta": "24002000000", "decimals": 6}]
    assert sell["token_amount_raw"] == "4000000"
    assert buy["mint"] == UNKNOWN and buy["direction"] == "BUY"


@pytest.mark.parametrize("issue", ["duplicate_group", "missing_payment", "duplicate_payment",
                                   "bad_authority", "duplicate_balance", "same_mint", "wrong_side"])
def test_ambiguous_or_routed_flow_never_produces_net_ledger_trade(issue):
    tx = mixed_tx((MINT, MINT), sells=(1,)) if issue == "same_mint" else mixed_tx()
    groups = tx["meta"]["innerInstructions"]
    if issue == "duplicate_group":
        groups.append(deepcopy(groups[0]))
    if issue == "missing_payment":
        groups[1]["instructions"].pop(0)
    if issue == "duplicate_payment":
        groups[1]["instructions"].append(deepcopy(groups[1]["instructions"][0]))
    if issue == "bad_authority":
        groups[0]["instructions"][0]["parsed"]["info"]["authority"] = USDT
    if issue == "duplicate_balance":
        rows = tx["meta"]["preTokenBalances"]
        rows.append(deepcopy(rows[-1]))
    if issue == "wrong_side":
        tx["transaction"]["message"]["instructions"][1]["parsed"]["type"] = "sell"
    event = classify(SIGNATURE, tx, WALLET)
    assert event["classification"] == "UNKNOWN_NEEDS_REVIEW"
    assert transaction_market_trades(event) == []


@pytest.mark.parametrize("issue", ["direction", "raw", "quote", "before", "index", "ref", "sign"])
def test_relabeling_an_archived_leg_cannot_make_it_admissible(issue):
    event = classify(SIGNATURE, mixed_tx(), WALLET)
    sale, purchase = event["trade_legs"]
    if issue == "direction":
        sale["direction"] = "BUY"
    if issue == "raw":
        purchase["token_amount_raw"] = "3000000"
    if issue == "quote":
        purchase["quote_asset"] = purchase["quote_legs"][0]["asset"] = USDT
    if issue == "before":
        purchase["referenced_pre_raw"] = "1"
    if issue == "index":
        sale["leg_index"] = 1
    if issue == "ref":
        purchase["instruction_evidence"]["payment_transfer"] = "0:1"
    if issue == "sign":
        sale["quote_legs"][0]["raw_delta"] = "-12000000000"
    assert _buy(event, UNKNOWN, 1) is None


def test_first_sell_old_inventory_then_buy_same_mint_is_not_a_routed_residual():
    tx = mixed_tx((MINT, MINT, MINT))
    event = classify(SIGNATURE, tx, WALLET)
    sell, buy = transaction_market_trades(event)
    assert (sell["direction"], sell["leg_index"], sell["token_amount_raw"]) == ("SELL", 0, "1000000")
    assert (buy["direction"], buy["leg_indices"], buy["token_amount_raw"]) == ("BUY", [1, 2], "5000000")
    assert _buy(event, MINT, 0) is None
    assert _buy(event, MINT, 1)["paid"] == "12001"
    assert _buy(event, MINT)["paid"] == "24003"
    assert _buy(event, MINT)["quantity"] == "5"


@pytest.mark.parametrize("case,status", [
    ("sale_before_purchase", "MATCHED_IN"), ("purchase_before_sale", "MATCHED_IN"),
    ("sell_and_reenter", "MATCHED_IN"), ("unlisted_purchase", "UNEXPECTED"),
    ("missing_buy_row", "UNRESOLVED"), ("sales_only", "MATCHED_OUT"),
    ("sale_proof_missing", "UNRESOLVED"),
])
def test_indexed_acceptance_checks_buy_rows_by_leg_and_cannot_hide_them_behind_sales(tmp_path, case, status):
    from hashlib import sha256
    from mission_agent.signals.buy_reconciliation import audit_buys
    from mission_agent.signals.store import Ledger
    from test_frank_multiple_buys import _both_assets, _store, AS_OF

    cfg = tmp_path / "assets.json"
    _both_assets(cfg)
    ledger = Ledger(tmp_path / "ledger.sqlite")
    mints = (MINT, MINT) if case == "sell_and_reenter" else (MINT, UNKNOWN)
    sells = ((0, 1) if case in ("sales_only", "sale_proof_missing") else
             (1,) if case == "purchase_before_sale" else (0,))
    _store(ledger, mixed_tx(mints, sells))
    if case == "missing_buy_row":
        ledger.db.execute("DELETE FROM trades WHERE side='BUY'")
    if case == "sale_proof_missing":
        ledger.db.execute("UPDATE signatures SET body=json_remove(body, '$.trade_legs[1].instruction_evidence')")
    purchase = 1 - sells[0]
    expected = (False if len(sells) == 2 or case == "unlisted_purchase" else
                [{"mint": mints[purchase], "leg_index": purchase}])
    reference = {"person_id": "frank", "wallet": WALLET, "transactions": [
        {"slot": 12, "expected_frank_buy": expected, "expectation_sha256": "a" * 64}]}
    result = {"unexpected_indexed_signatures": [], "rows": [
        {"signature": SIGNATURE, "stages": {"indexed": {"status": "MATCH"}}}]}
    audit = audit_buys(ledger.db, reference, result, cfg, sha256(cfg.read_bytes()).hexdigest(), AS_OF)
    assert audit["counts"][status] == 1
    assert ledger.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0
    ledger.db.close()


def test_signed_gross_trades_survive_a_zero_target_net():
    tx = mixed_tx((MINT, MINT, MINT), sells=(0, 1))
    event = classify(SIGNATURE, tx, WALLET)
    assert _buy(event, MINT, 2)["quantity"] == "3"
    assert _buy(event, MINT)["paid"] == "12002"
    sell, buy = transaction_market_trades(event)
    assert sell["quote_legs"][0]["raw_delta"] == "24001000000"
    assert buy["quote_legs"][0]["raw_delta"] == "-12002000000"
    proof = event["evidence"]["classification_evidence"]
    assert proof["net_opposing_economic_flows"] is False and proof["opposing_economic_flows"] is True
    tx["meta"]["innerInstructions"][2]["instructions"].pop(0)
    assert not classify(SIGNATURE, tx, WALLET).get("trade_legs")


def test_explicit_buy_then_sale_of_separately_owned_tokens_is_not_netted_or_reordered():
    tx = mixed_tx((MINT, MINT), sells=(1,))
    msg = tx["transaction"]["message"]
    msg["instructions"][0]["parsed"]["type"] = "buy"
    event = classify(SIGNATURE, tx, WALLET)
    buy, sale = transaction_market_trades(event)
    assert (buy["direction"], sale["direction"]) == ("BUY", "SELL")
    assert _buy(event, MINT)["quantity"] == "1"
    assert _buy(event, MINT, 1) is None

    # Now fund the sale from the just-bought account. Even with a spare
    # opening balance, a sale from the same account can be routed inventory.
    meta = tx["meta"]
    bought = meta["innerInstructions"][0]["instructions"][1]["parsed"]["info"]["destination"]
    meta["innerInstructions"][1]["instructions"][0]["parsed"]["info"]["source"] = bought
    meta["preTokenBalances"][1]["uiTokenAmount"]["amount"] = "2000000"
    meta["preTokenBalances"].pop()
    meta["postTokenBalances"].pop()
    assert not classify(SIGNATURE, tx, WALLET).get("trade_legs")


@pytest.mark.parametrize("sale", [(1,), (0, 2)])
def test_multiple_reversals_are_not_rearranged_to_form_a_model_signal(sale):
    tx = mixed_tx((MINT, MINT, MINT), sells=sale)
    for index, ix in enumerate(tx["transaction"]["message"]["instructions"]):
        ix["parsed"]["type"] = "sell" if index in sale else "buy"
    event = classify(SIGNATURE, tx, WALLET)
    assert not event.get("trade_legs") and not event.get("trade")
    assert transaction_market_trades(event) == []
    archived = {"trade_legs": [{"mint": MINT, "direction": "SELL" if idx in sale else "BUY"}
                               for idx in range(3)]}
    assert transaction_market_trades(archived) == []


def test_temporary_wrapped_sol_proceeds_bind_to_wallet_closure_and_both_directions():
    from test_frank_multiple_buys import TOKEN, WSOL

    tx = mixed_tx(quotes=(WSOL, WSOL))
    msg, meta = tx["transaction"]["message"], tx["meta"]
    setup, cleanup = [], []
    for index, group in enumerate(meta["innerInstructions"]):
        payment = group["instructions"][1 - index]["parsed"]["info"]
        account = payment["destination" if index == 0 else "source"]
        payment["tokenAmount"]["decimals"] = 9
        group["index"] += 2
        setup.append({"programId": TOKEN, "parsed": {"type": "initializeAccount3", "info": {
            "mint": WSOL, "account": account, "owner": WALLET}}})
        cleanup.append({"programId": TOKEN, "parsed": {"type": "closeAccount", "info": {
            "account": account, "owner": WALLET, "destination": WALLET}}})
    msg["instructions"] = setup + msg["instructions"] + cleanup
    for field in ("preTokenBalances", "postTokenBalances"):
        meta[field] = [row for row in meta[field] if row["mint"] != WSOL]
    meta["logMessages"] = []
    event = classify(SIGNATURE, tx, WALLET)
    assert event["trade_legs"][0]["quote_legs"] == [
        {"asset": "SOL", "raw_delta": "12000000000", "decimals": 9}]
    assert _buy(event, UNKNOWN, 3)["paid"] == "12.001"
    cleanup[0]["parsed"]["info"]["destination"] = UNKNOWN
    assert not classify(SIGNATURE, tx, WALLET).get("trade_legs")
