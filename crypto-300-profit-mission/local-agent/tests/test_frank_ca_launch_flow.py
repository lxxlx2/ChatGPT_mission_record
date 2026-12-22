from collections import OrderedDict
import hashlib
import json

import pytest

from mission_agent.meme import launch_flow
from mission_agent.meme.cluster import CA_BLOCK_SIGNATURE_OPTIONS, RPCJobBudgetExceeded, SolanaReadOnlyRPC
from mission_agent.meme.historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
from mission_agent.meme.holder_ranks import _b58, find_program_address, on_ed25519_curve
from mission_agent.meme.launch_flow import collect_launch_flow
from mission_agent.meme.launch_identity import PUMP_PROGRAM, pump_bonding_curve_address


MINT = "fixture-mint"
CURVE = "fixture-bonding-curve"
DEV = "fixture-creator"
LAUNCH = {"pump": {"status": "VERIFIED_CHAIN_STATE", "bonding_curve": CURVE, "creator": DEV}}
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"


def discriminator(name):
    payload = hashlib.sha256(f"global:{name}".encode()).digest()[:8] + bytes(range(7))
    number = int.from_bytes(payload, "big")
    result = []
    while number:
        number, digit = divmod(number, 58)
        result.append(launch_flow.BASE58[digit])
    return "".join(reversed(result))


def transaction(sig, slot, action=None, owner=DEV, amount=100, *, cpi=False, vendor="source"):
    names = [owner, CURVE, MINT, "ata-" + owner, "ata-curve", PUMP_PROGRAM]
    instructions, inner, balances = [], [], []
    if action is not None:
        instructions.append({"programId": PUMP_PROGRAM, "accounts": names[:-1], "data": discriminator(action)})
    else:
        instructions.append({"programId": "11111111111111111111111111111111"})
    if action not in {None, "create", "create_v2"}:
        source, destination = names[4], names[3]
        if action == "sell":
            source, destination = destination, source
        transfer = {"programId": TOKEN_PROGRAM, "parsed": {"type": "transferChecked", "info": {
            "source": source, "destination": destination, "mint": MINT, "tokenAmount": {"amount": str(amount)},
        }}}
        if cpi:
            instructions[0]["stackHeight"] = 2
            transfer["stackHeight"] = 3
            inner.append({"index": 0, "instructions": [instructions[0], transfer]})
            instructions = [{"programId": vendor}]
        else:
            inner.append({"index": 0, "instructions": [transfer]})
        balances = [{"accountIndex": 3, "mint": MINT, "owner": owner},
                    {"accountIndex": 4, "mint": MINT, "owner": CURVE}]
    meta = {"err": None, "innerInstructions": inner,
            "preTokenBalances": balances, "postTokenBalances": balances}
    return {"slot": slot, "transaction": {"signatures": [sig], "message": {
        "accountKeys": [{"pubkey": name, "signer": name == owner} for name in names],
        "instructions": instructions,
    }}, "meta": meta}


class Replay:
    def __init__(self, txs, pages=None, block=None, *, curve=CURVE):
        self.txs = txs
        self.curve = curve
        self.block = block
        self.block_reads = []
        self.pages = iter(pages) if pages is not None else None
        self.rows = [{"signature": sig, "slot": tx["slot"], "err": tx["meta"].get("err")}
                     for sig, tx in reversed(list(txs.items()))]
        self.pages_read = []
        self.tx_reads = []

    def call(self, method, params, ttl):
        if method == "getSignaturesForAddress":
            curve, options = params
            assert curve == self.curve and options["commitment"] == "finalized"
            after = options.get("before")
            self.pages_read.append(after)
            if self.pages is not None:
                return next(self.pages)
            start = next(i + 1 for i, row in enumerate(self.rows) if row["signature"] == after) if after else 0
            return self.rows[start:start + options["limit"]]
        if method == "getBlock":
            self.block_reads.append(params)
            assert params[1] == CA_BLOCK_SIGNATURE_OPTIONS
            if isinstance(self.block, Exception):
                raise self.block
            return self.block
        assert method == "getTransaction"
        self.tx_reads.append(params[0])
        return self.txs[params[0]]


def fixture(rows):
    return OrderedDict((sig, transaction(sig, slot, action, owner, amount))
                       for sig, slot, action, owner, amount in rows)


V3_MINT, V3_WALLET, V3_USER_TOKEN = (_b58(bytes([i]) * 32) for i in (1, 2, 3))
V3_CURVE, _ = pump_bonding_curve_address(V3_MINT)
V3_VAULT = canonical_token_account(V3_CURVE, V3_MINT, TOKEN_PROGRAM)
V3_QUOTE = "So11111111111111111111111111111111111111112"
SYSTEM_PROGRAM = "11111111111111111111111111111111"


def v3_transaction(name, *, tail=b"", nested=False, create=False):
    accounts = [_b58(bytes([i]) * 32) for i in range(4, 21)]
    for index, key in {1: V3_MINT, 2: V3_QUOTE, 3: TOKEN_PROGRAM, 4: TOKEN_PROGRAM, 5: V3_CURVE,
                       6: V3_VAULT, 8: V3_WALLET, 9: V3_USER_TOKEN, 14: SYSTEM_PROGRAM,
                       16: PUMP_PROGRAM}.items():
        accounts[index] = key
    names = list(dict.fromkeys(accounts))
    first, second = (200, 35) if name == "buy_exact_quote_in_v3" else (50, 200)
    data = hashlib.sha256(f"global:{name}".encode()).digest()[:8]
    data += first.to_bytes(8, "little") + second.to_bytes(8, "little") + tail
    pump = {"programId": PUMP_PROGRAM, "accounts": accounts, "data": _b58(data), "stackHeight": 2 if nested else 1}
    source, dest, authority = (V3_USER_TOKEN, V3_VAULT, V3_WALLET) if name == "sell_v3" else (
        V3_VAULT, V3_USER_TOKEN, V3_CURVE)
    transfer = {"programId": TOKEN_PROGRAM, "stackHeight": 3 if nested else 2, "parsed": {
        "type": "transferChecked", "info": {"source": source, "destination": dest, "authority": authority,
                                            "mint": V3_MINT, "tokenAmount": {"amount": "50", "decimals": 6}},
    }}
    instructions = [{"programId": SYSTEM_PROGRAM, "stackHeight": 1}] if nested else [pump]
    children = [pump, transfer] if nested else [transfer]
    if create:
        instructions.insert(0, {"programId": PUMP_PROGRAM, "accounts": [V3_MINT, V3_CURVE],
                                "data": discriminator("create_v2"), "stackHeight": 1})
    def balances(vault, user):
        return [{"accountIndex": names.index(key), "mint": V3_MINT, "owner": owner,
                 "programId": TOKEN_PROGRAM, "uiTokenAmount": {"decimals": 6, "amount": str(amount)}}
                for key, owner, amount in ((V3_VAULT, V3_CURVE, vault), (V3_USER_TOKEN, V3_WALLET, user))]
    after = balances(150, 50) if name == "sell_v3" else balances(50, 150)
    tx = {"slot": 100, "transaction": {"signatures": ["v3"], "message": {
        "accountKeys": [{"pubkey": key, "signer": key == V3_WALLET} for key in names],
        "instructions": instructions,
    }}, "meta": {"err": None, "innerInstructions": [{"index": int(create), "instructions": children}],
                 "preTokenBalances": balances(100, 100), "postTokenBalances": after}}
    return tx, pump, transfer


