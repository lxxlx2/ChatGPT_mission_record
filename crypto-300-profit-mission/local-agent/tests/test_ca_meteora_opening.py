"""New DBC opening evidence, through the same collector used by full and opening jobs."""
import base64
from copy import deepcopy
from hashlib import sha256

import pytest

from mission_agent.meme import dbc_opening as dbc
from mission_agent.meme.dbc_history_payment import PROGRAM, SYSTEM, _pda
from mission_agent.meme.holder_ranks import (
    LEGACY_TOKEN_PROGRAM as TOKEN, TOKEN_2022_PROGRAM, _b58, b58decode32, find_program_address,
)
from mission_agent.meme.launch_flow import collect_launch_flow
from mission_agent.meme.launch_identity import METAPLEX_PROGRAM


def key(label):
    return _b58(sha256(label.encode()).digest())


MINT, QUOTE, CONFIG, DEV, ALICE, BOB = map(key, ("DBC-05", "quote", "config", "creator", "trader-a", "trader-b"))
AUTH = _pda(b"pool_authority")
first, second = sorted((MINT, QUOTE), key=b58decode32, reverse=True)
POOL = _pda(b"pool", CONFIG, first, second)
BASE_VAULT = _pda(b"token_vault", MINT, POOL)
QUOTE_VAULT = _pda(b"token_vault", QUOTE, POOL)
START = 72001
EVENT = _pda(b"__event_authority")
METADATA, _ = find_program_address([b"metadata", b58decode32(METAPLEX_PROGRAM), b58decode32(MINT)], METAPLEX_PROGRAM)
PAYER = key("payer")


def initialize_data(program):
    kind = "spl_token" if program == TOKEN else "token2022"
    fields = ("Opening 开盘".encode(), b"DBC", b"https://metadata.example/dbc")
    return (dbc.discriminator("global:initialize_virtual_pool_with_" + kind)
            + b"".join(len(field).to_bytes(4, "little") + field for field in fields))


def account():
    data = bytearray(424)
    data[:8] = dbc.POOL
    # Snapshot creator has changed since pool initialization.
    for offset, address in zip((72, 104, 136, 168, 200), (CONFIG, BOB, MINT, BASE_VAULT, QUOTE_VAULT)):
        data[offset:offset + 32] = b58decode32(address)
    return {"pubkey": POOL, "account": {"owner": PROGRAM, "data": [base64.b64encode(data).decode(), "base64"]}}


def transaction(slot, name, owner, side, *, nested=False, program=TOKEN, fee=0):
    token, quote = key(owner + "base"), key(owner + "quote")
    names = list(dict.fromkeys([CONFIG, AUTH, owner, MINT, QUOTE, POOL, BASE_VAULT, QUOTE_VAULT,
                                token, quote, program, TOKEN, EVENT, PROGRAM, key("router")]))
    signers = {owner}
    if side == "create":
        accounts = [CONFIG, AUTH, owner, MINT, QUOTE, POOL, BASE_VAULT, QUOTE_VAULT]
        if program == TOKEN:
            accounts += [METADATA, METAPLEX_PROGRAM]
        accounts += [PAYER, TOKEN, program, SYSTEM, EVENT, PROGRAM]
        signers = {PAYER} if nested else {owner, MINT, PAYER}
        names.extend(addr for addr in dict.fromkeys(accounts) if addr not in names)
        data = initialize_data(program)
        children, pre, post = [], [], []
    else:
        buy = side == "buy"
        source, dest = (quote, token) if buy else (token, quote)
        accounts = [AUTH, CONFIG, POOL, source, dest, BASE_VAULT, QUOTE_VAULT, MINT, QUOTE, owner,
                    program, TOKEN, PROGRAM, EVENT, PROGRAM]
        data = (dbc.SWAP2 + (17).to_bytes(8, "little") + bytes(9)) if buy else (dbc.SWAP + (7).to_bytes(8, "little") + bytes(8))
        def transfer(mint, src, dst, authority, qty, token_program):
            return {"programId": token_program, "stackHeight": 3 if nested else 2, "parsed": {
                "type": "transferChecked", "info": {"source": src, "destination": dst, "mint": mint,
                "authority": authority, "tokenAmount": {"amount": str(qty), "decimals": 0}}}}
        children = ([transfer(QUOTE, quote, QUOTE_VAULT, owner, 17, TOKEN),
                     transfer(MINT, BASE_VAULT, token, AUTH, 25, program)] if buy else
                    [transfer(MINT, token, BASE_VAULT, owner, 7, program),
                     transfer(QUOTE, QUOTE_VAULT, quote, AUTH, 13, TOKEN)])
        def balance(raw):
            return [{"accountIndex": names.index(token), "mint": MINT, "owner": owner,
                     "programId": program, "uiTokenAmount": {"amount": str(raw), "decimals": 0}}]
        pre, post = balance(10), balance(35 - fee if buy else 3)
    ix = {"programId": PROGRAM, "accounts": accounts, "data": _b58(data), "stackHeight": 2 if nested else 1}
    outer = {"programId": key("router"), "accounts": accounts, "stackHeight": 1} if nested else ix
    instructions = [ix, *children] if nested else children
    return {"slot": slot, "transaction": {"signatures": [name], "message": {"accountKeys": [
        {"pubkey": n, "signer": n in signers} for n in names], "instructions": [outer]}}, "meta": {
        "err": None, "innerInstructions": [{"index": 0, "instructions": instructions}],
        "preTokenBalances": pre, "postTokenBalances": post}}


