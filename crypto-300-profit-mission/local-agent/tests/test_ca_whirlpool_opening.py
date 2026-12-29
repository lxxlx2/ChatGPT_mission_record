"""Orca trading-pool windows. No synthetic links to a mint's original launch."""
import base64
from hashlib import sha256

import pytest

from mission_agent.meme import whirlpool_opening as whirl
from mission_agent.meme.holder_ranks import (
    LEGACY_TOKEN_PROGRAM as SPL, TOKEN_2022_PROGRAM as EXT, _b58, b58decode32, find_program_address,
)
from mission_agent.meme.launch_flow import OpeningEvidenceError, _opening_actions, collect_launch_flow
from mission_agent.meme.pool_programs import WHIRLPOOL


def key(name):
    return _b58(sha256(name.encode()).digest())


def pda(seed, *keys):
    parts = [b58decode32(x) if isinstance(x, str) else x for x in keys]
    return find_program_address([seed, *parts], WHIRLPOOL)


A, B, C = sorted(map(key, ("one", "two", "three")), key=b58decode32)
VA, VB, UA, UB, USER, CONFIG, INITIATOR = map(key, ("va", "vb", "ua", "ub", "wallet", "config", "payer"))
TICKS = [key("tick-" + str(i)) for i in range(6)]
RENT = "SysvarRent111111111111111111111111111111111"
MEMO = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
SYSTEM = "1" * 32
PRICE = (2**64).to_bytes(16, "little")


def account(adaptive=False):
    tier = (1025 if adaptive else 8).to_bytes(2, "little")
    address, bump = pda(b"whirlpool", CONFIG, A, B, tier)
    raw = bytearray(653)
    raw[:8] = sha256(b"account:Whirlpool").digest()[:8]
    for offset, value in [(8, CONFIG), (101, A), (133, VA), (181, B), (213, VB)]:
        raw[offset:offset + 32] = b58decode32(value)
    raw[40:45] = bytes([bump, 8, 0]) + tier
    return address, {"owner": WHIRLPOOL, "executable": False, "data": [base64.b64encode(raw).decode(), "base64"]}


ADDRESS, ACCOUNT = account()
ORACLE = pda(b"oracle", ADDRESS)[0]


def oriented(mint=B, adaptive=False):
    address, info = account(adaptive)
    result = whirl.decode_account(mint, 1149, address, info)
    assert result and result["pool"] == address
    assert result["base_vault"] == (VA if mint == A else VB)
    return result


def ix(accounts, data, height=1):
    return dict(programId=WHIRLPOOL, accounts=accounts, data=_b58(data), stackHeight=height)


def receipt(top, signers, inner=(), balances=()):
    keys = list(dict.fromkeys(k for op in (top, *inner) for k in [op["programId"], *op.get("accounts", [])]))
    keys.extend(k for k in (A, B, C) if k not in keys)
    message = {"accountKeys": [dict(pubkey=k, signer=k in signers) for k in keys], "instructions": [top]}
    meta = dict(err=None, preTokenBalances=[], postTokenBalances=[],
                innerInstructions=[dict(index=0, instructions=list(inner))])
    for acct, mint, program, owner, before, after in balances:
        for phase, value in [("pre", before), ("post", after)]:
            if value is not None:
                meta[phase + "TokenBalances"].append(dict(accountIndex=keys.index(acct), owner=owner, mint=mint,
                                                        programId=program, uiTokenAmount=dict(amount=str(value), decimals=6)))
    return dict(slot=1040, meta=meta, transaction=dict(signatures=["tx"], message=message))


def parse(tx, mint=B, adaptive=False):
    pool = oriented(mint, adaptive)
    return _opening_actions(tx, {"signature": "tx", "slot": 1040}, mint, pool["pool"], pool)


def create(kind):
    adaptive = kind == "adaptive"
    address, _ = account(adaptive)
    tier = (1025 if adaptive else 8).to_bytes(2, "little")
    fee = pda(b"fee_tier", CONFIG, tier)[0]
    accounts = [CONFIG, A, B]
    signers = [INITIATOR, VA, VB]
    if kind == "legacy":
        accounts.extend([INITIATOR, address, VA, VB, fee, SPL])
        data = bytes.fromhex("5fb40aac54aee82800") + tier + PRICE
    else:
        accounts.extend([pda(b"token_badge", CONFIG, m)[0] for m in (A, B)] + [INITIATOR])
        if adaptive:
            accounts.extend([USER, address, pda(b"oracle", address)[0]])
            signers.append(USER)
            data = bytes.fromhex("8f5e604cac7c77c7") + PRICE + bytes([1]) + (6000).to_bytes(8, "little")
        else:
            accounts.append(address)
            data = bytes.fromhex("cf2d57f21b3fcc43") + tier + PRICE
        accounts.extend([VA, VB, fee, SPL, EXT])
    return receipt(ix(accounts + [SYSTEM, RENT], data), signers)


@pytest.mark.parametrize("kind", ["legacy", "v2", "adaptive"])
@pytest.mark.parametrize("mint", [A, B])
def test_pool_creation_bound_to_config_tier_vaults_and_signers(kind, mint):
    tx = create(kind)
    assert parse(tx, mint, kind == "adaptive") == [("CREATE", INITIATOR, None)]
    for k in tx["transaction"]["message"]["accountKeys"]:
        if k["pubkey"] == VA:
            k["signer"] = False
    with pytest.raises(OpeningEvidenceError):
        parse(tx, mint, kind == "adaptive")