@pytest.mark.parametrize("name, tail, nested, direction", [
    ("buy_v3", b"", False, "BUY"), ("buy_v3", b"\0", False, "BUY"), ("buy_v3", b"\1", False, "BUY"),
    ("buy_exact_quote_in_v3", b"", False, "BUY"),
    ("buy_exact_quote_in_v3", b"\0", True, "BUY"), ("buy_exact_quote_in_v3", b"\1", True, "BUY"),
    ("sell_v3", b"", True, "SELL"),
])
def test_pump_v3_attributes_the_exact_signer_and_direct_cpi(name, tail, nested, direction):
    tx, _, _ = v3_transaction(name, tail=tail, nested=nested)
    assert launch_flow._opening_actions(tx, {"signature": "v3", "slot": 100}, V3_MINT, V3_CURVE) == [
        (direction, V3_WALLET, 50),
    ]


@pytest.mark.parametrize("name,direction", [("buy_v3", "BUY"), ("sell_v3", "SELL")])
def test_pump_v3_allows_jito_marker_after_declared_accounts(name, direction):
    tx, pump, _ = v3_transaction(name)
    marker = "jitodontfront111111111111111111111111111111"
    message = tx["transaction"]["message"]
    pump["accounts"].append(marker)
    message["accountKeys"].append({"pubkey": marker, "signer": False})
    row = {"signature": "v3", "slot": 100}
    assert launch_flow._opening_actions(tx, row, V3_MINT, V3_CURVE) == [(direction, V3_WALLET, 50)]

    pump["accounts"][-1] = V3_WALLET
    with pytest.raises(launch_flow.OpeningEvidenceError, match="TRANSACTION_EVIDENCE_INCOMPLETE"):
        launch_flow._opening_actions(tx, row, V3_MINT, V3_CURVE)


def test_launch_creation_with_v3_buy_keeps_both_actions():
    tx, _, _ = v3_transaction("buy_v3", create=True)
    launch = {"pump": {"status": "VERIFIED_CHAIN_STATE", "bonding_curve": V3_CURVE, "creator": V3_WALLET}}
    result = collect_launch_flow(V3_MINT, Replay({"v3": tx}, curve=V3_CURVE), launch=launch)
    assert result["status"] == "OK" and result["transaction_errors"] == 0
    assert result["create"]["signature"] == "v3"
    buyer, = result["buyers"]
    assert (buyer["owner"], buyer["first_signature"], buyer["bought_raw"]) == (V3_WALLET, "v3", "50")


@pytest.mark.parametrize("tail", [b"\2", b"\0\1"])
def test_buy_exact_quote_in_v3_rejects_unobserved_extensions(tail):
    tx, _, _ = v3_transaction("buy_exact_quote_in_v3", tail=tail, nested=True)
    with pytest.raises(launch_flow.OpeningEvidenceError, match="TRANSACTION_EVIDENCE_INCOMPLETE"):
        launch_flow._opening_actions(tx, {"signature": "v3", "slot": 100}, V3_MINT, V3_CURVE)


@pytest.mark.parametrize("mismatch", [
    "payload_tail", "account_position", "vault", "wrong_wallet_account", "unsigned",
    "different_program", "wrong_authority", "wrong_amount", "decimals", "nested_other_cpi", "ambiguous_receipt",
])
def test_unproven_v3_leg_does_not_create_buy_evidence(mismatch):
    tx, pump, transfer = v3_transaction("buy_v3", tail=b"\x02" if mismatch == "payload_tail" else b"")
    account_keys = tx["transaction"]["message"]["accountKeys"]
    group = tx["meta"]["innerInstructions"][0]["instructions"]
    info = transfer["parsed"]["info"]
    if mismatch == "account_position":
        pump["accounts"][1], pump["accounts"][5] = pump["accounts"][5], pump["accounts"][1]
    elif mismatch == "vault":
        pump["accounts"][6] = pump["accounts"][7]
    elif mismatch == "wrong_wallet_account":
        pump["accounts"][9] = pump["accounts"][10]
    elif mismatch == "unsigned":
        next(key for key in account_keys if key["pubkey"] == V3_WALLET)["signer"] = False
    elif mismatch == "different_program":
        transfer["programId"] = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
    elif mismatch == "wrong_authority":
        info["authority"] = V3_WALLET
    elif mismatch == "wrong_amount":
        info["tokenAmount"]["amount"] = "51"
    elif mismatch == "decimals":
        info["tokenAmount"]["decimals"] = 7
    elif mismatch == "nested_other_cpi":
        group.insert(0, {"programId": SYSTEM_PROGRAM, "stackHeight": 2})
        transfer["stackHeight"] = 3
    elif mismatch == "ambiguous_receipt":
        group.append(transfer.copy())
    with pytest.raises(launch_flow.OpeningEvidenceError, match="TRANSACTION_EVIDENCE_INCOMPLETE"):
        launch_flow._opening_actions(tx, {"signature": "v3", "slot": 100}, V3_MINT, V3_CURVE)


def v3_trade_with_distinct_roles(action, *, routed):
    tx, pump, transfer = v3_transaction(action, nested=routed)
    message, meta = tx["transaction"]["message"], tx["meta"]
    if routed:
        payer = ROUTED_TRADER
        message["accountKeys"].extend({"pubkey": key, "signer": False} for key in (ROUTER, ROUTED_TRADER))
        message["instructions"][0]["programId"] = ROUTER
        group = meta["innerInstructions"][0]["instructions"]
        group.insert(0, {"programId": ROUTER, "stackHeight": 2})
        pump["accounts"][8], pump["stackHeight"], transfer["stackHeight"] = payer, 3, 4
        owner = payer
        if action == "sell_v3":
            transfer["parsed"]["info"]["authority"] = payer
    else:
        payer = V3_WALLET
        owner = _b58(bytes([23]) * 32)  # Recipient need not be a message account.
    for field in ("preTokenBalances", "postTokenBalances"):
        next(row for row in meta[field] if row["owner"] == V3_WALLET)["owner"] = owner
    payment = {"programId": SYSTEM_PROGRAM, "stackHeight": pump["stackHeight"] + 1, "parsed": {
        "type": "transfer", "info": {"source": payer, "destination": V3_CURVE, "lamports": 200},
    }}
    if action != "sell_v3":
        meta["innerInstructions"][0]["instructions"].append(payment)
    return tx, pump, transfer, payment


@pytest.mark.parametrize("action, direction", [("buy_exact_quote_in_v3", "BUY"), ("sell_v3", "SELL")])
def test_nested_v3_attributes_proven_trade_to_off_curve_owner(action, direction):
    tx, *_ = v3_trade_with_distinct_roles(action, routed=True)
    assert launch_flow._opening_actions(tx, {"signature": "v3", "slot": 100}, V3_MINT, V3_CURVE) == [
        (direction, ROUTED_TRADER, 50),
    ]


def test_direct_v3_buy_for_third_party_counts_signed_payer():
    tx, *_ = v3_trade_with_distinct_roles("buy_exact_quote_in_v3", routed=False)
    assert launch_flow._opening_actions(tx, {"signature": "v3", "slot": 100}, V3_MINT, V3_CURVE) == [
        ("BUY", V3_WALLET, 50),
    ]


