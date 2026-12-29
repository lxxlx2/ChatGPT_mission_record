"""DLMM IDL vectors and end-to-end pool-only opening fixtures."""
import base64
import hashlib

import pytest

from mission_agent.meme import dlmm_opening as dlmm
from mission_agent.meme import launch_flow
from mission_agent.meme.holder_ranks import _b58, b58decode32, find_program_address


def key(name):
    return _b58(hashlib.sha256(("dlmm-" + name).encode()).digest())


PAIR, X, Y, OWNER, PAYER, SRC, DST, EXTRA = map(key, "pair x y user funder in out extra".split())
TOKEN = dlmm.LEGACY_TOKEN_PROGRAM
T22 = dlmm.TOKEN_2022_PROGRAM
PROGRAM = dlmm.PROGRAM
RX, RY = (find_program_address([b58decode32(PAIR), b58decode32(m)], PROGRAM)[0] for m in (X, Y))
ORACLE = find_program_address([b"oracle", b58decode32(PAIR)], PROGRAM)[0]
EVENT = find_program_address([b"__event_authority"], PROGRAM)[0]
BASE = [PAIR, PROGRAM, X, Y, RX, RY, ORACLE, EXTRA, PAYER]
CREATE = {
    "2d9aedd2dd0fa65c": (14, BASE + [TOKEN, dlmm.SYSTEM, dlmm.RENT]),
    "493b2478ed536cc6": (108, BASE + [PROGRAM, PROGRAM, T22, TOKEN, dlmm.SYSTEM]),
    "2e2729876fb7c840": (83, BASE + [TOKEN, dlmm.SYSTEM, DST]),
    "f349817e3313f16b": (83, BASE + [PROGRAM, PROGRAM, T22, TOKEN, dlmm.SYSTEM, DST]),
}
SWAPS = [
    ("f8c69e91e17587c8", False), ("414b3f4ceb5b5b88", True),
    ("fa49652126cf4bb8", False), ("2bd7f784893cf351", True),
    ("38ade6d0ade49ccd", False), ("4a62c0d6b1334b33", True),
]


def account(corrupt=None):
    raw = bytearray(904)
    raw[:8] = bytes.fromhex("210b3162b565b10d")
    for pos, address in zip((88, 120, 152, 184, 552), (X, Y, RX, RY, ORACLE)):
        raw[pos:pos + 32] = b58decode32(address)
    if corrupt is not None:
        raw[corrupt] ^= 1
    return dict(owner=PROGRAM, executable=False, data=[base64.b64encode(raw).decode(), "base64"])


def pool(mint=X):
    return dlmm.decode_account(mint, 101, PAIR, account())


def ix(keys, raw, height=1):
    return dict(programId=PROGRAM, data=_b58(raw), accounts=keys, stackHeight=height)


def parsed(program, kind, height=2, **info):
    return dict(programId=program, parsed=dict(type=kind, info=info), stackHeight=height)


def token(amount):
    return dict(amount=str(amount), decimals=6)


def move(program, source, destination, mint, authority, amount, height=2):
    return parsed(program, "transferChecked", height, source=source, destination=destination,
                  authority=authority, mint=mint, tokenAmount=token(amount))


def transaction(outer, inner, balances=(), slot=55, signature="tx", signers=(OWNER, PAYER)):
    names = list(dict.fromkeys([*signers, *outer.get("accounts", []), X, Y, PAIR, SRC, DST, RX, RY,
                               *[a for i in inner for a in i.get("accounts", [])]]))
    keys = [dict(pubkey=a, signer=a in signers) for a in names]

    def snapshot(n):
        return [dict(accountIndex=names.index(a), mint=m, owner=w, programId=p,
                     uiTokenAmount=token(amounts[n]))
                for a, m, w, p, *amounts in balances if amounts[n] is not None]

    return dict(slot=slot, transaction=dict(signatures=[signature], message=dict(
        accountKeys=keys, instructions=[outer])), meta=dict(err=None, preTokenBalances=snapshot(0),
        postTokenBalances=snapshot(1), innerInstructions=[dict(index=0, instructions=inner)]))


