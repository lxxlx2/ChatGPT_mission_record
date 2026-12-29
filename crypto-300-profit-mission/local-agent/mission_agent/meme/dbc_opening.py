"""Finalized Meteora DBC VirtualPool discovery and instruction-bound opening fills.

Layout: MeteoraAg/dynamic-bonding-curve @ 4d8f638b, state/virtual_pool.rs and
instructions/{initialize_pool,swap}. Standard VirtualPool only. TransferHookPool
has a different discriminator and transfer semantics.
"""
import base64
import hashlib
from functools import lru_cache

from .dbc_history_payment import PROGRAM, SYSTEM, _pda
from .holder_ranks import (
    LEGACY_TOKEN_PROGRAM, PROGRAMS, TOKEN_2022_PROGRAM, _b58, b58decode32, find_program_address, valid_pubkey,
)
from .launch_identity import METAPLEX_PROGRAM


def discriminator(name):
    return hashlib.sha256(name.encode()).digest()[:8]


POOL = discriminator("account:VirtualPool")
CREATE_SPL = discriminator("global:initialize_virtual_pool_with_spl_token")
CREATE_2022 = discriminator("global:initialize_virtual_pool_with_token2022")
CREATE = {CREATE_SPL, CREATE_2022}
SWAP = discriminator("global:swap")
SWAP2 = discriminator("global:swap2")
NON_TRADES = {discriminator("global:" + name) for name in (
    "transfer_pool_creator", "create_virtual_pool_metadata", "claim_creator_trading_fee", "claim_creator_trading_fee2",
    "claim_trading_fee", "claim_trading_fee2", "claim_protocol_fee2", "creator_withdraw_surplus",
    "partner_withdraw_surplus", "claim_partner_pool_creation_fee", "claim_protocol_pool_creation_fee",
    "withdraw_migration_fee", "withdraw_leftover", "create_locker", "migration_damm_v2_create_metadata",
    "migration_damm_v2", "migration_meteora_damm_create_metadata", "migrate_meteora_damm",
    "migrate_meteora_damm_lock_lp_token", "migrate_meteora_damm_claim_lp_token",
)}


def pool_query(mint, slot):
    return [PROGRAM, {"encoding": "base64", "commitment": "finalized", "withContext": True, "minContextSlot": slot,
                      "filters": [{"dataSize": 424}, {"memcmp": {"offset": 0, "bytes": _b58(POOL)}},
                                  {"memcmp": {"offset": 136, "bytes": mint}}]}]


def valid_query(params):
    try:
        program, options = params
        slot = options["minContextSlot"]
        mint = options["filters"][2]["memcmp"]["bytes"]
        return (program == PROGRAM and type(slot) is int and slot > 0 and valid_pubkey(mint)
                and params == pool_query(mint, slot))
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def decode_account(mint, observed, pool, account):
    if account.get("executable", False) is not False:
        raise ValueError
    data, encoding = account["data"]
    if encoding != "base64" or not valid_pubkey(pool) or account["owner"] != PROGRAM:
        raise ValueError
    raw = base64.b64decode(data, validate=True)
    if len(raw) != 424 or raw[:8] != POOL or _b58(raw[136:168]) != mint:
        raise ValueError
    config, base_vault, quote_vault = _b58(raw[72:104]), _b58(raw[168:200]), _b58(raw[200:232])
    if base_vault != _pda(b"token_vault", mint, pool):
        raise ValueError
    return {"pool": pool, "mint": mint, "config": config, "base_vault": base_vault,
            "quote_vault": quote_vault, "slot": observed}


def discover(mint, slot, rpc):
    from .cluster import RPCJobBudgetExceeded
    params = pool_query(mint, slot)
    can_read = getattr(rpc, "can_read_optional", None)
    if can_read and not can_read("getProgramAccounts", params, ttl=60):
        return None, "MARKET_LAUNCH_ADDRESS_NOT_VERIFIED"
    try:
        result = rpc.call("getProgramAccounts", params, ttl=60)
        observed = result["context"]["slot"]
        rows = result["value"]
        if type(observed) is not int or observed < slot or not isinstance(rows, list) or result.get("pageKey"):
            raise ValueError
        if not rows:
            return None, "MARKET_LAUNCH_ADDRESS_NOT_VERIFIED"
        if len(rows) != 1:
            return None, "AMBIGUOUS_DBC_POOL"
        item = rows[0]
        pool, account = item["pubkey"], item["account"]
        return decode_account(mint, observed, pool, account), None
    except RPCJobBudgetExceeded:
        raise
    except Exception:
        return None, "DBC_POOL_SOURCE_UNVERIFIED"