@pytest.mark.parametrize("routed, change", [
    (False, "wrong_payer"), (False, "outside_cpi"), (False, "wrong_layout"),
    (True, "wrong_payer"), (True, "outside_cpi"), (True, "wrong_layout"), (True, "unsigned_on_curve"),
])
def test_v3_trade_with_distinct_roles_requires_bound_payment(routed, change):
    tx, pump, _, payment = v3_trade_with_distinct_roles("buy_exact_quote_in_v3", routed=routed)
    message, meta = tx["transaction"]["message"], tx["meta"]
    if change == "wrong_payer":
        payment["parsed"]["info"]["source"] = V3_WALLET if routed else ROUTED_TRADER
    elif change == "outside_cpi":
        children = meta["innerInstructions"][0]["instructions"]
        if routed:
            payment["stackHeight"] = pump["stackHeight"]
        else:
            children.remove(payment)
            payment["stackHeight"] = 1
            message["instructions"].append(payment)
    elif change == "wrong_layout":
        pump["accounts"][14] = TOKEN_PROGRAM
    elif change == "unsigned_on_curve":
        # The signer cannot be substituted for the declared trade account.
        unsigned = next(_b58(bytes([i]) * 32) for i in range(24, 30)
                        if on_ed25519_curve(_b58(bytes([i]) * 32)) is True)
        message["accountKeys"].append({"pubkey": unsigned, "signer": False})
        pump["accounts"][8] = payment["parsed"]["info"]["source"] = unsigned
        for field in ("preTokenBalances", "postTokenBalances"):
            next(row for row in meta[field] if row["owner"] == ROUTED_TRADER)["owner"] = unsigned
    with pytest.raises(launch_flow.OpeningEvidenceError, match="TRANSACTION_EVIDENCE_INCOMPLETE"):
        launch_flow._opening_actions(tx, {"signature": "v3", "slot": 100}, V3_MINT, V3_CURVE)


ROUTER = _b58(bytes([21]) * 32)
ROUTED_TRADER, _ = find_program_address([b"trade-account"], ROUTER)
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
ROUTED_VAULT = canonical_token_account(V3_CURVE, V3_MINT, TOKEN_2022)
ROUTED_TOKEN_ACCOUNT = canonical_token_account(ROUTED_TRADER, V3_MINT, TOKEN_2022)


def routed_trade(direction):
    buy = direction == "BUY"
    accounts = [_b58(bytes([i]) * 32) for i in range(30, 30 + (18 if buy else 16))]
    accounts[2:8] = [V3_MINT, V3_CURVE, ROUTED_VAULT, ROUTED_TOKEN_ACCOUNT, ROUTED_TRADER, SYSTEM_PROGRAM]
    accounts[8 if buy else 9] = TOKEN_2022
    accounts[11] = PUMP_PROGRAM
    names = list(dict.fromkeys([V3_WALLET, ROUTER, *accounts]))
    data = hashlib.sha256(("global:buy" if buy else "global:sell").encode()).digest()[:8]
    data += (50).to_bytes(8, "little") + (200).to_bytes(8, "little")
    pump = {"programId": PUMP_PROGRAM, "accounts": accounts, "data": _b58(data + (b"\0" if buy else b"")),
            "stackHeight": 2}
    source, destination, authority = (ROUTED_VAULT, ROUTED_TOKEN_ACCOUNT, V3_CURVE) if buy else (
        ROUTED_TOKEN_ACCOUNT, ROUTED_VAULT, ROUTED_TRADER)
    transfer = {"programId": TOKEN_2022, "stackHeight": 3, "parsed": {"type": "transferChecked", "info": {
        "source": source, "destination": destination, "authority": authority, "mint": V3_MINT,
        "tokenAmount": {"amount": "50", "decimals": 6},
    }}}
    payment = {"programId": SYSTEM_PROGRAM, "stackHeight": 3, "parsed": {"type": "transfer", "info": {
        "source": ROUTED_TRADER, "destination": V3_CURVE, "lamports": 123,
    }}}
    def balances(vault, user):
        return [{"accountIndex": names.index(key), "mint": V3_MINT, "owner": owner, "programId": TOKEN_2022,
                 "uiTokenAmount": {"decimals": 6, "amount": str(amount)}}
                for key, owner, amount in ((ROUTED_VAULT, V3_CURVE, vault), (ROUTED_TOKEN_ACCOUNT, ROUTED_TRADER, user))]

    tx = {"slot": 100, "transaction": {"signatures": ["routed"], "message": {
        "accountKeys": [{"pubkey": key, "signer": key == V3_WALLET} for key in names],
        "instructions": [{"programId": ROUTER, "stackHeight": 1}],
    }}, "meta": {"err": None, "innerInstructions": [{"index": 0, "instructions": [pump, transfer, payment] if buy
                                                    else [pump, transfer]}],
                 "preTokenBalances": balances(100, 100),
                 "postTokenBalances": balances(50, 150) if buy else balances(150, 50)}}
    return tx, pump


@pytest.mark.parametrize("direction", ["BUY", "SELL"])
def test_routed_legacy_trade_belongs_to_the_pda_not_the_transaction_signer(direction):
    tx, _ = routed_trade(direction)
    actions = launch_flow._opening_actions(tx, {"signature": "routed", "slot": 100}, V3_MINT, V3_CURVE)
    assert actions == [(direction, ROUTED_TRADER, 50)]


@pytest.mark.parametrize("change", ["authority", "payer", "different_group", "top_level", "amount", "layout"])
def test_routed_legacy_trade_requires_bound_invocation(change):
    tx, pump = routed_trade("BUY")
    message, meta = tx["transaction"]["message"], tx["meta"]
    children = meta["innerInstructions"][0]["instructions"]
    transfer, payment = children[1:]
    if change == "authority":
        transfer["parsed"]["info"]["authority"] = V3_WALLET
    elif change == "payer":
        payment["parsed"]["info"]["source"] = V3_WALLET
    elif change == "different_group":
        message["instructions"].append({"programId": ROUTER, "stackHeight": 1})
        children.remove(payment)
        payment["stackHeight"] = 2
        meta["innerInstructions"].append({"index": 1, "instructions": [payment]})
    elif change == "top_level":
        message["instructions"][0] = pump
        pump["stackHeight"] = 1
        children.pop(0)
        transfer["stackHeight"] = payment["stackHeight"] = 2
    elif change == "amount":
        transfer["parsed"]["info"]["tokenAmount"]["amount"] = "51"
    elif change == "layout":
        pump["accounts"][7] = TOKEN_2022
    with pytest.raises(launch_flow.OpeningEvidenceError, match="TRANSACTION_EVIDENCE_INCOMPLETE"):
        launch_flow._opening_actions(tx, {"signature": "routed", "slot": 100}, V3_MINT, V3_CURVE)