def read(tx, mint=X):
    row = dict(slot=tx["slot"], signature=tx["transaction"]["signatures"][0])
    return launch_flow._opening_actions(tx, row, mint, PAIR, pool(mint))


def create(code="493b2478ed536cc6", **kw):
    size, keys = CREATE[code]
    return transaction(ix(keys + [EVENT, PROGRAM], bytes.fromhex(code) + bytes(size - 8)), [], **kw)


def swap(spec=SWAPS[1], *, sell_x=False, nested=False, temporary=False, fee=0, shared=False, **kw):
    code, v2 = spec
    px = T22 if v2 else TOKEN
    height = 3 if nested else 2
    left, right = (X, RX, px), (Y, RY, TOKEN)
    (im, iv, ip), (om, ov, op) = (left, right) if sell_x else (right, left)
    keys = [PAIR, PROGRAM, RX, RY, SRC, DST, X, Y, ORACLE, PROGRAM, OWNER, px, TOKEN]
    keys += ([dlmm.MEMO] if v2 else []) + [EVENT, PROGRAM]
    limits = (200).to_bytes(8, "little")
    limits += b"\0\x0a\0" if spec in SWAPS[-2:] else (125 if spec in SWAPS[2:4] else 90).to_bytes(8, "little")
    command = ix(keys, bytes.fromhex(code) + limits + (bytes(4) if v2 else b""), height - 1)
    inner = [move(ip, SRC, iv, im, OWNER, 200, height), move(op, ov, DST, om, PAIR, 125, height)]
    if nested:
        inner.insert(0, command)
        command = dict(programId=EXTRA, stackHeight=1)
    extra = 60 if shared else 0
    if shared:
        inner.append(move(op, EXTRA, DST, om, OWNER, extra, 2))
    if temporary:
        assert nested
        inner.insert(0, parsed(op, "initializeAccount3", account=DST, mint=om, owner=OWNER))
        inner.extend([move(op, DST, EXTRA, om, OWNER, 125 - fee + extra),
                      parsed(op, "closeAccount", account=DST, owner=OWNER)])
    balances = [(iv, im, PAIR, ip, 3000, 3200), (ov, om, PAIR, op, 500, 375),
                (SRC, im, OWNER, ip, 200, 0)]
    if not temporary:
        balances.append((DST, om, OWNER, op, 17, 17 + 125 - fee + extra))
    return transaction(command, inner, balances, **kw)


def test_pair_both_orientations_and_verified_reserves():
    assert (pool()["base_vault"], pool()["quote_vault"], pool()["target_is_x"]) == (RX, RY, True)
    assert (pool(Y)["base_vault"], pool(Y)["quote_vault"], pool(Y)["target_is_x"]) == (RY, RX, False)
    assert dlmm.decode_account(EXTRA, 101, PAIR, account()) is None
    assert dlmm.decode_account(X, 101, EXTRA, account()) is None
    assert dlmm.decode_account(X, 101, PAIR, dict(account(), owner=EXTRA)) is None
    assert dlmm.decode_account(X, True, PAIR, account()) is None
    for offset in (0, 88, 120, 152, 184, 552):
        assert dlmm.decode_account(X, 101, PAIR, account(offset)) is None


@pytest.mark.parametrize("code", CREATE)
def test_initialize_variants(code):
    tx = create(code)
    assert read(tx) == [("CREATE", PAYER, None)]
    tx["transaction"]["message"]["accountKeys"][1]["signer"] = False
    with pytest.raises(launch_flow.OpeningEvidenceError):
        read(tx)


