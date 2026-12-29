"""Separate Token-2022 hook pool creation, swap and CPI proofs."""
import base64
from copy import deepcopy
from hashlib import sha256

import pytest

from mission_agent.meme import dbc_hook_opening as hook, dbc_opening as dbc
from mission_agent.meme.dbc_history_payment import PROGRAM, SYSTEM, _pda
from mission_agent.meme.holder_ranks import (
    LEGACY_TOKEN_PROGRAM as TOKEN, TOKEN_2022_PROGRAM as T22, _b58, b58decode32, find_program_address,
)
from mission_agent.meme.launch_flow import OpeningEvidenceError


def key(label):
    return _b58(sha256(label.encode()).digest())


MINT, QUOTE, CFG, DEV, BUYER, PAYER, HOOK = map(key, ("h-mint", "h-q", "h-config", "h-dev", "h-user", "h-payer", "h-hook"))
POOL, QV = dbc._pool_and_vault(MINT, QUOTE, CFG)
BV, AUTH, EVT = _pda(b"token_vault", MINT, POOL), _pda(b"pool_authority"), _pda(b"__event_authority")
EXTRA = find_program_address([b"extra-account-metas", b58decode32(MINT)], HOOK)[0]
A, B, FOREIGN = key("h-base-account"), key("h-payment"), key("h-unused")
EXEC = bytes.fromhex("692565c54bfb661a")
SYSVAR = "Sysvar1nstructions1111111111111111111111111"
SLOT = 63113


def account():
    raw = bytearray(424)
    raw[:8] = bytes.fromhex("eddbb8172abda923")
    raw[304] = 1
    for i, v in enumerate([CFG, PAYER, MINT, BV, QV]):
        raw[72 + 32*i:104 + 32*i] = b58decode32(v)
    return {"owner": PROGRAM, "data": [base64.b64encode(raw).decode(), "base64"]}


class RPC:
    def __init__(self):
        self.result = {"context": {"slot": SLOT}, "value": [{"pubkey": POOL, "account": account()}]}

    def call(self, method, params, ttl):
        assert method == "getProgramAccounts" and ttl == 60 and hook.valid_query(params)
        return self.result


def test_distinct_hook_filter_and_direct_decode():
    query = hook.pool_query(MINT, SLOT)
    assert hook.valid_query(query) and not dbc.valid_query(query)
    assert query[1]["filters"][1]["memcmp"] == {"offset": 0, "bytes": "gnXMCshfb9U"}
    assert not hook.valid_query(dbc.pool_query(MINT, SLOT))
    assert not hook.valid_query(hook.pool_query(MINT, False))
    query[1]["filters"][2]["memcmp"]["offset"] = 137
    assert not hook.valid_query(query)
    pool, reason = hook.discover(MINT, SLOT, RPC())
    assert reason is None and pool == hook.decode_account(MINT, SLOT, POOL, account())
    assert pool == dict(pool=POOL, mint=MINT, config=CFG, base_vault=BV, quote_vault=QV, slot=SLOT, hook=True)
    with pytest.raises(ValueError):
        dbc.decode_account(MINT, SLOT, POOL, account())


@pytest.mark.parametrize("bad", ["virtual", "mint", "vault", "kind", "size", "owner", "slot", "paging", "duplicate"])
def test_unproven_discovery(bad):
    rpc = RPC()
    record = rpc.result["value"][0]["account"]
    raw = bytearray(base64.b64decode(record["data"][0]))
    if bad == "virtual":
        raw[:8] = dbc.POOL
    elif bad in ("mint", "vault", "kind"):
        raw[{"mint": 136, "vault": 168, "kind": 304}[bad]] ^= 1
    elif bad == "size":
        raw.pop()
    elif bad == "owner":
        record["owner"] = TOKEN
    elif bad == "slot":
        rpc.result["context"]["slot"] -= 1
    elif bad == "paging":
        rpc.result["pageKey"] = "more"
    elif bad == "duplicate":
        rpc.result["value"] *= 2
    record["data"][0] = base64.b64encode(raw).decode()
    pool, reason = hook.discover(MINT, SLOT, rpc)
    assert not pool and reason == ("AMBIGUOUS_DBC_HOOK_POOL" if bad == "duplicate" else "DBC_HOOK_POOL_SOURCE_UNVERIFIED")