def test_routed_buys_in_one_signature_count_as_one_launch_buyer():
    tx, _ = routed_trade("BUY")
    message, meta = tx["transaction"]["message"], tx["meta"]
    message["instructions"].insert(0, {"programId": PUMP_PROGRAM, "accounts": [V3_MINT, V3_CURVE],
                                       "data": discriminator("create")})
    group = meta["innerInstructions"][0]
    group["index"] = 1
    # One route executes two fills against the same vault and trade account.
    group["instructions"] *= 2
    meta["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "0"
    meta["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "200"
    launch = {"pump": {"status": "VERIFIED_CHAIN_STATE", "bonding_curve": V3_CURVE, "creator": V3_WALLET}}
    result = collect_launch_flow(V3_MINT, Replay({"routed": tx}, curve=V3_CURVE), launch=launch)
    assert result["status"] == "OK"
    assert result["summary"]["first_buyers"]["count"] == 1
    buyer, = result["buyers"]
    assert (buyer["owner"], buyer["bought_raw"], buyer["first_signatures"]) == (ROUTED_TRADER, "100", ["routed"])
    assert not buyer["is_creator"] and result["multi_buyer_transactions"] == 0


@pytest.mark.parametrize("name", ["sweep_creator_fee", "sweep_protocol_fee"])
def test_pump_fee_sweep_requires_exact_non_trade_layout(name):
    accounts = [_b58(bytes([i]) * 32) for i in range(60, 73)]
    accounts[2:8] = [V3_MINT, V3_QUOTE, TOKEN_2022, ASSOCIATED_TOKEN_PROGRAM, SYSTEM_PROGRAM, V3_CURVE]
    accounts[12] = PUMP_PROGRAM
    data = hashlib.sha256(f"global:{name}".encode()).digest()[:8]
    ix = {"programId": PUMP_PROGRAM, "accounts": accounts, "data": _b58(data)}
    assert launch_flow._action(ix, accounts, V3_MINT, V3_CURVE) == "NON_TRADE"
    assert launch_flow._action({**ix, "data": _b58(data + b"\0")}, accounts, V3_MINT, V3_CURVE) == "OTHER"
    accounts[5] = TOKEN_PROGRAM
    assert launch_flow._action(ix, accounts, V3_MINT, V3_CURVE) == "OTHER"


def test_dev_identity_and_verified_sell_are_independent_from_balance_changes():
    txs = fixture([("create", 100, "create", DEV, 0),
                   ("buy1", 101, "buy", "one", 100),
                   ("buy2", 102, "buy", DEV, 20),
                   ("sell", 103, "sell", DEV, 9),
                   ("buy3", 104, "buy", "two", 100)])
    txs["buy3"] = transaction("buy3", 104, "buy_exact_sol_in", "two", cpi=True)
    result = collect_launch_flow(MINT, Replay(txs), launch=LAUNCH, supply_raw=1000,
                                 current_balances={DEV: 11, "one": 40, "two": 100})
    assert result["status"] == "OK"
    assert result["oldest_reach"] == "PROVIDER_EMPTY_PAGE"
    assert result["summary"]["first_buyers"]["count"] == 3
    assert result["summary"]["snipers"]["count"] == 1
    assert result["summary"]["first_buyers"]["current_pct"] == "15.1000"
    assert result["dev"]["current_raw"] == "11"
    assert result["dev"]["verified_sell"] == {"signature": "sell", "slot": 103, "token_raw": "9"}
    assert result["buyers"][0]["status"] == "PARTIAL_REDUCED"
    assert result["buyers"][0]["verified_sales"] == []
    assert result["buyers"][0]["sol_outflow_lamports"] is None


def transient_sell(*, init_kind="initializeAccount3"):
    tx = transaction("sell", 104, "sell", DEV, 9)
    source_account = "ata-" + DEV
    message = tx["transaction"]["message"]
    meta = tx["meta"]
    transfer_group = meta["innerInstructions"][0]
    transfer_group["index"] = 1
    transfer = transfer_group["instructions"][0]
    transfer["parsed"]["info"]["authority"] = DEV
    token_program = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
    transfer["programId"] = token_program
    init = {"programId": token_program, "parsed": {"type": init_kind, "info": {
        "account": source_account, "mint": MINT, "owner": DEV,
    }}}
    close = {"programId": token_program, "parsed": {"type": "closeAccount", "info": {
        "account": source_account, "destination": DEV, "owner": DEV,
    }}}
    message["instructions"].insert(0, {"programId": "associated-token-program"})
    message["instructions"].append(close)
    meta["innerInstructions"].insert(0, {"index": 0, "instructions": [init]})
    for key in ("preTokenBalances", "postTokenBalances"):
        meta[key] = [row for row in meta[key] if row["owner"] == CURVE]
    return tx, init, transfer, close


@pytest.mark.parametrize("init_kind", ["initializeAccount", "initializeAccount2", "initializeAccount3"])
def test_transient_seller_owner_is_proved_by_ordered_init_transfer_and_close(init_kind):
    sell, _, _, _ = transient_sell(init_kind=init_kind)
    txs = fixture([("create", 100, "create", DEV, 0), ("buy", 102, "buy", "buyer", 100)])
    txs["sell"] = sell
    result = collect_launch_flow(MINT, Replay(txs), launch=LAUNCH)
    assert result["status"] == "OK" and result["transaction_errors"] == 0
    assert result["summary"]["first_buyers"]["count"] == 1
    assert result["dev"]["verified_sell"] == {"signature": "sell", "slot": 104, "token_raw": "9"}


@pytest.mark.parametrize("mismatch", [
    "wrong_mint", "wrong_program", "wrong_authority", "unsigned_owner", "unrelated_snapshot",
    "wrong_order", "authority_change", "opaque_mutation", "repeated_init", "wrong_close_owner",
])
def test_transient_owner_ambiguous_lifecycle_preserves_coverage_gap(mismatch):
    sell, init, transfer, close = transient_sell()
    message = sell["transaction"]["message"]
    meta = sell["meta"]
    token_program = init["programId"]
    source_account = init["parsed"]["info"]["account"]
    if mismatch == "wrong_mint":
        init["parsed"]["info"]["mint"] = "other-mint"
    if mismatch == "wrong_program":
        init["programId"] = TOKEN_PROGRAM
    if mismatch == "wrong_authority":
        transfer["parsed"]["info"]["authority"] = CURVE
    if mismatch == "unsigned_owner":
        message["accountKeys"][0]["signer"] = False
    if mismatch == "unrelated_snapshot":
        meta["postTokenBalances"].append({"mint": "other-mint", "owner": DEV, "accountIndex": 3})
    if mismatch == "wrong_order":
        message["instructions"][0], message["instructions"][2] = (
            message["instructions"][2], message["instructions"][0],
        )
        meta["innerInstructions"][0]["index"] = 2
    if mismatch == "authority_change":
        meta["innerInstructions"][0]["instructions"].append({
            "programId": token_program, "parsed": {"type": "setAuthority", "info": {
                "account": source_account, "authorityType": "accountOwner", "newAuthority": CURVE,
            }},
        })
    if mismatch == "opaque_mutation":
        meta["innerInstructions"][0]["instructions"].append({
            "programId": token_program, "accounts": [source_account], "data": "11",
        })
    if mismatch == "repeated_init":
        meta["innerInstructions"][0]["instructions"].append(init)
    if mismatch == "wrong_close_owner":
        close["parsed"]["info"]["owner"] = CURVE
    txs = fixture([("create", 100, "create", DEV, 0), ("buy", 102, "buy", "buyer", 100)])
    txs["sell"] = sell
    result = collect_launch_flow(MINT, Replay(txs), launch=LAUNCH)
    assert result["status"] == "PARTIAL" and result["transaction_errors"] == 1
    assert result["reason"] == "TRANSACTION_EVIDENCE_INCOMPLETE"
    assert result["dev"]["verified_sell"] is None


def test_scoped_opening_reads_no_later_transaction_bodies_or_page_prefetch(monkeypatch):
    monkeypatch.setattr(launch_flow, "MAX_BUYERS", 2)
    txs = fixture([("create", 100, "create", DEV, 0), ("a", 101, "buy", "A", 2),
                   ("b", 102, "buy", "B", 4), ("later", 200, "buy", "C", 3)])

    class BatchReplay(Replay):
        supports_transaction_batches = True

        def prefetch_transactions(self, *args, **kwargs):
            pytest.fail("targeted period must not prefetch unrelated transaction bodies")

    rpc = BatchReplay(txs)
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH, prefetch_page_transactions=False)
    assert result["status"] == "OK"
    assert result["summary"]["first_buyers"]["count"] == 2
    assert result["summary"]["snipers"]["count"] == 2
    assert rpc.tx_reads == ["create", "a", "b"]


def test_opening_buyer_sales_use_only_existing_proved_curve_trades_through_cutoff(monkeypatch):
    monkeypatch.setattr(launch_flow, "MAX_BUYERS", 2)
    rows = [("before_launch", 99, "sell", "A", 1),
            ("create", 100, "create", DEV, 0),
            ("same_slot_sale", 101, "sell", "A", 2),
            ("a_buy", 101, "buy", "A", 50),
            ("outsider_sale", 101, "sell", "other", 3),
            ("b_buy", 102, "buy", "B", 50),
            ("cutoff_sale", 102, "sell", "A", 4),
            ("failed_sale", 102, "sell", "A", 5),
            ("sniper_only", 103, "sell", "A", 6),
            ("after_window", 104, "sell", "A", 7)]
    txs = fixture(rows)
    txs["failed_sale"]["meta"]["err"] = {"InstructionError": [1, "InsufficientFunds"]}
    rpc = Replay(txs)
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH, current_balances={"A": 25})
    assert result["status"] == "OK"
    buyers = {row["owner"]: row for row in result["buyers"]}
    assert buyers["A"]["verified_sales"] == [
        {"signature": "same_slot_sale", "slot": 101, "token_raw": "2"},
        {"signature": "cutoff_sale", "slot": 102, "token_raw": "4"},
    ]
    assert buyers["B"]["status"] == "CLEARED" and buyers["B"]["verified_sales"] == []
    assert rpc.tx_reads == [sig for sig, *_ in rows if sig not in {"failed_sale", "after_window"}]
    assert rpc.block_reads == []