@pytest.mark.parametrize("legacy", [True, False])
def test_permissioned_pair(legacy):
    keys = [OWNER, *BASE[:7], PAYER]
    keys += ([PROGRAM, PROGRAM, T22, TOKEN, dlmm.SYSTEM, dlmm.RENT] if legacy else
             [EXTRA, OWNER, PROGRAM, PROGRAM, T22, TOKEN, dlmm.SYSTEM])
    data = bytes.fromhex("6c66d555fb033515") + bytes(12 if legacy else 14)
    assert read(transaction(ix(keys + [EVENT, PROGRAM], data), [])) == [("CREATE", PAYER, None)]


@pytest.mark.parametrize("spec", SWAPS)
@pytest.mark.parametrize("nested", [True, False])
@pytest.mark.parametrize("sell_x", [True, False])
def test_two_sides_inner_outer_all_swaps(spec, nested, sell_x):
    tx = swap(spec, sell_x=sell_x, nested=nested)
    assert read(tx, X if sell_x else Y) == [("SELL", OWNER, 200)]
    assert read(tx, Y if sell_x else X) == [("BUY", OWNER, 125)]


def test_closed_account_and_transfer_fees():
    tx = swap(nested=True, temporary=True, fee=3)
    inner = tx["meta"]["innerInstructions"][0]["instructions"]
    assert read(tx) == [("BUY", OWNER, 122)]
    change = parsed(T22, "setAuthority", account=DST, authority=OWNER,
                    authorityType="closeAccount", newAuthority=EXTRA)
    inner.insert(1, change)
    assert read(tx) == [("BUY", OWNER, 122)]
    change["parsed"]["info"]["authorityType"] = "accountOwner"
    with pytest.raises(launch_flow.OpeningEvidenceError):
        read(tx)


def test_multiple_inbound_fills_never_allocate_unknown_fees():
    assert read(swap(nested=True, shared=True)) == [("BUY", OWNER, 125)]
    assert read(swap(nested=True, shared=True, fee=3)) == [("BUY", OWNER, None)]
    assert read(swap(nested=True, shared=True, fee=3, temporary=True)) == [("BUY", OWNER, None)]


def test_lp_position_not_a_trade_unknown_discriminator_not_a_zero():
    assert read(transaction(ix([PAIR], bytes.fromhex("b59d59438fb63448")), [])) == []
    with pytest.raises(launch_flow.OpeningEvidenceError):
        read(transaction(ix([PAIR], bytes(8)), []))


@pytest.mark.parametrize("case", ["owner", "decimals", "absent", "vault", "sibling", "malformed", "user", "program"])
def test_broken_buy_evidence(case):
    tx = swap(nested=True)
    inner = tx["meta"]["innerInstructions"][0]["instructions"]
    if case == "owner":
        tx["meta"]["preTokenBalances"][0]["owner"] = OWNER
    if case == "decimals":
        inner[2]["parsed"]["info"]["tokenAmount"]["decimals"] = 9
    if case == "absent":
        inner.pop()
    if case == "vault":
        inner[0]["accounts"][2] = EXTRA
    if case == "sibling":
        inner[2]["stackHeight"] = 2
    if case == "malformed":
        inner[0]["data"] = _b58(bytes.fromhex("414b3f4ceb5b5b88"))
    if case == "user":
        inner[0]["accounts"][10] = PAYER
    if case == "program":
        inner[2]["programId"] = TOKEN
    with pytest.raises(launch_flow.OpeningEvidenceError):
        read(tx)


def test_selected_pool_window_journals_ambiguous_amount_without_losing_buyer():
    txs = {"start": create(slot=30, signature="start"),
           "trade": swap(nested=True, shared=True, fee=1, slot=33, signature="trade")}

    class Rpc:
        def call(self, method, params, ttl):
            if method == "getMultipleAccounts":
                assert params[0] == [PAIR]
                return {"context": {"slot": 65}, "value": [account()]}
            if method == "getSignaturesForAddress":
                assert params[0] == PAIR
                if "before" in params[1]:
                    return []
                return [{"signature": k, "slot": txs[k]["slot"], "err": None} for k in reversed(txs)]
            assert method == "getTransaction"
            return txs[params[0]]

    out = launch_flow.collect_launch_flow(X, Rpc(), launch={"pump": {"slot": 50}}, opening_pool=PAIR)
    assert out["opening_scope"] == "POOL" and out["status"] == "OK"
    assert out["creator"] == PAYER and out["sniper_window"]["owners"] == [OWNER]
    assert out["summary"]["first_buyers"]["count"] == 1
    assert out["summary"]["first_buyers"]["bought_raw"] is None
    assert out["buyers"][0]["bought_raw"] is None