def ix(program, height, accounts, raw):
    return dict(programId=program, stackHeight=height, accounts=accounts, data=_b58(raw))


def parsed(program, height, kind, **info):
    return dict(programId=program, stackHeight=height, parsed={"type": kind, "info": info})


def args(side, nested=False, fee=0, mode=0):
    h = 2 if nested else 1
    names = [PROGRAM, CFG, AUTH, DEV, MINT, QUOTE, POOL, BV, QV, HOOK, PAYER, TOKEN, T22, SYSTEM, EVT, BUYER, A, B,
             EXTRA, FOREIGN, SYSVAR, key("router")]
    meta = {"preTokenBalances": [], "postTokenBalances": []}

    def balances(address, owner, mint, program, pre, post):
        for field, value in (("preTokenBalances", pre), ("postTokenBalances", post)):
            meta[field].append(dict(accountIndex=names.index(address), mint=mint, owner=owner, programId=program,
                                    uiTokenAmount={"amount": str(value), "decimals": 6}))

    if side == "CREATE":
        signers = {DEV, MINT, PAYER}
        acc = [CFG, AUTH, DEV, MINT, QUOTE, POOL, BV, QV, HOOK, PAYER, TOKEN, T22, SYSTEM, EVT, PROGRAM]
        data = bytes.fromhex("b60de9b12a918702") + b"".join(len(v).to_bytes(4, "little")+v for v in (b"mint", b"M", b""))
        children = [parsed(SYSTEM, h+1, "createAccount", newAccount=POOL, owner=PROGRAM, source=PAYER, space=424),
                    parsed(T22, h+1, "initializeTransferHook", mint=MINT, programId=HOOK, authority=AUTH)]
    else:
        signers = {BUYER}
        buy = side == "BUY"
        source, target, amount = (B, A, 17) if buy else (A, B, 89)
        acc = [AUTH, CFG, POOL, source, target, BV, QV, MINT, QUOTE, BUYER, T22, TOKEN, PROGRAM, EVT, PROGRAM,
               SYSVAR, HOOK, EXTRA, FOREIGN]
        in_max = amount + 1 if mode == 1 else amount
        values = (in_max, 0) if mode != 2 else ((89-fee if buy else 17), amount)
        data = (bytes.fromhex("b75d992818e6c297") + b"".join(v.to_bytes(8, "little") for v in values)
                + bytes([mode, 1, 0, 0, 0, 0, 3]))
        src, dst, actor = (BV, A, AUTH) if buy else (A, BV, BUYER)
        quote_src, quote_dst, quote_owner = (B, QV, BUYER) if buy else (QV, B, AUTH)
        quote = parsed(TOKEN, h+1, "transferChecked", source=quote_src, destination=quote_dst,
                       authority=quote_owner, mint=QUOTE, tokenAmount={"amount": "17", "decimals": 6})
        base = parsed(T22, h+1, "transferChecked", source=src, destination=dst, multisigAuthority=actor,
                      signers=[FOREIGN, EXTRA, HOOK], mint=MINT, tokenAmount={"amount": "89", "decimals": 6})
        execute = ix(HOOK, h+2, [src, MINT, dst, actor, EXTRA, FOREIGN], EXEC + (89).to_bytes(8, "little"))
        children = [quote, base, execute] if buy else [base, execute, quote]
        balances(A, BUYER, MINT, T22, 100, 189-fee if buy else 11)
        balances(BV, AUTH, MINT, T22, 500, 411 if buy else 589-fee)
        balances(QV, AUTH, QUOTE, TOKEN, 200, 217 if buy else 183)
    op = ix(PROGRAM, h, acc, data)
    outer = ix(key("router"), 1, acc, bytes(8)) if nested else op
    return (hook.decode_account(MINT, SLOT, POOL, account()), names, signers, [outer],
            {0: [op, *children] if nested else children}, meta)