@lru_cache(maxsize=256)
def _pool_and_vault(mint, quote, config):
    first, second = sorted((mint, quote), key=b58decode32, reverse=True)
    pool = _pda(b"pool", config, first, second)
    return pool, _pda(b"token_vault", quote, pool)


@lru_cache(maxsize=1)
def _authority():
    return _pda(b"pool_authority")


@lru_cache(maxsize=1)
def _event_authority():
    return _pda(b"__event_authority")


def _valid_create_data(data):
    """InitializePoolParameters is exactly three Borsh strings: name, symbol, uri."""
    offset = 8
    for _ in range(3):
        if offset + 4 > len(data):
            return False
        size = int.from_bytes(data[offset:offset + 4], "little")
        offset += 4
        if offset + size > len(data):
            return False
        try:
            data[offset:offset + size].decode("utf-8")
        except UnicodeDecodeError:
            return False
        offset += size
    return offset == len(data)


def _valid_create_accounts(op, accounts, mint, signers, nested):
    # Both contexts end with payer, quote/base programs, system and Anchor
    # event CPI accounts. A quote mint may require additional accounts.
    offset = 10 if op == CREATE_SPL else 8
    if len(accounts) < offset + 6:
        return False
    if op == CREATE_SPL:
        metadata, _ = find_program_address(
            [b"metadata", b58decode32(METAPLEX_PROGRAM), b58decode32(mint)], METAPLEX_PROGRAM)
        if accounts[8:10] != [metadata, METAPLEX_PROGRAM]:
            return False
    creator = accounts[2]
    payer, quote_program, base_program, system, event, program = accounts[offset:offset + 6]
    return (valid_pubkey(creator) and valid_pubkey(payer)
            and (nested or {creator, mint, payer} <= signers)
            and quote_program in PROGRAMS
            and base_program == (LEGACY_TOKEN_PROGRAM if op == CREATE_SPL else TOKEN_2022_PROGRAM)
            and (system, event, program) == (SYSTEM, _event_authority(), PROGRAM))


def _amount(ix, program, source, dest, mint, authority, *, allow_zero=False):
    if ix.get("programId") != program:
        return None
    parsed = ix.get("parsed")
    if not isinstance(parsed, dict) or not isinstance(parsed.get("info"), dict):
        return None
    info = parsed["info"]
    if (parsed.get("type") != "transferChecked" or (info.get("source"), info.get("destination"),
            info.get("mint"), info.get("authority")) != (source, dest, mint, authority)):
        return None
    token_amount = info.get("tokenAmount")
    raw = token_amount.get("amount") if isinstance(token_amount, dict) else None
    if isinstance(raw, str) and raw.isascii() and raw.isdigit() and len(raw) <= 20 and (0 if allow_zero else 1) <= int(raw) < 2**64:
        return int(raw)
    return None


def _match_leg(leg, names, meta, mint, vault, account, owner, authority):
    """Bind displayed amounts to the mint and decimals of each observed balance."""
    try:
        decimals = leg["parsed"]["info"]["tokenAmount"]["decimals"]
        if type(decimals) is not int or not 0 <= decimals <= 255:
            return False
        for rows in (meta["preTokenBalances"], meta["postTokenBalances"]):
            for row in rows:
                pos = row.get("accountIndex")
                if type(pos) is not int or not 0 <= pos < len(names) or names[pos] not in (vault, account):
                    continue
                expected_owner = authority if names[pos] == vault else owner
                scale = row["uiTokenAmount"]["decimals"]
                if (type(scale) is not int or scale != decimals or row["mint"] != mint
                        or row["programId"] != leg["programId"] or (expected_owner and row["owner"] != expected_owner)):
                    return False
        return True
    except (KeyError, TypeError, AttributeError):
        return False


def _changes_close_authority(ix, account, program):
    """Changing who can close a token account does not transfer its balance or ownership."""
    parsed = ix.get("parsed", {})
    if ix.get("programId") != program or parsed.get("type") != "setAuthority":
        return False
    info = parsed["info"]
    return (info.get("account") == account and info.get("authorityType") == "closeAccount"
            and valid_pubkey(info.get("authority")) and "newAuthority" in info
            and (info["newAuthority"] is None or valid_pubkey(info["newAuthority"])))