class Source:
    def __init__(self):
        self.discovery = {"context": {"slot": START + 9}, "value": [account()]}
        self.transactions = {
            "creator": transaction(START, "creator", DEV, "create", nested=True),
            "dev-buy": transaction(START, "dev-buy", DEV, "buy"),
            "early": transaction(START + 1, "early", ALICE, "buy", nested=True),
            "sell": transaction(START + 2, "sell", ALICE, "sell"),
            "late": transaction(START + 4, "late", BOB, "buy"),
        }
        self.calls = []

    def call(self, method, params, ttl):
        self.calls.append((method, params))
        if method == "getProgramAccounts":
            from mission_agent.meme import dbc_hook_opening, launchlab_opening
            if dbc_hook_opening.valid_query(params):
                assert not self.discovery["value"] and len(self.calls) == 3
                return self.discovery
            if launchlab_opening.valid_query(params):
                assert not self.discovery["value"] and len(self.calls) == 2
                return self.discovery
            assert dbc.valid_query(params)
            return self.discovery
        if method == "getSignaturesForAddress":
            assert params[0] == POOL
            if "before" in params[1]:
                return []
            return [{"signature": sig, "slot": tx["slot"], "err": None} for sig, tx in reversed(self.transactions.items())]
        assert method == "getTransaction"
        return self.transactions[params[0]]


def report(source):
    return collect_launch_flow(MINT, source, launch={"pump": {"status": "NOT_PUMP_LAUNCH", "slot": START}})


def test_normal_non_pump_collection_binds_creation_payer_and_both_swap_legs():
    source = Source()
    result = report(source)
    assert (result["status"], result["address_kind"], result["address"]) == ("OK", "METEORA_DBC_VIRTUAL_POOL", POOL)
    assert result["create"]["slot"] == START and result["create"]["signature"] == "creator"
    assert result["dev"]["creator"] == DEV
    assert result["summary"]["first_buyers"]["count"] == 3
    assert result["sniper_window"]["owners"] == [ALICE]
    alice = next(row for row in result["buyers"] if row["owner"] == ALICE)
    assert alice["bought_raw"] == "25" and alice["verified_sales"] == [
        {"slot": START + 2, "signature": "sell", "token_raw": "7"}]
    assert source.calls[0][1] == dbc.pool_query(MINT, START)


@pytest.mark.parametrize("damage", ["sibling_payment", "wrong_vault", "wrong_payer", "unknown_opcode",
                                    "truncated_accounts", "bad_mode", "broken_stack"])
def test_unbound_dbc_movement_is_a_window_gap(damage):
    source = Source()
    group = source.transactions["early"]["meta"]["innerInstructions"][0]["instructions"]
    if damage == "sibling_payment":
        group[1]["stackHeight"] = 2
    elif damage == "wrong_vault":
        group[1]["parsed"]["info"]["destination"] = BASE_VAULT
    elif damage == "wrong_payer":
        group[0]["accounts"][9] = CONFIG
    elif damage == "truncated_accounts":
        group[0]["accounts"] = group[0]["accounts"][:12]
    elif damage == "bad_mode":
        group[0]["data"] = _b58(dbc.SWAP2 + bytes(16) + b"\xff")
    elif damage == "broken_stack":
        group[0]["stackHeight"] = 7
    else:
        group[0]["data"] = _b58(b"unknown!")
    result = report(source)
    assert result["status"] == "PARTIAL" and "snipers" not in result.get("summary", {})
    assert result["sniper_window"]["verified_count"] == 0