def test_raw_malformed_full_page_cannot_be_an_oldest_page():
    page = [{"signature": f"sig-{i}", "slot": 2000 - i, "err": None} for i in range(1000)]
    page[10].pop("signature")
    rpc = Replay({}, pages=[page])
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH, supply_raw=100, current_balances={DEV: 40})
    assert result["status"] == "PARTIAL"
    assert result["reason"] == "MALFORMED_SIGNATURE_PAGE"
    assert "oldest_reach" not in result and "summary" not in result
    assert result["dev"]["current_pct"] == "40.0000"
    assert result["dev"]["verified_sell"] is None
    assert rpc.tx_reads == []


@pytest.mark.parametrize(("pages", "reason"), [
    ([[{"signature": "a", "slot": 6, "err": None}],
      [{"signature": "a", "slot": 6, "err": None}]], "CURSOR_STALLED"),
    ([[{"signature": "a", "slot": 6, "err": None}],
      [{"signature": "b", "slot": 7, "err": None}]], "SOURCE_PAGE_CONFLICT"),
    ([[{"signature": "a", "slot": 6, "err": None}, {"signature": "a", "slot": 6, "err": None}]],
     "SOURCE_PAGE_CONFLICT"),
])
def test_invalid_cursor_or_order_remains_partial(pages, reason):
    result = collect_launch_flow(MINT, Replay({}, pages=pages), launch=LAUNCH)
    assert result["status"] == "PARTIAL" and result["reason"] == reason
    assert "oldest_reach" not in result


def test_no_300_transaction_cutoff_and_declared_cutoff_slot_is_complete(monkeypatch):
    monkeypatch.setattr(launch_flow, "SIGNATURE_PAGE", 37)
    txs = fixture([("create", 100, "create", DEV, 0)]
                  + [(f"other-{i}", 101 + i, None, DEV, 0) for i in range(500)]
                  + [(f"buyer-{i}", 602 + i, "buy", f"user-{i}", 1) for i in range(72)])
    rpc = Replay(txs)
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH, current_balances=None)
    assert result["status"] == "OK" and result["summary"]["first_buyers"]["count"] == 70
    assert result["summary"]["first_buyers"]["current_raw"] is None
    assert len(rpc.pages_read) > 16
    assert len(rpc.tx_reads) == 571 and rpc.tx_reads[-1] == "buyer-69"
    assert rpc.block_reads == []
    assert result["buyers"][-1]["owner"] == "user-69"


def test_same_slot_crossing_cutoff_never_selects_by_rpc_order():
    txs = fixture([("create", 10, "create", DEV, 0)]
                  + [(f"buyer-{i}", 11 + i, "buy", f"user-{i}", 1) for i in range(69)]
                  + [("either-a", 90, "buy", "candidate-a", 1), ("either-b", 90, "buy", "candidate-b", 1)])
    result = collect_launch_flow(MINT, Replay(txs), launch=LAUNCH)
    assert result["status"] == "PARTIAL" and result["reason"] == "BUYER_ORDER_AT_CUTOFF_UNRESOLVED"
    assert len(result["buyers"]) == 69 and set(result["summary"]) == {"snipers"}
    assert result["cutoff_slot"] == 90
    assert {row["owner"] for row in result["unranked_cutoff_buyers"]} == {"candidate-a", "candidate-b"}


def test_unbound_transfer_and_failed_rpc_record_never_become_buyers():
    txs = fixture([("create", 10, "create", DEV, 0),
                   ("airdrop", 11, "buy", "A", 100),
                   ("failed", 12, "buy", "failed", 200),
                   ("valid", 13, "buy", "V", 300)])
    txs["airdrop"]["transaction"]["message"]["instructions"][0]["programId"] = "unknown-program"
    txs["failed"]["meta"]["err"] = {"InstructionError": [0, "Custom"]}
    rpc = Replay(txs)
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH)
    assert [row["owner"] for row in result["buyers"]] == ["V"]
    assert "failed" not in rpc.tx_reads


def test_missing_valid_transaction_never_certifies_exact_early_buyer_result():
    txs = fixture([("create", 10, "create", DEV, 0), ("invalid", 12, "buy", "I", 200),
                   ("valid", 13, "buy", "V", 300)])
    txs["invalid"]["meta"].pop("err")
    result = collect_launch_flow(MINT, Replay(txs), launch=LAUNCH)
    assert result["reason"] == "TRANSACTION_EVIDENCE_INCOMPLETE"
    assert result["status"] == "PARTIAL" and "summary" not in result
    assert [r["rank"] for r in result["buyers"]] == [None]


def test_no_proved_market_does_not_scan_mint_as_if_it_were_launch_market():
    rpc = Replay({})
    result = collect_launch_flow(MINT, rpc, launch={"pump": {"status": "UNAVAILABLE"}})
    assert result["status"] == "UNAVAILABLE" and result["reason"] == "MARKET_LAUNCH_ADDRESS_NOT_VERIFIED"
    assert rpc.pages_read == []


def test_existing_budget_exception_reaches_checkpoint():
    class Budget:
        def call(self, method, params, ttl):
            raise RPCJobBudgetExceeded("RPC_JOB_TIME_BUDGET_EXHAUSTED")

    with pytest.raises(RPCJobBudgetExceeded):
        collect_launch_flow(MINT, Budget(), launch=LAUNCH)


def test_unknown_pump_action_is_classification_gap():
    txs = fixture([("create", 10, "create", DEV, 0), ("unknown", 11, "future_buy", "A", 12)])
    result = collect_launch_flow(MINT, Replay(txs), launch=LAUNCH)
    assert result["status"] == "PARTIAL"
    assert result["reason"] == "TRANSACTION_EVIDENCE_INCOMPLETE"
    assert result["transaction_errors"] == 1
    assert "summary" not in result


def test_many_pages_without_a_sixty_page_limit(monkeypatch):
    monkeypatch.setattr(launch_flow, "SIGNATURE_PAGE", 4)
    txs = fixture([("create", 50, "create", DEV, 0), ("buy", 51, "buy", "A", 1)]
                  + [(f"x-{i}", 52 + i, None, DEV, 0) for i in range(260)])
    rpc = Replay(txs)
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH)
    assert result["status"] == "OK"
    assert result["signature_requests"] == 67
    assert result["signature_count"] == 262
    assert result["summary"]["first_buyers"]["count"] == 1


