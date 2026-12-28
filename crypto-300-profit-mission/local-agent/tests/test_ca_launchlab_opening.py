"""Raydium LaunchLab opening evidence. All fixtures are local and synthetic."""
import base64
from hashlib import sha256

import pytest

from mission_agent.meme import launchlab_opening as ray
from mission_agent.meme.holder_ranks import (
    LEGACY_TOKEN_PROGRAM as TOKEN, TOKEN_2022_PROGRAM, _b58, b58decode32, find_program_address,
)
from mission_agent.meme.launch_flow import OpeningEvidenceError
from mission_agent.meme.launch_identity import METAPLEX_PROGRAM


def key(label):
    return _b58(sha256(label.encode()).digest())


def pda(seed, *addresses):
    return find_program_address([seed, *map(b58decode32, addresses)], ray.PROGRAM)[0]


MINT, QUOTE, CONFIG, PLATFORM, DEV, ALICE = map(key, ("ray", "quote", "config", "platform", "dev", "alice"))
POOL = pda(b"pool", MINT, QUOTE)
BASE = pda(b"pool_vault", POOL, MINT)
PAY = pda(b"pool_vault", POOL, QUOTE)
AUTH = pda(b"vault_auth_seed")
EVENT = pda(b"__event_authority")
START = 78201


def item():
    raw = bytearray(429)
    raw[:8] = bytes.fromhex("f7ede3f5d7c3de46")
    for offset, address in zip((141, 173, 205, 237, 269, 301, 333), (CONFIG, PLATFORM, MINT, QUOTE, BASE, PAY, DEV)):
        raw[offset:offset + 32] = b58decode32(address)
    return {"pubkey": POOL, "account": {"owner": ray.PROGRAM, "data": [base64.b64encode(raw).decode(), "base64"]}}


class Source:
    def __init__(self):
        self.result = {"context": {"slot": START + 5}, "value": [item()]}

    def call(self, method, params, ttl):
        assert method == "getProgramAccounts" and ttl == 60 and ray.valid_query(params)
        return self.result


def test_discovery_by_mint_and_known_address_bind_same_pool():
    rpc = Source()
    pool, reason = ray.discover(MINT, START, rpc)
    assert reason is None
    assert pool == dict(program=ray.PROGRAM, pool=POOL, mint=MINT, quote=QUOTE, base_vault=BASE, quote_vault=PAY,
                        config=CONFIG, platform=PLATFORM, creator=DEV, slot=START + 5)
    assert ray.decode_account(MINT, START, POOL, {"context": rpc.result["context"], "value": item()["account"]}) == pool


def test_rpc_filters_are_exact_and_typed():
    expected = ray.pool_query(MINT, START)
    assert ray.valid_query(expected)
    assert expected[1]["filters"] == [
        {"dataSize": 429}, {"memcmp": {"offset": 0, "bytes": _b58(bytes.fromhex("f7ede3f5d7c3de46"))}},
        {"memcmp": {"offset": 205, "bytes": MINT}},
    ]
    for bad in ([ray.PROGRAM], None, [], [ray.PROGRAM, {}], ray.pool_query("bad", START), ray.pool_query(MINT, True)):
        assert not ray.valid_query(bad)
    for field, value in (("filters", expected[1]["filters"][1:]), ("commitment", "confirmed"),
                         ("dataSlice", {"offset": 0, "length": 429}), ("withContext", 1)):
        assert not ray.valid_query([ray.PROGRAM, {**expected[1], field: value}])
    expected[1]["filters"][1]["memcmp"]["offset"] = False
    assert not ray.valid_query(expected)


@pytest.mark.parametrize("damage", ["owner", "size", "discriminator", "stale", "page", "base", "quote",
                                    "address", "base_vault", "quote_vault", "creator", "encoding", "executable"])