def test_token2022_transfer_fee_uses_actual_credited_quantity():
    source = Source()
    source.transactions["early"] = transaction(START + 1, "early", ALICE, "buy", program=TOKEN_2022_PROGRAM, fee=2)
    result = report(source)
    assert next(row["bought_raw"] for row in result["buyers"] if row["owner"] == ALICE) == "23"


@pytest.mark.parametrize("damage", ["no_create", "pool_at_wrong_index"])
def test_neither_liquidity_nor_first_market_trade_is_a_launch(damage):
    source = Source()
    if damage == "no_create":
        del source.transactions["creator"]
    else:
        ix = source.transactions["creator"]["meta"]["innerInstructions"][0]["instructions"][0]
        ix["accounts"][4:6] = [POOL, QUOTE]
    result = report(source)
    assert result["status"] == "PARTIAL" and result["reason"] == "LAUNCH_CREATION_NOT_VERIFIED"
    assert "summary" not in result


@pytest.mark.parametrize("program", [TOKEN, TOKEN_2022_PROGRAM])
@pytest.mark.parametrize("nested", [False, True])
def test_dbc_initialize_uses_creator_instead_of_fee_payer(program, nested):
    source = Source()
    source.transactions["creator"] = transaction(START, "creator", DEV, "create", nested=nested, program=program)
    result = report(source)
    assert result["status"] == "OK" and result["dev"]["creator"] == DEV


@pytest.mark.parametrize("program", [TOKEN, TOKEN_2022_PROGRAM])
@pytest.mark.parametrize("damage", [
    "discriminator_only", "missing_uri_bytes", "bad_length", "bad_utf8", "extra_byte",
    "only_prefix", "missing_program", "wrong_event", "wrong_token_program", "wrong_system",
    "missing_stack", "jumped_stack", "bad_root",
])
def test_malformed_dbc_initialize_never_verifies_a_launch(program, damage):
    source = Source()
    tx = transaction(START, "creator", DEV, "create", nested=True, program=program)
    source.transactions["creator"] = tx
    ix = tx["meta"]["innerInstructions"][0]["instructions"][0]
    data = initialize_data(program)
    broken = {
        "discriminator_only": data[:8],
        "missing_uri_bytes": data[:-1],
        "bad_length": data[:8] + b"\xff" * 4 + data[12:],
        "bad_utf8": data[:12] + b"\xff" + data[13:],
        "extra_byte": data + b"\0",
    }
    if damage in broken:
        ix["data"] = _b58(broken[damage])
    elif damage == "only_prefix":
        ix["accounts"] = ix["accounts"][:8]
    elif damage == "missing_program":
        ix["accounts"] = ix["accounts"][:-1]
    elif damage == "wrong_event":
        ix["accounts"][-2] = CONFIG
    elif damage == "wrong_token_program":
        ix["accounts"][-4] = PROGRAM
    elif damage == "wrong_system":
        ix["accounts"][-3] = TOKEN
    elif damage == "missing_stack":
        del ix["stackHeight"]
    elif damage == "jumped_stack":
        ix["stackHeight"] = 7
    elif damage == "bad_root":
        tx["transaction"]["message"]["instructions"][0]["stackHeight"] = 2
    result = report(source)
    assert result["status"] == "PARTIAL" and result["reason"] == "LAUNCH_CREATION_NOT_VERIFIED"
    assert result["create"] is None and result["dev"] is None and "summary" not in result


@pytest.mark.parametrize("missing", [DEV, MINT, PAYER])
def test_direct_initialize_requires_all_declared_signers(missing):
    source = Source()
    tx = transaction(START, "creator", DEV, "create")
    source.transactions["creator"] = tx
    keys = tx["transaction"]["message"]["accountKeys"]
    next(row for row in keys if row["pubkey"] == missing)["signer"] = False
    assert report(source)["reason"] == "LAUNCH_CREATION_NOT_VERIFIED"


@pytest.mark.parametrize("index", [8, 9])
def test_spl_initialize_binds_metaplex_account_and_program(index):
    source = Source()
    ix = source.transactions["creator"]["meta"]["innerInstructions"][0]["instructions"][0]
    ix["accounts"][index] = CONFIG
    assert report(source)["reason"] == "LAUNCH_CREATION_NOT_VERIFIED"