def test_first_bought_amount_remains_unknown_for_same_slot_ties():
    txs = fixture([("create", 50, "create", DEV, 0), ("a1", 51, "buy", "A", 40),
                   ("a2", 51, "buy", "A", 60), ("b1", 51, "buy", "B", 22)])
    result = collect_launch_flow(MINT, Replay(txs), launch=LAUNCH, current_balances={"A": 50, "B": 22})
    assert result["status"] == "OK"
    assert result["summary"]["first_buyers"]["bought_raw"] is None
    buyers = {row["owner"]: row for row in result["buyers"]}
    assert buyers["A"]["rank"] is None and buyers["B"]["rank"] is None
    assert buyers["A"]["first_signature"] is None and buyers["A"]["bought_raw"] is None
    assert buyers["A"]["status"] == "UNRESOLVED"
    assert buyers["B"]["bought_raw"] == "22"


def test_known_creator_maintenance_does_not_make_the_opening_incomplete():
    txs = fixture([("create", 10, "create", DEV, 0),
                   ("migrate", 11, "migrate_bonding_curve_creator", DEV, 0),
                   ("fees", 12, "distribute_creator_fees_v2", DEV, 0),
                   ("buy", 13, "buy", "one-buyer", 50)])
    for key in ("migrate", "fees"):
        txs[key]["meta"]["innerInstructions"] = []
    result = collect_launch_flow(MINT, Replay(txs), launch=LAUNCH)
    assert result["status"] == "OK"
    assert result["transaction_errors"] == 0
    assert [buyer["owner"] for buyer in result["buyers"]] == ["one-buyer"]

BLOCKHASH = "1" * 31 + "2"
A_SIGNATURE = "1" * 63 + "2"
B_SIGNATURE = "1" * 63 + "3"
OTHER_SIGNATURE = "1" * 63 + "4"


def cutoff_transactions():
    return fixture([("create", 10, "create", DEV, 0)]
                   + [(f"buyer-{i}", 11 + i, "buy", f"user-{i}", 1) for i in range(69)]
                   + [(A_SIGNATURE, 90, "buy", "candidate-a", 1),
                      (B_SIGNATURE, 90, "buy", "candidate-b", 2),
                      (OTHER_SIGNATURE, 90, None, DEV, 0)])


def cutoff_block(signatures):
    return {"blockhash": BLOCKHASH, "parentSlot": 89, "signatures": signatures}


def test_finalized_block_selects_buyer_independently_of_address_page_order():
    rpc = Replay(cutoff_transactions(), block=cutoff_block([B_SIGNATURE, OTHER_SIGNATURE, A_SIGNATURE]))
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH)
    assert rpc.block_reads == [[90, CA_BLOCK_SIGNATURE_OPTIONS]]
    assert result["status"] == "OK"
    assert len(result["buyers"]) == result["summary"]["first_buyers"]["count"] == 70
    assert result["buyers"][-1]["owner"] == "candidate-b" and result["buyers"][-1]["rank"] == 70
    assert result["verified_after_cutoff_buyers"][0]["owner"] == "candidate-a"
    assert result["verified_after_cutoff_buyers"][0]["rank"] == 71
    assert result["cutoff_order"] == {
        "basis": "FINALIZED_BLOCK_SIGNATURE_ORDER",
        "slot": 90,
        "status": "VERIFIED",
        "blockhash": BLOCKHASH,
        "parent_slot": 89,
        "curve_signature_positions": [
            {"signature": B_SIGNATURE, "block_index": 0},
            {"signature": OTHER_SIGNATURE, "block_index": 1},
            {"signature": A_SIGNATURE, "block_index": 2},
        ],
    }


@pytest.mark.parametrize(("block", "evidence_status"), [
    (OSError("test RPC unavailable"), "SOURCE_UNAVAILABLE"),
    (cutoff_block([B_SIGNATURE, A_SIGNATURE]), "CURVE_SIGNATURES_MISSING"),
    (cutoff_block([B_SIGNATURE, A_SIGNATURE, OTHER_SIGNATURE, A_SIGNATURE]), "BLOCK_EVIDENCE_INVALID"),
    (cutoff_block([B_SIGNATURE, A_SIGNATURE, OTHER_SIGNATURE, "invalid"]), "BLOCK_EVIDENCE_INVALID"),
    ({**cutoff_block([B_SIGNATURE, A_SIGNATURE, OTHER_SIGNATURE]), "parentSlot": 91}, "BLOCK_EVIDENCE_INVALID"),
])
def test_unverified_block_never_guesses_the_cutoff_member(block, evidence_status):
    rpc = Replay(cutoff_transactions(), block=block)
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH)
    assert rpc.block_reads == [[90, CA_BLOCK_SIGNATURE_OPTIONS]]
    assert result["status"] == "PARTIAL" and result["reason"] == "BUYER_ORDER_AT_CUTOFF_UNRESOLVED"
    assert result["cutoff_order"]["status"] == evidence_status
    assert set(result["summary"]) == {"snipers"} and len(result["buyers"]) == 69
    assert {row["owner"] for row in result["unranked_cutoff_buyers"]} == {"candidate-a", "candidate-b"}


def test_block_signature_cannot_split_two_buyers_inside_its_transaction():
    txs = cutoff_transactions()
    tx_a = txs[A_SIGNATURE]
    tx_b = txs.pop(B_SIGNATURE)
    message = tx_a["transaction"]["message"]
    other_message = tx_b["transaction"]["message"]
    message["accountKeys"].extend(other_message["accountKeys"][i] for i in (0, 3))
    message["instructions"].extend(other_message["instructions"])
    nested = tx_b["meta"]["innerInstructions"][0]
    tx_a["meta"]["innerInstructions"].append({**nested, "index": 1})
    balances = tx_a["meta"]["preTokenBalances"]
    balances.append({"accountIndex": 7, "mint": MINT, "owner": "candidate-b"})

    rpc = Replay(txs, block=cutoff_block([A_SIGNATURE, OTHER_SIGNATURE]))
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH)
    assert rpc.block_reads == [[90, CA_BLOCK_SIGNATURE_OPTIONS]]
    assert result["cutoff_order"]["status"] == "BOUNDARY_WITHIN_ONE_TRANSACTION"
    assert result["status"] == "PARTIAL" and set(result["summary"]) == {"snipers"}
    assert len(result["buyers"]) == 69 and len(result["unranked_cutoff_buyers"]) == 2


def test_unclassified_transaction_skips_unnecessary_block_read():
    txs = cutoff_transactions()
    txs[OTHER_SIGNATURE]["meta"].pop("err")
    rpc = Replay(txs, block=cutoff_block([B_SIGNATURE, A_SIGNATURE, OTHER_SIGNATURE]))
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH)
    assert rpc.block_reads == []
    assert result["status"] == "PARTIAL" and result["reason"] == "TRANSACTION_EVIDENCE_INCOMPLETE"


