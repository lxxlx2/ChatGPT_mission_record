"""DBC TransferHookPool only, MeteoraAg/dynamic-bonding-curve @ 4d8f638b.

state/virtual_pool.rs gives the same layout as VirtualPool with a distinct
discriminator. The initialization and swap handlers enforce distinct accounts.
"""
import base64
from collections import Counter

from . import dbc_opening as dbc
from .dbc_history_payment import PROGRAM, SYSTEM, _pda
from .holder_ranks import (
    PROGRAMS, TOKEN_2022_PROGRAM, _b58, b58decode32, find_program_address, on_ed25519_curve, valid_pubkey,
)

POOL = dbc.discriminator("account:TransferHookPool")
CREATE = dbc.discriminator("global:initialize_virtual_pool_with_token2022_transfer_hook")
SWAP = dbc.discriminator("global:swap2_with_transfer_hook")
EXECUTE = dbc.discriminator("spl-transfer-hook-interface:execute")
REVOKE = dbc.discriminator("global:revoke_transfer_hook")
INSTRUCTIONS = "Sysvar1nstructions1111111111111111111111111"
ABSENT = "MARKET_LAUNCH_ADDRESS_NOT_VERIFIED"


def _require(ok):
    if not ok:
        from .launch_flow import OpeningEvidenceError
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")


def pool_query(mint, slot):
    query = dbc.pool_query(mint, slot)
    query[1]["filters"][1]["memcmp"]["bytes"] = _b58(POOL)
    return query


def valid_query(params):
    try:
        program, options = params
        slot, filters = options["minContextSlot"], options["filters"]
        mint = filters[2]["memcmp"]["bytes"]
        return (program == PROGRAM and valid_pubkey(mint) and type(slot) is int and slot > 0
                and options["withContext"] is True and type(filters[0]["dataSize"]) is int
                and all(type(rule["memcmp"]["offset"]) is int for rule in filters[1:])
                and params == pool_query(mint, slot))
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def decode_account(mint, observed, pool, account):
    data, encoding = account["data"]
    if (encoding != "base64" or account.get("executable", False) is not False or account["owner"] != PROGRAM
            or not valid_pubkey(pool) or type(observed) is not int or observed <= 0):
        raise ValueError
    raw = base64.b64decode(data, validate=True)
    if len(raw) != 424 or raw[:8] != POOL or _b58(raw[136:168]) != mint or raw[304] != 1:
        raise ValueError
    config, bv, qv = _b58(raw[72:104]), _b58(raw[168:200]), _b58(raw[200:232])
    if SYSTEM in (mint, config, qv) or bv != _pda(b"token_vault", mint, pool):
        raise ValueError
    return dict(pool=pool, mint=mint, slot=observed, config=config, base_vault=bv, quote_vault=qv, hook=True)


def discover(mint, slot, rpc):
    from .cluster import RPCJobBudgetExceeded

    params = pool_query(mint, slot)
    try:
        if not valid_query(params):
            raise ValueError
        can_read = getattr(rpc, "can_read_optional", None)
        if can_read and not can_read("getProgramAccounts", params, ttl=60):
            return None, ABSENT
        result = rpc.call("getProgramAccounts", params, ttl=60)
        observed, rows = result["context"]["slot"], result["value"]
        if type(observed) is not int or observed < slot or not isinstance(rows, list) or result.get("pageKey"):
            raise ValueError
        if not rows:
            return None, ABSENT
        if len(rows) != 1:
            return None, "AMBIGUOUS_DBC_HOOK_POOL"
        return decode_account(mint, observed, rows[0]["pubkey"], rows[0]["account"]), None
    except RPCJobBudgetExceeded:
        raise
    except Exception:
        return None, "DBC_HOOK_POOL_SOURCE_UNVERIFIED"


def _children(group, pos):
    depth = group[pos].get("stackHeight", 1)
    for i in range(pos + 1, len(group)):
        if group[i]["stackHeight"] <= depth:
            break
        if group[i]["stackHeight"] == depth + 1:
            yield i


def _check_pool(pool, config, auth, mint, quote, address, bv, qv):
    _require(config == pool["config"] and auth == dbc._authority() and mint == pool["mint"]
             and valid_pubkey(quote) and quote != mint and address == pool["pool"]
             and bv == pool["base_vault"] == _pda(b"token_vault", mint, address) and qv == pool["quote_vault"]
             and dbc._pool_and_vault(mint, quote, config) == (address, qv))


