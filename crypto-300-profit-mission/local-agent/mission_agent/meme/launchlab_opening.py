"""Finalized Raydium LaunchLab PoolState and instruction-bound opening trades.

raydium-io/raydium-idl@e7e0c96f raydium_launchpad.json and
raydium-io/raydium-sdk-V2@50aba7c4 src/raydium/launchpad/{layout,pda,instrument}.ts.
"""
import base64
from functools import lru_cache

from .dbc_history_payment import SYSTEM
from .dbc_opening import _amount, _credited_target_amount, _forwarded_credit, _match_leg, discriminator
from .holder_ranks import (
    LEGACY_TOKEN_PROGRAM, PROGRAMS, TOKEN_2022_PROGRAM, _b58, b58decode32, find_program_address, on_ed25519_curve, valid_pubkey,
)
from .launch_identity import METAPLEX_PROGRAM

PROGRAM = "LanMV9sAd7wArD4vJFi2qDdfnVhFxYSUg6eADduJ3uj"
RENT = "SysvarRent111111111111111111111111111111111"
POOL = discriminator("account:PoolState")
CREATE_SPL = discriminator("global:initialize")
CREATE_V2 = discriminator("global:initialize_v2")
CREATE_2022 = discriminator("global:initialize_with_token_2022")
CREATE = {CREATE_SPL, CREATE_V2, CREATE_2022}
TRADES = {discriminator("global:" + side + "_exact_" + kind): side.upper()
          for side in ("buy", "sell") for kind in ("in", "out")}
NON_TRADES = {discriminator("global:" + name) for name in (
    "migrate_to_cpswap", "migrate_to_amm", "claim_creator_fee", "claim_platform_fee",
    "claim_platform_fee_from_vault", "claim_vested_token", "collect_fee", "collect_migrate_fee",
    "create_vesting_account", "create_platform_vesting_account",
)}
UNKNOWN = "TRANSACTION_EVIDENCE_INCOMPLETE"


@lru_cache(maxsize=1024)
def _pda(seed, *addresses):
    return find_program_address([seed, *map(b58decode32, addresses)], PROGRAM)[0]


AUTHORITY = _pda(b"vault_auth_seed")
EVENT = _pda(b"__event_authority")


def pool_query(mint, slot):
    return [PROGRAM, {"encoding": "base64", "commitment": "finalized", "withContext": True, "minContextSlot": slot,
                      "filters": [{"dataSize": 429}, {"memcmp": {"offset": 0, "bytes": _b58(POOL)}},
                                  {"memcmp": {"offset": 205, "bytes": mint}}]}]


def valid_query(params):
    try:
        program, options = params
        slot, filters = options["minContextSlot"], options["filters"]
        mint = filters[2]["memcmp"]["bytes"]
        return (program == PROGRAM and type(slot) is int and slot > 0 and valid_pubkey(mint)
                and options["withContext"] is True and type(filters[0]["dataSize"]) is int
                and all(type(rule["memcmp"]["offset"]) is int for rule in filters[1:])
                and params == pool_query(mint, slot))
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def _valid_pool(pool):
    mint, quote, address = pool["mint"], pool["quote"], pool["pool"]
    return (pool["program"] == PROGRAM and mint != quote
            and all(valid_pubkey(k) and k != SYSTEM for k in (mint, quote, pool["config"], pool["platform"], pool["creator"]))
            and address == _pda(b"pool", mint, quote)
            and pool["base_vault"] == _pda(b"pool_vault", address, mint)
            and pool["quote_vault"] == _pda(b"pool_vault", address, quote))


def _context(slot, result):
    observed = result["context"]["slot"]
    if type(slot) is not int or slot <= 0 or type(observed) is not int or observed < slot or result.get("pageKey"):
        raise ValueError
    return observed