def test_block_allowlist_permits_exact_finalized_signature_request_only():
    valid = [90, CA_BLOCK_SIGNATURE_OPTIONS]
    requests = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return json.dumps({"result": cutoff_block([A_SIGNATURE])}).encode()

    def open_url(request, *, timeout):
        requests.append(json.loads(request.data))
        return Response()

    rpc = SolanaReadOnlyRPC(open_url=open_url, fallback_endpoints=[])
    for params in ([True, CA_BLOCK_SIGNATURE_OPTIONS], [-1, CA_BLOCK_SIGNATURE_OPTIONS],
                   [2**64, CA_BLOCK_SIGNATURE_OPTIONS], [90],
                   [90, {**CA_BLOCK_SIGNATURE_OPTIONS, "commitment": "confirmed"}],
                   [90, {**CA_BLOCK_SIGNATURE_OPTIONS, "transactionDetails": "full"}],
                   [90, {**CA_BLOCK_SIGNATURE_OPTIONS, "rewards": 0}],
                   [90, {**CA_BLOCK_SIGNATURE_OPTIONS, "maxSupportedTransactionVersion": False}],
                   [90, {**CA_BLOCK_SIGNATURE_OPTIONS, "minContextSlot": 88}]):
        with pytest.raises(ValueError, match="CA_FINALIZED_BLOCK_SIGNATURE_QUERY_INVALID"):
            rpc.call("getBlock", params)
    assert requests == []
    assert rpc.call("getBlock", valid) == cutoff_block([A_SIGNATURE])
    assert requests == [{"jsonrpc": "2.0", "id": 1, "method": "getBlock", "params": valid}]


def multi_hop_curve_transaction():
    mint, curve, sponsor = V3_MINT, V3_CURVE, V3_WALLET
    token_2022 = launch_flow.TOKEN_2022_PROGRAM
    swap_program = launch_flow.PUMP_SWAP_PROGRAM
    wrapper, fee_config, global_config, fees, event = (_b58(bytes([i]) * 32) for i in range(44, 49))
    trader, _ = find_program_address([b"route-user"], wrapper)
    source = canonical_token_account(trader, V3_QUOTE, TOKEN_PROGRAM)
    destination = canonical_token_account(trader, mint, token_2022)
    vault = canonical_token_account(curve, mint, token_2022)
    addresses = [mint, V3_QUOTE, curve, vault, fees]
    native = (50_000).to_bytes(8, "little")
    parent = {
        "programId": swap_program, "stackHeight": 2,
        "accounts": [trader, source, destination, global_config, fee_config, event, fees, TOKEN_PROGRAM,
                     token_2022, SYSTEM_PROGRAM, event, swap_program, PUMP_PROGRAM, global_config,
                     fee_config, event, *addresses],
        "data": _b58(launch_flow.PUMP_MULTI_HOP_SWAP + native + (100).to_bytes(8, "little")),
    }
    pump = {
        "programId": PUMP_PROGRAM, "stackHeight": 3,
        "accounts": [global_config, fee_config, global_config, trader, trader, source, destination, fees,
                     TOKEN_PROGRAM, token_2022, SYSTEM_PROGRAM, event, PUMP_PROGRAM, *addresses],
        "data": _b58(launch_flow.PUMP_MULTI_HOP_CURVE_SWAP + native + bytes([1, 0, 0, 0, 3])),
    }
    pay = {"programId": SYSTEM_PROGRAM, "stackHeight": 4, "parsed": {
        "type": "transfer", "info": {"source": trader, "destination": curve, "lamports": 50_000},
    }}
    receive = {"programId": token_2022, "stackHeight": 4, "parsed": {
        "type": "transferChecked", "info": {"source": vault, "destination": destination, "mint": mint,
                                          "authority": curve, "tokenAmount": {"amount": "120", "decimals": 6}},
    }}
    names = list(dict.fromkeys([sponsor, wrapper, *parent["accounts"], *pump["accounts"]]))

    def row(address, owner, raw):
        return {"accountIndex": names.index(address), "owner": owner, "mint": mint, "programId": token_2022,
                "uiTokenAmount": {"amount": str(raw), "decimals": 6}}

    tx = {"slot": 13, "transaction": {"signatures": ["near-launch"], "message": {
        "accountKeys": [{"pubkey": name, "signer": name == sponsor} for name in names],
        "instructions": [{"programId": wrapper, "stackHeight": 1}],
    }}, "meta": {"err": None, "innerInstructions": [{"index": 0, "instructions": [parent, pump, pay, receive]}],
                 "preTokenBalances": [row(vault, curve, 1000)],
                 "postTokenBalances": [row(vault, curve, 880), row(destination, trader, 120)]}}
    return tx, trader


def test_multi_hop_curve_buy_uses_the_actual_route_account():
    tx, trader = multi_hop_curve_transaction()
    actions = launch_flow._opening_actions(tx, {"signature": "near-launch", "slot": 13}, V3_MINT, V3_CURVE)
    assert actions == [("BUY", trader, 120)]