def test_corrupt_account_rejected_by_both_paths(damage):
    rpc = Source()
    row = rpc.result["value"][0]
    account = row["account"]
    if damage == "owner":
        account["owner"] = TOKEN
    elif damage == "address":
        row["pubkey"] = key("unrelated")
    elif damage == "stale":
        rpc.result["context"]["slot"] = START - 1
    elif damage == "page":
        rpc.result["pageKey"] = "next"
    elif damage == "encoding":
        account["data"][1] = "base58"
    elif damage == "executable":
        account["executable"] = True
    else:
        data = bytearray(base64.b64decode(account["data"][0]))
        if damage == "size":
            data.pop()
        elif damage == "creator":
            data[333:365] = bytes(32)
        else:
            data[dict(discriminator=0, base=205, quote=237, base_vault=269, quote_vault=301)[damage]] ^= 1
        account["data"][0] = base64.b64encode(data).decode()
    assert ray.discover(MINT, START, rpc) == (None, "LAUNCHLAB_POOL_SOURCE_UNVERIFIED")
    with pytest.raises(ValueError):
        ray.decode_account(MINT, START, row["pubkey"], {**rpc.result, "value": account})


def test_absent_ambiguous_and_optional_replay():
    rpc = Source()
    rpc.result["value"] *= 2
    assert ray.discover(MINT, START, rpc) == (None, "AMBIGUOUS_LAUNCHLAB_POOL")
    rpc.result["value"] = []
    assert ray.discover(MINT, START, rpc) == (None, "MARKET_LAUNCH_ADDRESS_NOT_VERIFIED")
    rpc.can_read_optional = lambda *args, **kwargs: False
    rpc.call = lambda *args, **kwargs: pytest.fail("must skip unavailable optional read")
    assert ray.discover(MINT, START, rpc) == (None, "MARKET_LAUNCH_ADDRESS_NOT_VERIFIED")


def instruction(op, accounts, body, depth):
    code = sha256(("global:" + op).encode()).digest()[:8]
    return {"programId": ray.PROGRAM, "accounts": accounts, "data": _b58(code + body), "stackHeight": depth}


def balance(names, address, owner, raw, program):
    return {"accountIndex": names.index(address), "mint": MINT, "owner": owner, "programId": program,
            "uiTokenAmount": {"amount": str(raw), "decimals": 6}}


def transfer(depth, program, mint, source, dest, auth, value):
    return {"programId": program, "stackHeight": depth, "parsed": {"type": "transferChecked", "info": {
        "source": source, "destination": dest, "mint": mint, "authority": auth,
        "tokenAmount": {"amount": str(value), "decimals": 6}}}}