def _authorized(key, signers, nested):
    return valid_pubkey(key) and key != SYSTEM and (key in signers or (nested and on_ed25519_curve(key) is False))


def _creation(pool, a, data, signers, group, pos):
    _require(len(a) >= 15 and dbc._valid_create_data(data))
    cfg, auth, creator, mint, quote, address, bv, qv, hook, payer, qp, bp, system = a[:13]
    _check_pool(pool, cfg, auth, mint, quote, address, bv, qv)
    _require(qp in PROGRAMS and bp == TOKEN_2022_PROGRAM and system == SYSTEM and valid_pubkey(hook)
             and hook not in (SYSTEM, PROGRAM, qp, bp)
             and all(_authorized(k, signers, pos > 0) for k in (creator, mint, payer)))
    # A pool creator can change later. Bind the original account creation and
    # the Token-2022 extension to this instruction, not to the current creator.
    created, installed = [], []
    for i in _children(group, pos):
        child = group[i]
        parsed = child.get("parsed", {})
        info = parsed.get("info", {})
        if (child.get("programId") == SYSTEM and parsed.get("type") == "createAccount"
                and info.get("newAccount") == address):
            created.append((info.get("source"), info.get("owner"), info.get("space")))
        if (child.get("programId") == bp and parsed.get("type") == "initializeTransferHook"
                and info.get("mint") == mint):
            installed.append((info.get("authority"), info.get("programId")))
    _require(created == [(payer, PROGRAM, 424)] and installed == [(auth, hook)])
    return "CREATE", creator, None


def _slices(data, extra):
    # process_swap.rs allows an instruction sysvar before the Borsh slices.
    _require(len(data) >= 29 and data[24] in (0, 1, 2) and any(data[8:16]))
    n = int.from_bytes(data[25:29], "little")
    _require(len(data) == 29 + 2*n)
    start = len(extra) - sum(data[30::2])
    _require(start == 0 or (start == 1 and extra[0] == INSTRUCTIONS))
    slices = {}
    for kind, count in zip(data[29::2], data[30::2]):
        _require(kind in (0, 1) and kind not in slices)
        slices[kind] = extra[start:start + count]
        start += count
    return slices.get(0, [])


def _hook_amount(group, i, extra, mint, src, dst, owner):
    from .launch_flow import _instruction_data

    ix = group[i]
    if not extra:
        # The program may have revoked the extension. Require a plain transfer.
        _require(not list(_children(group, i)))
        return dbc._amount(ix, TOKEN_2022_PROGRAM, src, dst, mint, owner)
    parsed = ix.get("parsed", {})
    info = parsed.get("info", {})
    keys = info.get("signers")
    _require("authority" not in info and info.get("multisigAuthority") == owner and isinstance(keys, list)
             and all(isinstance(k, str) for k in keys) and Counter(keys) == Counter(extra))
    # jsonParsed labels the extra transfer-hook accounts as signers. The
    # executable program must actually run below this transfer with this amount.
    checked = {**ix, "parsed": {**parsed, "info": {**info, "authority": owner}}}
    amount = dbc._amount(checked, TOKEN_2022_PROGRAM, src, dst, mint, owner)
    children = list(_children(group, i))
    _require(amount and len(children) == 1)
    execute = group[children[0]]
    program = execute.get("programId")
    accounts = execute.get("accounts")
    _require(program in extra and valid_pubkey(program) and program not in (SYSTEM, PROGRAM, TOKEN_2022_PROGRAM)
             and isinstance(accounts, list) and all(isinstance(k, str) for k in accounts)
             and accounts[:4] == [src, mint, dst, owner] and Counter([program, *accounts[4:]]) == Counter(extra)
             and _instruction_data(execute.get("data")) == EXECUTE + amount.to_bytes(8, "little"))
    if len(accounts) > 4:
        expected, _ = find_program_address([b"extra-account-metas", b58decode32(mint)], program)
        _require(accounts[4] == expected)
    return amount