def _credited_target_amount(ix, wallet_account, recipient, mint, names, meta, all_instructions, gross):
    """Token-2022 can withhold fees even on transferChecked. Use the unique account credit."""
    from ..signals.multi_buy_proof import _balances
    try:
        for other in all_instructions:
            if other is ix or other.get("programId") not in PROGRAMS:
                continue
            parsed = other.get("parsed")
            if not isinstance(parsed, dict):
                if wallet_account in other.get("accounts", ()):
                    return None
                continue
            if _changes_close_authority(other, wallet_account, ix["programId"]):
                continue
            if wallet_account in parsed["info"].values() and parsed["type"] not in {
                "initializeAccount", "initializeAccount2", "initializeAccount3", "initializeImmutableOwner"
            }:
                return None
        before = _balances(meta["preTokenBalances"], names).get(wallet_account)
        after = _balances(meta["postTokenBalances"], names)[wallet_account]
        if (after[:3] != (mint, recipient, ix["programId"]) or (before and before[:4] != after[:4])
                or after[3] != ix["parsed"]["info"]["tokenAmount"]["decimals"]):
            return None
        net = after[4] - (before[4] if before else 0)
        return net if 0 < net <= gross else None
    except (AttributeError, ValueError, IndexError, KeyError, TypeError):
        return None


def _forwarded_credit(leg, account, payer, mint, vault, names, meta, ordered, gross, authority):
    """A routed credit can be spent in the same transaction, incurring a second fee.

    Reconcile the vault and the intermediate account. Only one inbound transfer
    may fund the account, and every later debit must be a checked transfer by
    that account's authority. Never count the downstream recipient as a buyer.
    """
    from ..signals.multi_buy_proof import _balances
    from .dbc_history_payment import _balance_change

    try:
        before = _balances(meta["preTokenBalances"], names)
        after = _balances(meta["postTokenBalances"], names)
        decimals = leg["parsed"]["info"]["tokenAmount"]["decimals"]
        if type(decimals) is not int:
            return None
        program = TOKEN_2022_PROGRAM
        _balance_change(before, after, vault, (mint, authority, program, decimals), -gross)
        identity = (mint, payer, program, decimals)
        if (account in before and before[account][:4] != identity) or after[account][:4] != identity:
            return None
        credited = created = False
        forwarded = 0
        for ix in ordered:
            if ix is leg:
                if credited or (account not in before and not created):
                    return None
                credited = True
                continue
            if ix.get("programId") not in PROGRAMS:
                continue
            if "parsed" not in ix:
                if account in ix.get("accounts", ()):
                    return None
                continue
            info = ix["parsed"]["info"]
            if account not in info.values() or _changes_close_authority(ix, account, program):
                continue
            kind = ix["parsed"]["type"]
            if not credited and account not in before and ix["programId"] == program and info.get("account") == account:
                if kind == "initializeImmutableOwner" and not created:
                    continue
                if (kind in {"initializeAccount", "initializeAccount2", "initializeAccount3"}
                        and not created and info.get("mint") == mint and info.get("owner") == payer):
                    created = True
                    continue
            dest = info["destination"]
            amount = _amount(ix, program, account, dest, mint, payer)
            if (not credited or amount is None or dest not in names or dest in (account, vault)
                    or type(info["tokenAmount"]["decimals"]) is not int
                    or info["tokenAmount"]["decimals"] != decimals):
                return None
            forwarded += amount
        net = after[account][4] - (before[account][4] if account in before else 0) + forwarded
        return net if forwarded and 0 < net <= gross else None
    except (AttributeError, ValueError, IndexError, KeyError, TypeError):
        return None


def _directed_buy(token, payment, payer, recipient, names, meta, instructions, gross, paid):
    """A different recipient requires matching payer debit and both vault movements."""
    from ..signals.multi_buy_proof import _balances
    from .dbc_history_payment import _balance_change

    try:
        before = _balances(meta["preTokenBalances"], names)
        after = _balances(meta["postTokenBalances"], names)
        base, quote = (ix["parsed"]["info"] for ix in (token, payment))
        if not valid_pubkey(recipient) or recipient == _authority():
            return None
        for ix, info, amount, owner, dest in (
            (payment, quote, -paid, payer, "source"),
            (payment, quote, paid, _authority(), "destination"),
            (token, base, -gross, _authority(), "source"),
        ):
            decimals = info["tokenAmount"]["decimals"]
            if type(decimals) is not int:
                return None
            identity = (info["mint"], owner, ix["programId"], decimals)
            _balance_change(before, after, info[dest], identity, amount)
        net = _credited_target_amount(token, base["destination"], recipient, base["mint"], names,
                                      meta, instructions, gross)
        if token["programId"] == LEGACY_TOKEN_PROGRAM and net != gross:
            return None
        return net
    except (AttributeError, ValueError, IndexError, KeyError, TypeError):
        return None