def transaction(op, *, trader=ALICE, nested=False, program=TOKEN, route=False):
    base, quote = key("user base"), key("user quote")
    router, recipient = key("router"), key("recipient")
    depth = 2 if nested else 1
    pre, post, children = [], [], []
    signers = {trader}
    if op.startswith("initialize"):
        signers = {ALICE, MINT}
        accounts = [ALICE, DEV, CONFIG, PLATFORM, AUTH, POOL, MINT, QUOTE, BASE, PAY]
        if op.endswith("2022"):
            accounts += [TOKEN_2022_PROGRAM, TOKEN, ray.SYSTEM, EVENT, ray.PROGRAM]
        else:
            md, _ = find_program_address([b"metadata", b58decode32(METAPLEX_PROGRAM), b58decode32(MINT)], METAPLEX_PROGRAM)
            accounts += [md, TOKEN, TOKEN, METAPLEX_PROGRAM, ray.SYSTEM, ray.RENT, EVENT, ray.PROGRAM]
        strings = (b"Ray", b"R", b"https://example.org")
        body = (bytes([6]) + b"".join(len(v).to_bytes(4, "little") + v for v in strings)
                + bytes([0]) + b"".join(n.to_bytes(8, "little") for n in (100000, 90000, 100)) + bytes([1]) + bytes(24))
        if op != "initialize":
            body += bytes([0])
        if op.endswith("2022"):
            body += bytes([1]) + (300).to_bytes(2, "little") + (100000).to_bytes(8, "little")
    else:
        accounts = [trader, AUTH, CONFIG, PLATFORM, POOL, base, quote, BASE, PAY, MINT, QUOTE, program, TOKEN, EVENT, ray.PROGRAM]
        buy = op.startswith("buy")
        amount = 100 if buy else 31
        paid = 25 if buy else 7
        first = paid if buy == op.endswith("in") else amount
        body = first.to_bytes(8, "little") + (110 if op.endswith("out") else 0).to_bytes(8, "little") + bytes(8)
        children = ([transfer(depth + 1, TOKEN, QUOTE, quote, PAY, trader, paid),
                     transfer(depth + 1, program, MINT, BASE, base, AUTH, amount)] if buy else
                    [transfer(depth + 1, program, MINT, base, BASE, trader, amount),
                     transfer(depth + 1, TOKEN, QUOTE, PAY, quote, AUTH, paid)])
    ix = instruction(op, accounts, body, depth)
    outer = {"programId": router, "stackHeight": 1, "accounts": accounts} if nested else ix
    names = list(dict.fromkeys([*accounts, router, recipient, ALICE]))
    if route:
        children.append(transfer(depth, program, MINT, base, recipient, trader, 97))
        signers = {ALICE}
        pre = [balance(names, base, trader, 0, program), balance(names, BASE, AUTH, 1800, program)]
        post = [balance(names, base, trader, 0, program), balance(names, BASE, AUTH, 1700, program),
                balance(names, recipient, ALICE, 94, program)]
    elif not op.startswith("initialize"):
        pre = [balance(names, base, trader, 100, program)]
        net = 97 if program == TOKEN_2022_PROGRAM else 100
        post = [balance(names, base, trader, 100 + net if buy else 69, program)]
    return {"transaction": {"message": {"accountKeys": [{"pubkey": n, "signer": n in signers} for n in names],
                                         "instructions": [outer]}},
            "meta": {"err": None, "preTokenBalances": pre, "postTokenBalances": post,
                     "innerInstructions": [{"index": 0, "instructions": [ix, *children] if nested else children}]}}


def read(tx):
    from mission_agent.meme.launch_flow import _opening_actions

    pool, _ = ray.discover(MINT, START, Source())
    tx["slot"] = START
    tx["transaction"]["signatures"] = ["launch"]
    return _opening_actions(tx, {"slot": START, "signature": "launch"}, MINT, POOL, pool)


@pytest.mark.parametrize("op", ["initialize", "initialize_v2", "initialize_with_token_2022"])
@pytest.mark.parametrize("nested", [True, False])
def test_create_uses_creator_not_fee_payer(op, nested):
    assert read(transaction(op, nested=nested)) == [("CREATE", DEV, None)]


@pytest.mark.parametrize("op", ["buy_exact_in", "buy_exact_out", "sell_exact_in", "sell_exact_out"])
@pytest.mark.parametrize("program", [TOKEN, TOKEN_2022_PROGRAM])
@pytest.mark.parametrize("nested", [True, False])
def test_trades_are_bound_to_both_transfers(op, program, nested):
    side = op.split("_")[0].upper()
    expected = (100 if program == TOKEN else 97) if side == "BUY" else 31
    assert read(transaction(op, nested=nested, program=program)) == [(side, ALICE, expected)]


def route_tx():
    return transaction("buy_exact_in", trader=pda(b"router authority"), nested=True, program=TOKEN_2022_PROGRAM, route=True)


def test_zero_balance_route_reports_credit_before_second_transfer_fee():
    assert read(route_tx()) == [("BUY", pda(b"router authority"), 97)]