def _swap(pool, a, data, signers, group, pos, ordered, names, meta, owners):
    auth, cfg, address, src, dst, bv, qv, mint, quote, payer, bp, qp = a[:12]
    _check_pool(pool, cfg, auth, mint, quote, address, bv, qv)
    _require(bp == TOKEN_2022_PROGRAM and qp in PROGRAMS and _authorized(payer, signers, pos > 0)
             and payer not in (auth, address) and len({src, dst, bv, qv}) == 4)
    extra = _slices(data, a[15:])
    children = list(_children(group, pos))
    # process_swap always collects the input, pays the output, then (optionally)
    # sends a referral. Only direct children can prove either leg.
    transfers = [i for i in children if group[i].get("programId") in PROGRAMS
                 and group[i].get("parsed", {}).get("type") == "transferChecked"]
    _require(len(transfers) in (2, 3))
    first, second = transfers[:2]
    buy = group[first]["parsed"]["info"]["mint"] == quote
    pos_base, pos_quote = (second, first) if buy else (first, second)
    account = dst if buy else src
    recipient = owners.get(account)
    _require(recipient == payer or (buy and recipient and payer in signers))
    leg, payment = group[pos_base], group[pos_quote]
    if len(transfers) == 3:
        referral = group[transfers[2]]["parsed"]["info"]
        _require(a[12] != PROGRAM and a[12] not in (src, dst, bv, qv)
                 and referral.get("source") in (bv, qv) and referral.get("destination") == a[12])
    source, target, grant = (bv, dst, auth) if buy else (src, bv, payer)
    gross = _hook_amount(group, pos_base, extra, mint, source, target, grant)
    source, target, grant = (src, qv, payer) if buy else (qv, dst, auth)
    paid = dbc._amount(payment, qp, source, target, quote, grant)
    _require(gross and paid
             and dbc._match_leg(leg, names, meta, mint, bv, account, recipient, auth)
             and dbc._match_leg(payment, names, meta, quote, qv, src if buy else dst, None, auth))
    raw = gross
    if buy:
        if recipient != payer:
            raw = dbc._directed_buy(leg, payment, payer, recipient, names, meta, ordered, gross, paid)
        else:
            raw = dbc._credited_target_amount(leg, account, payer, mint, names, meta, ordered, gross)
            if raw is None:
                raw = dbc._forwarded_credit(leg, account, payer, mint, bv, names, meta, ordered, gross, auth)
        _require(raw)
    amount, limit = int.from_bytes(data[8:16], "little"), int.from_bytes(data[16:24], "little")
    total_in, total_out = (paid, raw) if buy else (raw, paid)
    if data[24] == 2:
        _require(total_in <= limit and total_out == amount)
    else:
        _require(total_out >= limit and (total_in == amount if data[24] == 0 else total_in <= amount))
    return ("BUY" if buy else "SELL"), payer, raw


def actions(pool, names, signers, instructions, grouped, meta):
    from .launch_flow import OpeningEvidenceError, _cpi_stack, _instruction_data, _program, _token_accounts

    _require(pool.get("hook") is True and not pool.get("program"))
    owners, _ = _token_accounts(meta, names, pool["mint"])
    ordered = [ix for j, outer in enumerate(instructions) for ix in (outer, *grouped.get(j, ()))]
    _require(all(isinstance(ix, dict) for ix in ordered))
    result = []
    try:
        for j, outer in enumerate(instructions):
            group = [outer, *grouped.get(j, [])]
            for pos, ix in enumerate(group):
                if _program(ix, names) != PROGRAM:
                    continue
                a = ix.get("accounts")
                _require(isinstance(a, list) and all(isinstance(k, str) and k in names for k in a))
                if pool["pool"] not in a:
                    continue
                data = _instruction_data(ix.get("data")) or b""
                op = data[:8]
                if op in dbc.NON_TRADES or op == REVOKE:
                    continue
                _cpi_stack(outer, group[1:])
                _require(a[13:15] == [dbc._event_authority(), PROGRAM])
                if op == CREATE:
                    result.append(_creation(pool, a, data, signers, group, pos))
                else:
                    _require(op == SWAP)
                    result.append(_swap(pool, a, data, signers, group, pos, ordered, names, meta, owners))
    except (AttributeError, IndexError, KeyError, TypeError) as exc:
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE") from exc
    return result