@pytest.mark.parametrize("damage", ["ambiguous", "stale_slot", "wrong_program", "bad_pool_type", "no_pool", "cursor"])
def test_missing_or_invalid_filtered_pool_never_creates_zero_counts(damage):
    source = Source()
    response = source.discovery
    if damage == "ambiguous":
        response["value"] *= 2
    elif damage == "stale_slot":
        response["context"]["slot"] = START - 1
    elif damage == "wrong_program":
        response["value"][0]["account"]["owner"] = TOKEN
    elif damage == "bad_pool_type":
        response["value"][0]["account"]["data"][0] = base64.b64encode(bytes(424)).decode()
    elif damage == "no_pool":
        response["value"] = []
    else:
        response["pageKey"] = "more"
    result = report(source)
    assert result["status"] == "UNAVAILABLE" and "summary" not in result
    expected = [("getProgramAccounts", dbc.pool_query(MINT, START))]
    if damage == "no_pool":
        from mission_agent.meme import dbc_hook_opening, launchlab_opening
        expected.append(("getProgramAccounts", launchlab_opening.pool_query(MINT, START)))
        expected.append(("getProgramAccounts", dbc_hook_opening.pool_query(MINT, START)))
    assert source.calls == expected


def test_rpc_only_allows_exact_dbc_mint_and_pool_layout_filter():
    expected = dbc.pool_query(MINT, START)
    for broken in ([PROGRAM, {}], [PROGRAM, {"filters": []}], [PROGRAM], [], None):
        assert not dbc.valid_query(broken)
    for missing in ("commitment", "encoding", "filters", "withContext", "minContextSlot"):
        damaged = deepcopy(expected)
        del damaged[1][missing]
        assert not dbc.valid_query(damaged)
    broad = deepcopy(expected)
    broad[1]["filters"].pop(1)
    assert not dbc.valid_query(broad)


def test_opening_analyzer_replays_pool_and_swaps_without_network(tmp_path):
    import io
    import json
    from contextlib import closing
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    from mission_agent.meme.job_checkpoint import JobCheckpoint
    from test_ca_job_checkpoint import JOB, wrapped

    source = Source()
    base = {"mint": MINT, "query_scope": "overview", "observed_at": 10, "coverage": {}, "metrics": {},
            "launch_identity": {"pump": {"status": "NOT_PUMP_LAUNCH", "slot": START}}}
    budget = {"max_wire_attempts": 30, "max_elapsed_seconds": 60}
    JobCheckpoint.create(tmp_path, {"job_id": JOB, "mint": MINT, "preset": "opening", "created_at": 1},
                         "dbc-replay", budget)
    def transport(request, timeout):
        req = json.loads(request.data)
        value = source.call(req["method"], req["params"], 0)
        return io.BytesIO(json.dumps({"jsonrpc": "2.0", "id": req["id"], "result": value}).encode())

    def run(transport):
        with closing(JobCheckpoint(tmp_path, JOB)) as checkpoint:
            checkpoint.begin("dbc-replay")
            rpc = wrapped(checkpoint, transport)
            row = WalletClusterAnalyzer(MINT, rpc=rpc, query_scope="opening", opening_base=base).analyze()
            checkpoint.assert_can_publish()
            return row

    first = run(transport)
    assert first["launch_flow"]["status"] == "OK"
    assert first["quick_check"]["first_buyers"]["count"] == 3
    assert first["quick_check"]["snipers"]["count"] == 1
    assert first["launch_flow"]["create"]["signature"] == "creator"
    assert len(source.calls) == 8
    again = run(lambda *args, **kwargs: pytest.fail("persisted result requested a network read"))
    assert first["launch_flow"] == again["launch_flow"] and first["quick_check"] == again["quick_check"]


def test_older_job_replays_its_next_read_across_new_discovery(tmp_path):
    from contextlib import closing
    from mission_agent.meme.job_checkpoint import JobCheckpoint
    from test_ca_job_checkpoint import JOB, Response, create_checkpoint, wrapped

    create_checkpoint(tmp_path)
    params = [MINT, {"commitment": "finalized"}]
    with closing(JobCheckpoint(tmp_path, JOB)) as checkpoint:
        checkpoint.begin("fixture-binding")
        rpc = wrapped(checkpoint, lambda *a, **k: Response({"value": {"amount":"51"}}))
        original = rpc.call("getTokenSupply", params, ttl=60)
    with closing(JobCheckpoint(tmp_path, JOB)) as checkpoint:
        checkpoint.begin("fixture-binding")
        rpc = wrapped(checkpoint, lambda *a, **k: pytest.fail("older saved read was repeated"))
        assert report(rpc)["status"] == "UNAVAILABLE"
        assert original == rpc.call("getTokenSupply", params, ttl=60)
        checkpoint.assert_can_publish()