def decode_account(mint, slot, address, result):
    """Validate an already fetched finalized getAccountInfo response for a known pool."""
    try:
        observed = _context(slot, result)
        account = result["value"]
        data, encoding = account["data"]
        if encoding != "base64" or account["owner"] != PROGRAM or account.get("executable", False) is not False:
            raise ValueError
        raw = base64.b64decode(data, validate=True)
        if len(raw) != 429 or raw[:8] != POOL or _b58(raw[205:237]) != mint:
            raise ValueError
        pool = dict(program=PROGRAM, pool=address, slot=observed)
        for offset, name in zip(range(141, 365, 32), ("config", "platform", "mint", "quote", "base_vault", "quote_vault", "creator")):
            pool[name] = _b58(raw[offset:offset + 32])
        if not _valid_pool(pool):
            raise ValueError
        return pool
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("LAUNCHLAB_POOL_SOURCE_UNVERIFIED") from exc


def discover(mint, slot, rpc):
    from .cluster import RPCJobBudgetExceeded

    params = pool_query(mint, slot)
    absent = "MARKET_LAUNCH_ADDRESS_NOT_VERIFIED"
    try:
        if not valid_query(params):
            raise ValueError
        can_read = getattr(rpc, "can_read_optional", None)
        if can_read and not can_read("getProgramAccounts", params, ttl=60):
            return None, absent
        result = rpc.call("getProgramAccounts", params, ttl=60)
        _context(slot, result)
        rows = result["value"]
        if not isinstance(rows, list):
            raise ValueError
        if not rows:
            return None, absent
        if len(rows) != 1:
            return None, "AMBIGUOUS_LAUNCHLAB_POOL"
        row = rows[0]
        return decode_account(mint, slot, row["pubkey"], {"context": result["context"], "value": row["account"]}), None
    except RPCJobBudgetExceeded:
        raise
    except Exception:
        return None, "LAUNCHLAB_POOL_SOURCE_UNVERIFIED"


def _valid_create_data(data):
    # Mint decimals, three Borsh strings, curve parameters and vesting schedule.
    offset = 9
    for _ in range(3):
        size = int.from_bytes(data[offset:offset + 4], "little")
        offset += 4
        if offset + size > len(data):
            return False
        try:
            data[offset:offset + size].decode("utf-8")
        except UnicodeDecodeError:
            return False
        offset += size
    if offset >= len(data) or data[offset] not in (0, 1, 2):
        return False
    offset += 26 if data[offset] == 0 else 18
    if offset > len(data) or data[offset - 1] not in (0, 1):
        return False
    tail = data[offset + 24:]
    if data[:8] == CREATE_SPL:
        return len(data) == offset + 24
    if data[:8] == CREATE_V2:
        return len(tail) == 1
    # The SDK also pads an absent transfer-fee option with ten zero bytes.
    return (len(tail) == 12 and (tail[1] == 1 or tail[1:] == bytes(11))) or (len(tail) == 2 and tail[1] == 0)


def _authorized(address, signers, nested):
    # In a finalized CPI a PDA can be signed by its calling program. An
    # ordinary public key must still be a message signer at every depth.
    return (valid_pubkey(address) and address != SYSTEM
            and (address in signers or (nested and on_ed25519_curve(address) is False)))


def _valid_create(pool, accounts, data, signers, nested):
    mint = pool["mint"]
    if (len(accounts) < 15 or not _valid_create_data(data)
            or not all(_authorized(k, signers, nested) for k in (accounts[0], mint))
            or accounts[1:10] != [pool["creator"], pool["config"], pool["platform"], AUTHORITY, pool["pool"],
                                   mint, pool["quote"], pool["base_vault"], pool["quote_vault"]]):
        return False
    if data[:8] == CREATE_2022:
        return (accounts[10] == TOKEN_2022_PROGRAM and accounts[11] in PROGRAMS
                and accounts[12:15] == [SYSTEM, EVENT, PROGRAM])
    metadata, _ = find_program_address(
        [b"metadata", b58decode32(METAPLEX_PROGRAM), b58decode32(mint)], METAPLEX_PROGRAM)
    return (accounts[10:12] == [metadata, LEGACY_TOKEN_PROGRAM] and accounts[12] in PROGRAMS
            and accounts[13:18] == [METAPLEX_PROGRAM, SYSTEM, RENT, EVENT, PROGRAM])


