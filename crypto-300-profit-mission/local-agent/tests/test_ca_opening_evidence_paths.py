"""Non-Pump integration regressions. Fixtures deliberately use unlisted mints."""
import io
import json
from copy import deepcopy
from hashlib import sha512

import pytest

from mission_agent.meme import opening_pools
from mission_agent.meme.cluster import RPCError, SolanaReadOnlyRPC
from mission_agent.meme.holder_ranks import TOKEN_2022_PROGRAM, _b58
from mission_agent.meme.launch_flow import _opening_actions, OpeningEvidenceError
import test_ca_meteora_opening as dbc
import test_ca_launchlab_opening as lab


@pytest.mark.parametrize("protocol", [dbc, lab])
def test_market_is_only_a_hint_and_all_batches_are_read(protocol):
    account = dbc.account() if protocol is dbc else lab.item()
    mint, pool, quote = protocol.MINT, protocol.POOL, protocol.QUOTE
    pairs = [{"base_address": mint, "quote_address": quote, "pair_address": dbc.key(str(i))}
             for i in range(205)]
    pairs.append(dict(pairs[0], pair_address=pool))
    market = {"pool_candidates": pairs, "main_pair": pairs[0]}
    keys = opening_pools.candidate_addresses(mint, market)
    assert pool in keys
    reads = []

    class Direct:
        def call(self, method, params, ttl):
            assert method == "getMultipleAccounts" and ttl == 60
            ids, opts = params
            assert 0 < len(ids) <= 100
            assert opts == {"encoding": "base64", "minContextSlot": 95, "commitment": "finalized"}
            reads.extend(ids)
            return {"context": {"slot": 100}, "value": [
                account["account"] if k == pool else None for k in ids]}

    actual, why = opening_pools.discover(mint, 95, Direct(), market)
    assert why is None and actual["pool"] == pool and reads == sorted(keys)


@pytest.mark.parametrize("damage", ["mint", "slot", "wrong_quote", "shape", "spoof", "executable"])
def test_missing_metadata_does_not_promote_a_pair_to_a_launch(damage):
    pair = dict(base_address=dbc.MINT, pair_address=dbc.POOL, quote_address=dbc.QUOTE)
    if damage == "wrong_quote":
        pair["quote_address"] = dbc.key("different_quote")
    account = dbc.account()["account"]
    if damage == "spoof":
        account["owner"] = lab.ray.PROGRAM
    if damage == "executable":
        account["executable"] = True

    class Broken:
        def call(self, method, params, ttl):
            if method == "getProgramAccounts":
                return {"context": {"slot": 100}, "value": []}
            rows = [account if address == dbc.POOL else None for address in params[0]]
            return {"context": {"slot": 93 if damage == "slot" else 100},
                    "value": rows[:-1] if damage == "shape" else rows}

    mint = lab.MINT if damage == "mint" else dbc.MINT
    pool, why = opening_pools.discover(mint, 95, Broken(), {"pool_candidates": [pair]})
    assert not pool and why