@pytest.mark.parametrize("mismatch", [
    "wrong_parent_program", "sibling", "short_child", "wrong_signer", "different_shared_source",
    "underpaid", "payment_not_immediate", "below_parent_minimum", "nonconserved", "extra_target_transfer",
    "outer_buy_cannot_borrow_nested_transfer",
])
def test_multi_hop_curve_buy_rejects_inconsistent_proof(mismatch):
    tx, _ = multi_hop_curve_transaction()
    instructions = tx["meta"]["innerInstructions"][0]["instructions"]
    parent, pump, pay, receive = instructions
    if mismatch == "wrong_parent_program":
        parent["programId"] = SYSTEM_PROGRAM
    elif mismatch == "sibling":
        pump["stackHeight"], pay["stackHeight"], receive["stackHeight"] = 2, 3, 3
    elif mismatch == "short_child":
        pump["data"] = _b58(launch_flow._instruction_data(pump["data"])[:-1])
    elif mismatch == "wrong_signer":
        pay["parsed"]["info"]["source"] = V3_WALLET
    elif mismatch == "different_shared_source":
        parent["accounts"][1] = V3_WALLET
    elif mismatch == "underpaid":
        pay["parsed"]["info"]["lamports"] -= 1
    elif mismatch == "payment_not_immediate":
        pay["stackHeight"] = 5
        instructions[2:4] = [receive, pay]
    elif mismatch == "below_parent_minimum":
        parent["data"] = _b58(launch_flow._instruction_data(parent["data"])[:16] + (121).to_bytes(8, "little"))
    elif mismatch == "nonconserved":
        tx["meta"]["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "881"
    elif mismatch == "extra_target_transfer":
        instructions.append(dict(receive))
    elif mismatch == "outer_buy_cannot_borrow_nested_transfer":
        top = tx["transaction"]["message"]["instructions"][0]
        top.update(programId=PUMP_PROGRAM, accounts=[V3_MINT, V3_CURVE, V3_WALLET], data=discriminator("buy"))
    with pytest.raises(launch_flow.OpeningEvidenceError, match="^TRANSACTION_EVIDENCE_INCOMPLETE$"):
        launch_flow._opening_actions(tx, {"signature": "near-launch", "slot": 13}, V3_MINT, V3_CURVE)


def test_finalized_sniper_window_includes_all_distinct_owners_past_opening_cutoff():
    start = 9140
    first = [f"early-{i}" for i in range(70)]
    extra = [f"later-{i}" for i in range(13)]
    rows = [("creation", start, "create", DEV, 0)]
    rows.extend((f"early-tx-{i}", start + 1, "buy", owner, 2) for i, owner in enumerate(first))
    rows.extend((f"extra-tx-{i}", start + 3, "buy", owner, 7) for i, owner in enumerate(extra))
    rows.extend([("repeat", start + 3, "buy", first[6], 5),
                 ("creator-order", start + 3, "buy", DEV, 3),
                 ("pool-order", start + 3, "buy", "known-pool", 3),
                 ("one-slot-late", start + 4, "buy", "late", 9)])
    rpc = Replay(fixture(rows))
    balances = {owner: 3 for owner in first + extra}
    balances[extra[-1]] = 0
    result = collect_launch_flow(MINT, rpc, launch=LAUNCH, excluded_owners={"known-pool"},
                                 current_balances=balances, supply_raw=1000, prefetch_page_transactions=False)
    assert result["status"] == "OK"
    assert {row["owner"] for row in result["buyers"]} == set(first)
    assert result["summary"]["first_buyers"]["count"] == 70
    assert result["sniper_window"] == {"start_slot": start, "end_slot": start + 3,
        "status": "OK", "verified_count": 83, "owners": sorted(first + extra)}
    assert result["summary"]["snipers"] == {"count": 83, "bought_raw": "231", "bought_pct": "23.1000",
        "current_raw": "246", "current_pct": "24.6000", "cleared": 1}
    assert "one-slot-late" not in rpc.tx_reads


@pytest.mark.parametrize("damaged_offset,exact_snipers,exact_ranks", [(1, False, False), (3, False, True), (6, True, False)])
def test_counts_only_lose_precision_for_gaps_in_their_own_slots(monkeypatch, damaged_offset, exact_snipers, exact_ranks):
    # With a first-70 cutoff before the gap, only the sniper window is affected.
    # With a thin opening the same two cohorts extend to different end slots.
    monkeypatch.setattr(launch_flow, "MAX_BUYERS", 2)
    start = 6219
    second_offset = 1 if damaged_offset == 3 else 8
    rows = [("created", start, "create", DEV, 0), ("first", start + 1, "buy", "early", 8),
            ("missing", start + damaged_offset, "buy", "missing", 7),
            ("second", start + second_offset, "buy", "next", 4), ("late", start + 10, None, DEV, 0)]
    rows.sort(key=lambda r: r[1])
    txs = fixture(rows)
    txs["missing"]["meta"].pop("err")
    flow = collect_launch_flow(MINT, Replay(txs), launch=LAUNCH)
    assert flow["status"] == "PARTIAL"
    assert flow["sniper_window"]["status"] == ("OK" if exact_snipers else "PARTIAL")
    assert flow["sniper_window"]["verified_count"] == (2 if second_offset == 1 else 1)
    assert ("snipers" in flow.get("summary", {})) == exact_snipers
    assert ("first_buyers" in flow.get("summary", {})) == exact_ranks


def test_same_slot_list_order_does_not_remove_a_creation_slot_buyer():
    rows = [("fill", 7311, "buy", "same-slot-owner", 19), ("new-curve", 7311, "create", DEV, 0),
            ("third-slot", 7314, "buy", "boundary-owner", 11)]
    flow = collect_launch_flow(MINT, Replay(fixture(rows)), launch=LAUNCH)
    assert flow["sniper_window"]["owners"] == ["boundary-owner", "same-slot-owner"]
    assert flow["summary"]["snipers"]["count"] == 2
    assert flow["summary"]["bundles"]["count"] == 1


def test_new_curve_without_finalized_end_can_only_show_observed_snipers():
    rows = [("created", 6621, "create", DEV, 0), ("observed", 6622, "buy", "early", 1)]
    for anchor, expected in [(6623, "PARTIAL"), (6624, "OK")]:
        launch = {"pump": {**LAUNCH["pump"], "slot": anchor}}
        flow = collect_launch_flow(MINT, Replay(fixture(rows)), launch=launch)
        assert flow["sniper_window"]["status"] == expected
        assert flow["sniper_window"]["verified_count"] == 1
        assert ("snipers" in flow["summary"]) == (expected == "OK")


def test_sniper_count_distinguishes_no_eligible_buyers_and_missing_creator():
    rows = [("born", 7910, "create", DEV, 0), ("creator-only", 7911, "buy", DEV, 8),
            ("outside", 7914, "buy", "late", 6)]
    flow = collect_launch_flow(MINT, Replay(fixture(rows)), launch=LAUNCH)
    assert flow["summary"]["snipers"]["count"] == 0
    launch = {"pump": {**LAUNCH["pump"], "creator": None}}
    flow = collect_launch_flow(MINT, Replay(fixture(rows)), launch=launch)
    assert flow["sniper_window"]["status"] == "PARTIAL"
    assert flow["sniper_window"]["verified_count"] is None
    assert "snipers" not in flow["summary"]


def test_unknown_rank_at_the_seventieth_seat_preserves_full_same_slot_sniper_count():
    rows = [("created", 8200, "create", DEV, 0)]
    rows.extend((f"fill-{i}", 8201, "buy", f"trader-{i}", 1) for i in range(74))
    rows.append(("window-end", 8203, None, DEV, 0))
    flow = collect_launch_flow(MINT, Replay(fixture(rows), block=None), launch=LAUNCH)
    assert flow["reason"] == "BUYER_ORDER_AT_CUTOFF_UNRESOLVED"
    assert set(flow["summary"]) == {"snipers"}
    assert flow["summary"]["snipers"]["count"] == 74
    assert flow["sniper_window"]["verified_count"] == len(flow["sniper_window"]["owners"]) == 74
    assert len(flow["unranked_cutoff_buyers"]) == 74


def test_sniper_end_only_uses_curve_slot_when_signature_head_was_anchored():
    start = 772101
    txs = fixture([("launch", start, "create", DEV, 0), ("sparse", start + 1, "buy", "trader", 12)])
    launch = {"pump": {**LAUNCH["pump"], "slot": start + 40}}

    class Head(Replay):
        def __init__(self, legacy):
            super().__init__(txs)
            self.legacy = legacy
            self.queries = []

        def replays_request(self, method, params, *, ttl):
            return self.legacy and method == "getSignaturesForAddress" and "minContextSlot" not in params[1]

        def call(self, method, params, ttl):
            if method == "getSignaturesForAddress":
                self.queries.append(dict(params[1]))
            return super().call(method, params, ttl)

    for legacy in (True, False):
        rpc = Head(legacy)
        flow = collect_launch_flow(MINT, rpc, launch=launch)
        assert rpc.queries[0].get("minContextSlot") == (None if legacy else start + 40)
        assert flow["sniper_window"]["status"] == ("PARTIAL" if legacy else "OK")
        assert flow["sniper_window"]["verified_count"] == 1


def test_scoped_opening_can_batch_only_current_slot_without_reading_later_trades(monkeypatch):
    monkeypatch.setattr(launch_flow, "MAX_BUYERS", 2)
    txs=fixture([("create",100,"create",DEV,0),("a",101,"buy","A",2),
                 ("b",101,"buy","B",4),("c",103,"buy","C",5),
                 ("d",103,"buy","D",6),("later",104,"buy","E",7),
                 ("later2",104,"buy","F",8)])

    class BatchReplay(Replay):
        supports_transaction_batches=True
        def __init__(self,txs,pages):
            super().__init__(txs,pages=pages)
            self.plans=[]
        def prefetch_transactions(self,signatures,*,ttl):
            self.plans.append(tuple(signatures))

    rows=Replay(txs).rows
    # Both relevant same-slot pairs span signature-page boundaries.
    pages=[rows[:3],rows[3:5],rows[5:],[]]
    baseline=Replay(txs,pages=pages)
    expected=collect_launch_flow(MINT,baseline,launch=LAUNCH,prefetch_page_transactions=False)
    rpc=BatchReplay(txs,pages)
    actual=collect_launch_flow(MINT,rpc,launch=LAUNCH,prefetch_page_transactions=False,prefetch_slot_transactions=True)
    assert actual==expected
    assert rpc.tx_reads==baseline.tx_reads
    assert [set(p) for p in rpc.plans]==[{"a","b"},{"c","d"}]
    assert not {"later","later2"} & set(rpc.tx_reads)