def _children(group, pos):
    depth = group[pos].get("stackHeight", 1)
    for child in group[pos + 1:]:
        if child["stackHeight"] <= depth:
            break
        if child["stackHeight"] == depth + 1:
            yield child


def actions(pool, names, signers, instructions, grouped, meta):
    from .launch_flow import OpeningEvidenceError, _cpi_stack, _instruction_data, _program, _token_accounts

    if not _valid_pool(pool):
        raise OpeningEvidenceError(UNKNOWN)
    mint, quote = pool["mint"], pool["quote"]
    bv, qv = pool["base_vault"], pool["quote_vault"]
    owners, _ = _token_accounts(meta, names, mint)
    all_ix = [ix for index, outer in enumerate(instructions) for ix in (outer, *grouped.get(index, ()))]
    if not all(isinstance(ix, dict) for ix in all_ix):
        raise OpeningEvidenceError(UNKNOWN)
    result = []
    for index, outer in enumerate(instructions):
        group = [outer, *grouped.get(index, [])]
        for pos, ix in enumerate(group):
            if _program(ix, names) != PROGRAM:
                continue
            a = ix.get("accounts")
            if not isinstance(a, list) or not all(isinstance(k, str) and k in names for k in a):
                raise OpeningEvidenceError(UNKNOWN)
            if pool["pool"] not in a:
                continue
            data = _instruction_data(ix.get("data")) or b""
            op = data[:8]
            if op in NON_TRADES:
                continue
            _cpi_stack(outer, group[1:])
            if op in CREATE:
                if not _valid_create(pool, a, data, signers, pos > 0):
                    raise OpeningEvidenceError(UNKNOWN)
                result.append(("CREATE", pool["creator"], None))
                continue
            if (op not in TRADES or len(data) != 32 or len(a) < 15 or a[13:15] != [EVENT, PROGRAM]
                    or a[1:5] != [AUTHORITY, pool["config"], pool["platform"], pool["pool"]]
                    or a[7:11] != [bv, qv, mint, quote] or a[11] not in PROGRAMS or a[12] not in PROGRAMS):
                raise OpeningEvidenceError(UNKNOWN)
            payer, user_base, user_quote, bp, qp = a[0], a[5], a[6], a[11], a[12]
            if (not _authorized(payer, signers, pos > 0) or payer in (AUTHORITY, pool["pool"])
                    or owners.get(user_base) != payer
                    or len({bv, qv, user_base, user_quote}) != 4):
                raise OpeningEvidenceError(UNKNOWN)
            side = TRADES[op]
            if side == "BUY":
                token, payment = (bp, bv, user_base, mint, AUTHORITY), (qp, user_quote, qv, quote, payer)
            else:
                token, payment = (bp, user_base, bv, mint, payer), (qp, qv, user_quote, quote, AUTHORITY)
            children = list(_children(group, pos))
            tokens = [(child, n) for child in children if (n := _amount(child, *token)) is not None]
            payments = [child for child in children if _amount(child, *payment) is not None]
            if len(tokens) != 1 or len(payments) != 1:
                raise OpeningEvidenceError(UNKNOWN)
            leg, raw = tokens[0]
            if (not _match_leg(leg, names, meta, mint, bv, user_base, payer, AUTHORITY)
                    or not _match_leg(payments[0], names, meta, quote, qv, user_quote, None, AUTHORITY)):
                raise OpeningEvidenceError(UNKNOWN)
            if side == "BUY" and bp == TOKEN_2022_PROGRAM:
                gross = raw
                raw = _credited_target_amount(leg, user_base, payer, mint, names, meta, all_ix, gross)
                if raw is None:
                    raw = _forwarded_credit(leg, user_base, payer, mint, bv, names, meta, all_ix, gross, AUTHORITY)
                if raw is None:
                    raise OpeningEvidenceError(UNKNOWN)
            result.append((side, payer, raw))
    return result