@pytest.mark.parametrize("nested", [False, True])
def test_creation_uses_original_creator_not_snapshot_creator_or_payer(nested):
    assert hook.actions(*args("CREATE", nested)) == [("CREATE", DEV, None)]


@pytest.mark.parametrize("side", ["BUY", "SELL"])
@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("fee", [0, 2])
@pytest.mark.parametrize("mode", [0, 1, 2])
def test_action_uses_executed_legs_and_net_base_credit(side, nested, fee, mode):
    assert hook.actions(*args(side, nested, fee, mode)) == [(side, BUYER, 89-fee if side == "BUY" else 89)]


@pytest.mark.parametrize("bad", ["standard", "missing_hook", "wrong_cfg", "malformed", "wrong_vault", "unsigned",
                                  "wrong_program", "hook_mismatch", "missing_pool_create"])
def test_creation_must_bind_hook_and_mint(bad):
    case = args("CREATE")
    pool, names, signers, outer, grouped, _ = case
    create = outer[0]
    if bad == "standard":
        create["data"] = _b58(dbc.CREATE_2022 + bytes(12))
    elif bad == "missing_hook":
        create["accounts"].pop(8)
    elif bad == "wrong_cfg":
        create["accounts"][0] = FOREIGN
    elif bad == "malformed":
        create["data"] = _b58(hook.CREATE + bytes(11))
    elif bad == "wrong_vault":
        create["accounts"][6] = FOREIGN
    elif bad == "unsigned":
        signers.remove(MINT)
    elif bad == "wrong_program":
        create["accounts"][11] = TOKEN
    elif bad == "hook_mismatch":
        grouped[0][1]["parsed"]["info"]["programId"] = FOREIGN
    elif bad == "missing_pool_create":
        grouped[0].pop(0)
    with pytest.raises(OpeningEvidenceError):
        hook.actions(*case)


@pytest.mark.parametrize("bad", ["wrong_pool_kind", "pool", "count", "slice", "unused", "mint", "wrong_authority",
                                  "wrong_swap", "program", "grant", "hook_program", "hook_accounts", "hook_amount",
                                  "sibling", "quote", "missing", "amount", "duplicate", "net", "hook_data", "stack", "bad_program", "bad_scale", "token_amount", "wrong_limit"])