@pytest.mark.parametrize("offset", [0, 9, 40, 43, 101, 181])
def test_invalid_discriminator_config_pda_or_mint(offset):
    address, info = account()
    raw = bytearray(base64.b64decode(info["data"][0]))
    raw[offset] ^= 1
    info["data"][0] = base64.b64encode(raw).decode()
    assert whirl.decode_account(A, 1149, address, info) is None


def test_foreign_and_untrusted_pool():
    assert whirl.decode_account(C, 1149, ADDRESS, ACCOUNT) is None
    assert whirl.decode_account(A, True, ADDRESS, ACCOUNT) is None
    assert whirl.decode_account(A, 1149, ADDRESS, dict(ACCOUNT, executable=True)) is None
    assert whirl.decode_account(A, 1149, ADDRESS, dict(ACCOUNT, owner=USER)) is None


def transfer(src, dst, owner, mint, amount, program=SPL, height=2):
    info = dict(source=src, destination=dst, authority=owner)
    if mint:
        info.update(mint=mint, tokenAmount=dict(amount=str(amount), decimals=6))
    else:
        info["amount"] = str(amount)
    return dict(programId=program, stackHeight=height,
                parsed=dict(type="transferChecked" if mint else "transfer", info=info))


def swap(*, legacy=False, nested=False, wallet=USER, program=EXT):
    price = (17).to_bytes(8, "little") + bytes(24) + bytes([1, 1])
    if legacy:
        program = SPL
        accounts = [SPL, wallet, ADDRESS]
        data = bytes.fromhex("f8c69e91e17587c8") + price
    else:
        accounts = [SPL, program, MEMO, wallet, ADDRESS, A, B]
        data = bytes.fromhex("2b04ed0b1ac91e62") + price + b"\x00"
    top = ix(accounts + [UA, VA, UB, VB, *TICKS[:3], ORACLE], data, 1 + nested)
    legs = [transfer(UA, VA, wallet, None if legacy else A, 17, SPL, 2 + nested),
            transfer(VB, UB, ADDRESS, None if legacy else B, 30, program, 2 + nested)]
    balances = [(UA, A, SPL, wallet, 40, 23), (VA, A, SPL, ADDRESS, 100, 117),
                (UB, B, program, wallet, 2, 31 if program == EXT else 32), (VB, B, program, ADDRESS, 60, 30)]
    if nested:
        legs.insert(0, top)
        top = dict(programId=key("router"), stackHeight=1)
    return receipt(top, [wallet], legs, balances)


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("nested", [False, True])
def test_raw_transfers_and_checked_net_credit_both_orientations(legacy, nested):
    tx = swap(legacy=legacy, nested=nested)
    assert parse(tx) == [("BUY", USER, 30 if legacy else 29)]
    assert parse(tx, A) == [("SELL", USER, 17)]


@pytest.mark.parametrize("corrupt", ["vault", "mint", "memo", "authority", "owner", "missing", "extra",
                                      "decimal", "amount", "unknown", "depth", "wrong-pool", "unsigned"])
def test_malformed_swap_does_not_supply_buyers(corrupt):
    tx = swap()
    meta = tx["meta"]
    legs = meta["innerInstructions"][0]["instructions"]
    info = legs[-1]["parsed"]["info"]
    top = tx["transaction"]["message"]["instructions"][0]
    if corrupt == "vault":
        info["source"] = VA
    elif corrupt == "mint":
        info["mint"] = A
    elif corrupt == "memo":
        top["accounts"][2] = USER
    elif corrupt == "authority":
        info["authority"] = USER
    elif corrupt == "owner":
        meta["postTokenBalances"][2]["owner"] = A
    elif corrupt == "missing":
        legs.pop()
    elif corrupt == "extra":
        legs += [legs[1]]
    elif corrupt == "decimal":
        info["tokenAmount"]["decimals"] = 7
    elif corrupt == "amount":
        info["tokenAmount"]["amount"] = "28"
    elif corrupt == "unknown":
        top["data"] = _b58(b"unsigned")
    elif corrupt == "depth":
        legs[1]["stackHeight"] = 3
    elif corrupt == "wrong-pool":
        top["accounts"][4], top["accounts"][7] = UA, ADDRESS
    else:
        for k in tx["transaction"]["message"]["accountKeys"]:
            k["signer"] = False
    with pytest.raises(OpeningEvidenceError):
        parse(tx)


def test_liquidity_operations_and_other_pools_are_not_trades():
    for op in ("851d59df45eeb00a", "cf755fbfe5b4e20f"):
        assert parse(receipt(ix([ADDRESS, VA, VB], bytes.fromhex(op)), [USER])) == []
    assert parse(receipt(ix([USER, VA, VB], b"unsigned"), [USER])) == []


@pytest.mark.parametrize("legacy", [False, True])
def test_empty_route_probes_never_count_as_purchases(legacy):
    tx = swap(nested=True, legacy=legacy)
    frame = tx["meta"]["innerInstructions"][0]["instructions"]
    for index in (1, 2):
        info = frame[index]["parsed"]["info"]
        (info if legacy else info["tokenAmount"])["amount"] = "0"
        if index == 1:
            with pytest.raises(OpeningEvidenceError):
                parse(tx)
    assert parse(tx) == []
    frame[2]["parsed"]["info"]["authority"] = USER
    with pytest.raises(OpeningEvidenceError):
        parse(tx)