def actions(pool, names, signers, instructions, grouped, meta):
    from .launch_flow import OpeningEvidenceError, _cpi_stack, _instruction_data, _program, _token_accounts

    unknown = "TRANSACTION_EVIDENCE_INCOMPLETE"
    mint, address = pool["mint"], pool["pool"]
    target_owners, _ = _token_accounts(meta, names, mint)
    all_instructions = [ix for i, outer in enumerate(instructions) for ix in (outer, *grouped.get(i, ()))]
    if not all(isinstance(ix, dict) for ix in all_instructions):
        raise OpeningEvidenceError(unknown)
    result = []
    for index, outer in enumerate(instructions):
        group = [outer, *grouped.get(index, [])]
        for pos, ix in enumerate(group):
            if _program(ix, names) != PROGRAM:
                continue
            accounts = ix.get("accounts")
            if not isinstance(accounts, list) or not all(isinstance(a, str) and a in names for a in accounts):
                raise OpeningEvidenceError(unknown)
            if address not in accounts:
                continue  # Includes the program's own event CPI with just its event authority.
            data = _instruction_data(ix.get("data")) or b""
            op = data[:8]
            if op in NON_TRADES:
                continue
            _cpi_stack(outer, group[1:])
            if op in CREATE:
                if not _valid_create_data(data) or not _valid_create_accounts(op, accounts, mint, signers, pos > 0):
                    raise OpeningEvidenceError(unknown)
                config, authority, creator, base, quote, pool_address, base_vault, quote_vault = accounts[:8]
            elif op in (SWAP, SWAP2):
                if (len(accounts) < 15 or accounts[13:15] != [_event_authority(), PROGRAM]
                        or len(data) != (24 if op == SWAP else 25) or (op == SWAP2 and data[-1] not in (0, 1, 2))):
                    raise OpeningEvidenceError(unknown)
                authority, config, pool_address, source, dest, base_vault, quote_vault, base, quote, payer, bp, qp = accounts[:12]
            else:
                raise OpeningEvidenceError(unknown)
            if (base != mint or not valid_pubkey(quote) or mint == quote or config != pool["config"]
                    or authority != _authority() or pool_address != address
                    or (base_vault, quote_vault) != (pool["base_vault"], pool["quote_vault"])
                    or _pool_and_vault(mint, quote, config) != (address, quote_vault)):
                raise OpeningEvidenceError(unknown)
            if op in CREATE:
                result.append(("CREATE", creator, None))
                continue
            if not valid_pubkey(payer) or (not pos and payer not in signers) or bp not in PROGRAMS or qp not in PROGRAMS:
                raise OpeningEvidenceError(unknown)
            depth = ix.get("stackHeight", 1)
            children = []
            for child in group[pos + 1:]:
                if child["stackHeight"] <= depth:
                    break
                if child["stackHeight"] == depth + 1:
                    children.append(child)
            # Two independently bound token movements. A CPI to a sibling route
            # or a fee transfer to another account cannot supply a missing leg.
            fills = []
            for side, target_account, target_args, quote_args in (
                ("BUY", dest, (bp, base_vault, dest, base, authority), (qp, source, quote_vault, quote, payer)),
                ("SELL", source, (bp, source, base_vault, base, payer), (qp, quote_vault, dest, quote, authority)),
            ):
                recipient = target_owners.get(target_account)
                if recipient != payer and (side != "BUY" or payer not in signers or not recipient):
                    continue
                token_legs = [(child, n) for child in children if (n := _amount(child, *target_args)) is not None]
                payments = [(child, n) for child in children if (n := _amount(child, *quote_args)) is not None]
                if len(token_legs) == len(payments) == 1:
                    token_leg, amount = token_legs[0]
                    payment, paid = payments[0]
                    quote_account = source if side == "BUY" else dest
                    if (not _match_leg(token_leg, names, meta, mint, base_vault, target_account, recipient, authority)
                            or not _match_leg(payment, names, meta, quote, quote_vault, quote_account, None, authority)):
                        raise OpeningEvidenceError(unknown)
                    if recipient != payer:
                        amount = _directed_buy(token_leg, payment, payer, recipient, names, meta,
                                               all_instructions, amount, paid)
                    elif side == "BUY" and bp != LEGACY_TOKEN_PROGRAM:
                        gross = amount
                        amount = _credited_target_amount(token_leg, dest, payer, mint, names, meta, all_instructions, gross)
                        if amount is None:
                            amount = _forwarded_credit(token_leg, dest, payer, mint, base_vault, names, meta,
                                                       all_instructions, gross, authority)
                    if amount is not None:
                        fills.append((side, payer, amount))
            if len(fills) != 1:
                raise OpeningEvidenceError(unknown)
            result.extend(fills)
    return result