def test_trade_must_bind_hook_cpi_and_both_legs(bad):
    case = args("BUY", nested=True)
    pool, _, _, _, grouped, meta = case
    group = grouped[0]
    swap, quote, base, execute = group
    info = base["parsed"]["info"]
    if bad == "wrong_pool_kind":
        pool.pop("hook")
    elif bad == "pool":
        pool["quote_vault"] = FOREIGN
    elif bad in ("count", "slice", "unused", "amount"):
        data = bytearray(hook.SWAP + (17).to_bytes(8, "little") + bytes(9) + bytes([1, 0, 0, 0, 0, 3]))
        data[{"count": 25, "slice": 29, "unused": 30, "amount": 8}[bad]] ^= 2
        swap["data"] = _b58(data)
    elif bad == "mint":
        swap["accounts"][7] = FOREIGN
    elif bad == "wrong_authority":
        swap["accounts"][0] = FOREIGN
    elif bad == "wrong_swap":
        swap["data"] = _b58(dbc.SWAP2 + bytes(17))
    elif bad == "program":
        swap["accounts"][10] = TOKEN
    elif bad == "grant":
        info["multisigAuthority"] = BUYER
    elif bad == "hook_program":
        execute["programId"] = FOREIGN
    elif bad == "hook_accounts":
        execute["accounts"][4] = FOREIGN
    elif bad == "hook_amount":
        execute["data"] = _b58(EXEC + (93).to_bytes(8, "little"))
    elif bad == "sibling":
        execute["stackHeight"] = 3
    elif bad == "quote":
        quote["parsed"]["info"]["tokenAmount"]["amount"] = "0"
    elif bad == "missing":
        group.pop()
    elif bad == "token_amount":
        info["tokenAmount"]["amount"] = "17"
    elif bad == "duplicate":
        group.append(deepcopy(quote))
    elif bad == "net":
        meta["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "190"
    elif bad == "hook_data":
        execute["data"] = _b58(bytes(16))
    elif bad == "bad_program":
        meta["preTokenBalances"][1]["programId"] = TOKEN
    elif bad == "bad_scale":
        quote["parsed"]["info"]["tokenAmount"]["decimals"] = 8
    elif bad == "wrong_limit":
        swap["data"] = _b58(hook.SWAP + (86).to_bytes(8, "little") + (17).to_bytes(8, "little")
                            + bytes([2, 1, 0, 0, 0, 0, 3]))
    elif bad == "stack":
        execute["stackHeight"] = 5
    with pytest.raises(OpeningEvidenceError):
        hook.actions(*case)


def test_revoked_hook_still_requires_plain_token_2022_payments():
    case = args("BUY")
    _, _, _, outer, grouped, _ = case
    swap = outer[0]
    swap["data"] = _b58(hook.SWAP + (17).to_bytes(8, "little") + bytes(13))
    swap["accounts"] = swap["accounts"][:15]
    info = grouped[0][1]["parsed"]["info"]
    info["authority"] = info.pop("multisigAuthority")
    del info["signers"]
    with pytest.raises(OpeningEvidenceError):
        hook.actions(*case)
    grouped[0].pop()
    assert hook.actions(*case) == [("BUY", BUYER, 89)]


def test_history_replay_does_not_issue_a_missing_optional_query():
    rpc = RPC()
    rpc.can_read_optional = lambda *a, **kw: False
    rpc.call = lambda *a, **kw: pytest.fail("old report must not acquire a hook query")
    assert hook.discover(MINT, SLOT, rpc) == (None, hook.ABSENT)


def routed_buy_with_close_authority(*, forward=False):
    # A router creates the buyer's ATA and delegates only the right to reclaim
    # its rent. There is no pre-balance for that ATA in this transaction.
    case = args("BUY", nested=True, fee=2)
    _, _, _, _, grouped, meta = case
    del meta["preTokenBalances"][0]
    meta["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "47" if forward else "87"
    grouped[0][:0] = [
        parsed(T22, 2, "initializeAccount3", account=A, mint=MINT, owner=BUYER),
        parsed(T22, 2, "setAuthority", account=A, authorityType="closeAccount",
               authority=BUYER, newAuthority=PAYER),
    ]
    if forward:
        grouped[0].append(parsed(T22, 2, "transferChecked", source=A, destination=FOREIGN,
                                 authority=BUYER, mint=MINT, tokenAmount={"amount": "40", "decimals": 6}))
    return case


@pytest.mark.parametrize("forward", [False, True])
@pytest.mark.parametrize("new_authority", [None, PAYER])
def test_close_authority_grant_or_revocation_preserves_net_credit(forward, new_authority):
    case = routed_buy_with_close_authority(forward=forward)
    case[4][0][1]["parsed"]["info"]["newAuthority"] = new_authority
    assert hook.actions(*case) == [("BUY", BUYER, 87)]


@pytest.mark.parametrize("forward", [False, True])
@pytest.mark.parametrize("bad", ["owner", "wrong_program", "missing", "unknown", "invalid", "second_credit"])
def test_close_authority_is_not_an_owner_or_balance_exemption(forward, bad):
    case = routed_buy_with_close_authority(forward=forward)
    group = case[4][0]
    info = group[1]["parsed"]["info"]
    if bad == "owner":
        info["authorityType"] = "accountOwner"
    elif bad == "wrong_program":
        group[1]["programId"] = TOKEN
    elif bad == "missing":
        del info["newAuthority"]
    elif bad == "unknown":
        info["authorityType"] = "unknown"
    elif bad == "invalid":
        info["authority"] = "invalid"
    else:
        group.append(parsed(T22, 2, "transferChecked", source=FOREIGN, destination=A, authority=PAYER,
                            mint=MINT, tokenAmount={"amount": "1", "decimals": 6}))
    with pytest.raises(OpeningEvidenceError):
        hook.actions(*case)