@pytest.mark.parametrize("selling", [False, True])
def test_payer_rebate_is_not_a_third_fill(selling):
    tx = swap(nested=True, sell_x=selling)
    children = tx["meta"]["innerInstructions"][0]["instructions"]
    children[0]["accounts"][9] = SRC
    mint, vault, program = (X, RX, T22) if selling else (Y, RY, TOKEN)
    fee = move(program, vault, SRC, mint, PAIR, 2, height=3)
    children.insert(2, fee)
    for b in tx["meta"]["postTokenBalances"]:
        keys = tx["transaction"]["message"]["accountKeys"]
        account = keys[b["accountIndex"]]["pubkey"]
        if account in (SRC, vault):
            b["uiTokenAmount"] = token(2 if account == SRC else 3198)
    assert read(tx) == ([("SELL", OWNER, 200)] if selling else [("BUY", OWNER, 125)])
    info = fee["parsed"]["info"]
    for field, bad in (("mint", EXTRA), ("authority", OWNER), ("source", DST),
                       ("destination", EXTRA), ("tokenAmount", token(200))):
        old = info[field]
        info[field] = bad
        with pytest.raises(launch_flow.OpeningEvidenceError):
            read(tx)
        info[field] = old


def test_spl_batch_account_lifetime_bound_to_token_program():
    tx = swap(nested=True, temporary=True, fee=4)
    inner = tx["meta"]["innerInstructions"][0]["instructions"]
    for i in (0, -1):
        inner[i] = parsed(T22, "batch", instructions=[inner[i]["parsed"]])
    assert read(tx) == [("BUY", OWNER, 121)]
    inner[0]["programId"] = EXTRA
    with pytest.raises(launch_flow.OpeningEvidenceError):
        read(tx)


@pytest.mark.parametrize("selling", [False, True])
def test_output_rebate_is_not_part_of_the_fill(selling):
    tx = swap(nested=True, sell_x=selling)
    children = tx["meta"]["innerInstructions"][0]["instructions"]
    children[0]["accounts"][9] = DST
    mint, vault, program = (Y, RY, TOKEN) if selling else (X, RX, T22)
    fee = move(program, vault, DST, mint, PAIR, 3, height=3)
    children.insert(2, fee)
    for b in tx["meta"]["postTokenBalances"]:
        keys = tx["transaction"]["message"]["accountKeys"]
        account = keys[b["accountIndex"]]["pubkey"]
        if account in (DST, vault):
            b["uiTokenAmount"] = token(145 if account == DST else 372)
    assert read(tx) == ([("SELL", OWNER, 200)] if selling else [("BUY", OWNER, 125)])
    fee["parsed"]["info"]["authority"] = OWNER
    with pytest.raises(launch_flow.OpeningEvidenceError):
        read(tx)


@pytest.mark.parametrize("pad", [4, 28])
def test_swap2_padded_router_buffer_keeps_both_legs_and_rejects_unknown_tail(pad):
    tx = swap(nested=True)
    ix = tx["meta"]["innerInstructions"][0]["instructions"][0]
    command = launch_flow._instruction_data(ix["data"])
    ix["data"] = _b58(command + bytes(pad))
    assert read(tx) == [("BUY", OWNER, 125)]
    ix["data"] = _b58(command + bytes(pad - 1) + b"\1")
    with pytest.raises(launch_flow.OpeningEvidenceError):
        read(tx)