def routed_buy():
    tx = dbc.transaction(900, "tx", dbc.ALICE, "buy", program=TOKEN_2022_PROGRAM)
    meta, message = tx["meta"], tx["transaction"]["message"]
    swap = message["instructions"][0]
    group = meta["innerInstructions"][0]
    credit = group["instructions"][1]
    target = credit["parsed"]["info"]["destination"]
    recipient = dbc.key("another account")
    message["accountKeys"].append({"pubkey": recipient, "signer": False})
    init = {"programId": TOKEN_2022_PROGRAM, "stackHeight": 1,
            "parsed": {"type": "initializeAccount3", "info": {
                "account": target, "owner": dbc.ALICE, "mint": dbc.MINT}}}
    debit = deepcopy(credit)
    debit["stackHeight"] = 1
    debit["parsed"]["info"].update(source=target, destination=recipient, authority=dbc.ALICE,
                                   tokenAmount={"amount": "19", "decimals": 0})
    message["instructions"] = [init, swap, debit]
    group["index"] = 1
    meta["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "4"
    vault = deepcopy(meta["preTokenBalances"][0])
    vault.update(owner=dbc.AUTH, accountIndex=next(i for i, row in enumerate(message["accountKeys"])
                                                 if row["pubkey"] == dbc.BASE_VAULT))
    vault["uiTokenAmount"]["amount"] = "1000"
    meta["preTokenBalances"] = [vault]
    meta["postTokenBalances"].append({**vault, "uiTokenAmount": {"amount": "975", "decimals": 0}})
    return tx


def decoded(tx):
    pool, reason = dbc.dbc.discover(dbc.MINT, dbc.START, dbc.Source())
    assert reason is None
    return _opening_actions(tx, {"signature": "tx", "slot": 900}, dbc.MINT, dbc.POOL, pool)


def test_new_ata_with_later_payment_uses_received_amount_before_forwarding():
    assert decoded(routed_buy()) == [("BUY", dbc.ALICE, 23)]


@pytest.mark.parametrize("damage", ["no_init", "init_owner", "earlier", "wrong_vault", "excess", "inflow"])
def test_unbound_or_inconsistent_debit_cannot_reconstruct_a_credit(damage):
    tx = routed_buy()
    instructions = tx["transaction"]["message"]["instructions"]
    if damage == "no_init":
        instructions[0] = {"programId": dbc.SYSTEM, "stackHeight": 1}
    elif damage == "init_owner":
        instructions[0]["parsed"]["info"]["owner"] = dbc.DEV
    elif damage == "earlier":
        instructions.reverse()
    elif damage == "wrong_vault":
        tx["meta"]["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "976"
    elif damage == "excess":
        instructions[-1]["parsed"]["info"]["tokenAmount"]["amount"] = "22"
    else:
        extra = deepcopy(tx["meta"]["innerInstructions"][0]["instructions"][1])
        extra["stackHeight"] = 1
        instructions.append(extra)
    with pytest.raises(OpeningEvidenceError):
        decoded(tx)


@pytest.mark.parametrize("lag", [1, 2, 12])
def test_lagging_finalized_node_retries_same_anchor_without_downgrade(lag):
    seen = []
    def read(req, timeout):
        payload = json.loads(req.data)
        seen.append(payload["params"])
        body = {"error": {"code": -32016}} if len(seen) <= lag else {"result": []}
        return io.BytesIO(json.dumps(body).encode())
    rpc = SolanaReadOnlyRPC(fallback_endpoints=[], open_url=read, sleep=lambda t: None)
    args = [dbc.POOL, {"commitment": "finalized", "limit": 1000, "minContextSlot": 600}]
    if lag > 6:
        with pytest.raises(RPCError, match="RPC_-32016"):
            rpc.call("getSignaturesForAddress", args)
    else:
        assert rpc.call("getSignaturesForAddress", args) == []
    assert seen == [args] * min(lag + 1, 6)


@pytest.mark.parametrize("missing", [False, True])
def test_non_pump_slot_order_independent_of_signature_listing_order(missing):
    src = dbc.Source()
    sig = lambda i: _b58(sha512(bytes([i])).digest())
    txs = [(0, dbc.DEV, 0, "create"), (1, dbc.ALICE, 1, "buy"), (2, dbc.BOB, 1, "buy"),
           (3, dbc.BOB, 1, "buy"), (4, dbc.ALICE, 6, "sell")]
    src.transactions = {sig(i): dbc.transaction(dbc.START + n, sig(i), owner, side) for i, owner, n, side in txs}
    original = src.call
    def call(method, params, ttl):
        if method == "getBlock":
            assert params[0] == dbc.START + 1 and params[1]["transactionDetails"] == "signatures"
            return {"blockhash": dbc.key("block"), "parentSlot": dbc.START,
                    "signatures": [sig(3), sig(1)] + ([] if missing else [sig(2)])}
        return original(method, params, ttl)
    src.call = call
    report = dbc.report(src)
    assert report["summary"]["snipers"]["count"] == 2
    rows = report["buyers"]
    if missing:
        assert all(r["rank"] is None for r in rows)
        assert next(r for r in rows if r["owner"] == dbc.BOB)["first_signature"] is None
    else:
        assert [(r["rank"], r["first_signature"]) for r in rows] == [(1, sig(3)), (2, sig(1))]


@pytest.mark.parametrize("lose_block", [False, True])
def test_more_than_seventy_dbc_buyers_in_sniper_window_across_pages(lose_block):
    """The last ranked seat and the end of the sniper interval are separate."""
    source = dbc.Source()
    sigs = [_b58(sha512(f"case-{i}".encode()).digest()) for i in range(75)]
    traders = [dbc.key(f"participant-{i}") for i in range(75)]
    traders[1] = dbc.DEV
    source.transactions = {sigs[0]: dbc.transaction(dbc.START, sigs[0], dbc.DEV, "create")}
    for i in range(1, 75):
        offset = 1 if i <= 72 else i - 70
        source.transactions[sigs[i]] = dbc.transaction(dbc.START + offset, sigs[i], traders[i], "buy")
    raw = source.call
    original = raw("getSignaturesForAddress", [dbc.POOL, {}], ttl=0)
    partitions = {None: original[:7], original[6]["signature"]: original[7:], sigs[0]: []}
    def read(method, params, ttl):
        if method == "getBlock":
            assert params[0] == dbc.START + 1
            if lose_block:
                raise RPCError("unavailable")
            return {"blockhash": dbc.key("bound"), "parentSlot": dbc.START, "signatures": sigs[72:0:-1]}
        if method == "getSignaturesForAddress":
            return partitions[params[1].get("before")]
        if method == "getTransaction":
            assert params[0] != sigs[74]
        return raw(method, params, ttl)
    source.call = read
    out = dbc.report(source)
    assert out["signature_count"] == 75 and out["signature_requests"] == 3
    assert out["summary"]["snipers"]["count"] == 72
    assert set(out["sniper_window"]["owners"]) == set(traders[2:74])
    if lose_block:
        assert out["status"] == "PARTIAL" and "first_buyers" not in out["summary"]
        assert len(out["unranked_cutoff_buyers"]) == 72
    else:
        assert out["status"] == "OK" and out["summary"]["first_buyers"]["count"] == 70
        assert [e["owner"] for e in out["buyers"]] == traders[72:2:-1]
        assert [e["rank"] for e in out["buyers"]] == list(range(1, 71))


def test_hook_uses_separate_discriminator_and_swap_decoder():
    import test_ca_dbc_hook_opening as hook
    from mission_agent.meme import dbc_hook_opening
    class Direct:
        def call(self, method, params, ttl):
            assert method == "getMultipleAccounts"
            return {"context": {"slot": hook.SLOT}, "value": [
                hook.account() if addr == hook.POOL else None for addr in params[0]]}
    hints = {"main_pair": dict(base_address=hook.MINT, pair_address=hook.POOL, quote_address=hook.QUOTE)}
    pool, reason = opening_pools.discover(hook.MINT, hook.SLOT, Direct(), hints)
    assert reason is None and pool["hook"] is True
    assert opening_pools.valid_query(dbc_hook_opening.pool_query(hook.MINT, hook.SLOT))
    for op, result in [("CREATE", (hook.DEV, None)), ("SELL", (hook.BUYER, 89)), ("BUY", (hook.BUYER, 89))]:
        _, names, signers, outer, grouped, meta = hook.args(op)
        accounts = [{"pubkey": a, "signer": a in signers} for a in names]
        meta.update(err=None, innerInstructions=[{"index": i, "instructions": seq} for i, seq in grouped.items()])
        tx = {"transaction": {"message": {"instructions": outer, "accountKeys": accounts},
                              "signatures": ["bound"]}, "slot": hook.SLOT, "meta": meta}
        assert _opening_actions(tx, {"signature": "bound", "slot": hook.SLOT}, hook.MINT,
                                hook.POOL, pool) == [(op, *result)]