@pytest.mark.parametrize("damage", [
    "vault", "payer_balance", "another_credit", "earlier_debit", "unparsed", "bad_destination", "wrong_mint",
    "wrong_authority", "missing_quote", "extra_leg", "larger_than_gross", "fee_decimals", "base_account_reassigned",
])
def test_unproven_or_ambiguous_forwarding_is_not_an_opening_buy(damage):
    tx = route_tx()
    meta = tx["meta"]
    group = meta["innerInstructions"][0]["instructions"]
    trade, quote, base, outgoing = group
    info = outgoing["parsed"]["info"]
    if damage == "vault":
        meta["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "1701"
    elif damage == "payer_balance":
        meta["preTokenBalances"].pop(0)
    elif damage == "another_credit":
        group.append({**base, "stackHeight": 2})
    elif damage == "earlier_debit":
        group.insert(0, group.pop())
    elif damage == "unparsed":
        group.append({"programId": TOKEN_2022_PROGRAM, "accounts": [info["source"]], "stackHeight": 2})
    elif damage == "bad_destination":
        info["destination"] = info["source"]
    elif damage == "wrong_mint":
        info["mint"] = QUOTE
    elif damage == "wrong_authority":
        info["authority"] = ALICE
    elif damage == "missing_quote":
        group.remove(quote)
    elif damage == "extra_leg":
        group.insert(1, dict(quote))
    elif damage == "larger_than_gross":
        info["tokenAmount"]["amount"] = "101"
    elif damage == "fee_decimals":
        info["tokenAmount"]["decimals"] = 5
    elif damage == "base_account_reassigned":
        meta["postTokenBalances"][0]["owner"] = ALICE
    with pytest.raises(OpeningEvidenceError, match=ray.UNKNOWN):
        read(tx)


def test_forwarding_multiple_debits_retains_known_change():
    tx = route_tx()
    group = tx["meta"]["innerInstructions"][0]["instructions"]
    info = group[-1]["parsed"]["info"]
    info["tokenAmount"]["amount"] = "44"
    group.append(transfer(2, TOKEN_2022_PROGRAM, MINT, info["source"], info["destination"], info["authority"], 46))
    tx["meta"]["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "7"
    assert read(tx) == [("BUY", info["authority"], 97)]


@pytest.mark.parametrize("nested", [True, False])
def test_unsigned_regular_key_cannot_become_a_cpi_authority(nested):
    from mission_agent.meme.holder_ranks import on_ed25519_curve

    trader = next(k for k in map(key, ("trader", "bob", "carl", "dan", "ed", "fan", "greg")) if on_ed25519_curve(k))
    tx = transaction("buy_exact_in", trader=trader, nested=nested)
    for item in tx["transaction"]["message"]["accountKeys"]:
        item["signer"] = item["pubkey"] == ALICE
    with pytest.raises(OpeningEvidenceError, match=ray.UNKNOWN):
        read(tx)


@pytest.mark.parametrize("op", ["buy_exact_in", "sell_exact_out"])
@pytest.mark.parametrize("damage", [
    "pool_authority", "base_vault", "quote_vault", "platform", "config", "event", "program", "payment_owner",
    "duplicate_base", "sibling_transfer", "stack_jump", "wrong_decimals", "wrong_balance_program", "wrong_amount", "op",
])
def test_unrelated_legs_or_inconsistent_trade_identity_fail_closed(op, damage):
    tx = transaction(op, nested=True)
    group = tx["meta"]["innerInstructions"][0]["instructions"]
    ix = group[0]
    index = {"pool_authority": 1, "config": 2, "platform": 3, "base_vault": 7, "quote_vault": 8, "event": 13, "program": 14}
    quote, base = group[1:] if op.startswith("buy") else group[:0:-1]
    if damage in index:
        ix["accounts"][index[damage]] = ALICE
    elif damage == "payment_owner":
        quote["parsed"]["info"]["authority"] = PAY
    elif damage == "duplicate_base":
        group.append(dict(base))
    elif damage == "sibling_transfer":
        group[2]["stackHeight"] = 2
    elif damage == "stack_jump":
        group[1]["stackHeight"] = 4
    elif damage == "wrong_decimals":
        base["parsed"]["info"]["tokenAmount"]["decimals"] = 4
    elif damage == "wrong_balance_program":
        tx["meta"]["postTokenBalances"][0]["programId"] = TOKEN_2022_PROGRAM
    elif damage == "wrong_amount":
        quote["parsed"]["info"]["tokenAmount"]["amount"] = "0"
    elif damage == "op":
        ix["data"] = _b58(bytes(32))
    with pytest.raises(OpeningEvidenceError, match=ray.UNKNOWN):
        read(tx)