def test_dbc_small_opening_buy_and_remaining_holdings_retain_their_percentage():
    result = collect_launch_flow(MINT, Source(), launch={"pump": {"status": "NOT_PUMP_LAUNCH", "slot": START}},
                                 current_balances={ALICE: 1}, supply_raw=10**10)
    sniper = result["summary"]["snipers"]
    assert sniper["current_pct"] == "0.00000001"
    assert sniper["bought_pct"] == "0.00000025"
    assert next(row["current_pct"] for row in result["buyers"] if row["owner"] == ALICE) == "0.00000001"


def directed_buy(program=TOKEN_2022_PROGRAM):
    """A signer pays for tokens sent to an account of a distinct recipient."""
    tx = transaction(START + 1, "early", ALICE, "buy", program=program)
    msg = tx["transaction"]["message"]
    names = [row["pubkey"] for row in msg["accountKeys"]]
    quote = msg["instructions"][0]["accounts"][3]
    for side, change in (("preTokenBalances", 0), ("postTokenBalances", 1)):
        balances = tx["meta"][side]
        balances[0]["owner"] = BOB
        for addr, owner, mint, prog, delta in ((quote, ALICE, QUOTE, TOKEN, -17),
                                              (QUOTE_VAULT, AUTH, QUOTE, TOKEN, 17),
                                              (BASE_VAULT, AUTH, MINT, program, -25)):
            balances.append({"accountIndex": names.index(addr), "mint": mint, "owner": owner,
                             "programId": prog, "uiTokenAmount": {"amount": str(100 + delta * change), "decimals": 0}})
    return tx


@pytest.mark.parametrize("program,created,fee", [
    (TOKEN, False, 0), (TOKEN_2022_PROGRAM, True, 0), (TOKEN_2022_PROGRAM, False, 2),
])
def test_distinct_recipient_is_not_miscounted_as_buyer(program, created, fee):
    source = Source()
    tx = source.transactions["early"] = directed_buy(program)
    if created:
        del tx["meta"]["preTokenBalances"][0]
    tx["meta"]["postTokenBalances"][0]["uiTokenAmount"]["amount"] = str((25 if created else 35) - fee)
    out = report(source)
    assert out["status"] == "OK"
    assert out["sniper_window"]["owners"] == [ALICE]
    assert out["summary"]["first_buyers"]["count"] == 3
    by_owner = {b["owner"]: b for b in out["buyers"]}
    assert by_owner[ALICE]["first_signature"] == "early"
    assert by_owner[ALICE]["bought_raw"] == str(25 - fee)
    assert by_owner[BOB]["first_signature"] == "late"


@pytest.mark.parametrize("damage", [
    "no_debit", "delegated", "wrong_quote_owner", "wrong_quote_decimals", "changed_recipient",
    "extra_credit", "vault_debit", "quote_vault_credit", "legacy_short", "sibling",
])
def test_directed_dbc_buy_requires_bound_payer_vault_movements_and_unique_credit(damage):
    source = Source()
    tx = source.transactions["early"] = directed_buy(TOKEN if damage == "legacy_short" else TOKEN_2022_PROGRAM)
    pre, post = (tx["meta"][side] for side in ("preTokenBalances", "postTokenBalances"))
    if damage == "no_debit":
        del pre[1]
    elif damage == "delegated":
        pre[1]["owner"] = post[1]["owner"] = DEV
    elif damage == "wrong_quote_owner":
        post[2]["owner"] = DEV
    elif damage == "wrong_quote_decimals":
        pre[1]["uiTokenAmount"]["decimals"] = post[1]["uiTokenAmount"]["decimals"] = 3
    elif damage == "changed_recipient":
        post[0]["owner"] = DEV
    elif damage == "extra_credit":
        post[0]["uiTokenAmount"]["amount"] = "36"
    elif damage == "vault_debit":
        post[3]["uiTokenAmount"]["amount"] = "73"
    elif damage == "quote_vault_credit":
        post[2]["uiTokenAmount"]["amount"] = "116"
    elif damage == "legacy_short":
        post[0]["uiTokenAmount"]["amount"] = "34"
    elif damage == "sibling":
        child = deepcopy(tx["meta"]["innerInstructions"][0]["instructions"][1])
        child["stackHeight"] = 1
        tx["transaction"]["message"]["instructions"].append(child)
    out = report(source)
    assert out["status"] == "PARTIAL" and out["transaction_errors"] == 1
    assert "snipers" not in out.get("summary", {})
