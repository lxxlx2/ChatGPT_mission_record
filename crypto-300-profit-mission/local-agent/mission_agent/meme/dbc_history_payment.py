"""Prove a direct Meteora DBC Swap2 purchase for a selected CA and wallet."""

from hashlib import sha256

from ..frank.parser import WSOL
from ..signals.multi_buy_proof import _amount, _b58, _balances, _check
from .historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
from .holder_ranks import LEGACY_TOKEN_PROGRAM, PROGRAMS, b58decode32, find_program_address


PROGRAM = "dbcij3LWUppWqq96dh6gJWwBifmcGfLSB5D4DuSMaqN"
SYSTEM = "11111111111111111111111111111111"
COMPUTE = "ComputeBudget111111111111111111111111111111"
SWAP2 = sha256(b"global:swap2").digest()[:8]


def _pda(seed, *addresses):
    return find_program_address([seed, *(b58decode32(address) for address in addresses)], PROGRAM)[0]


def _transfer(ix, program, source, destination, mint, authority):
    _check(ix["programId"] == program and type(ix["stackHeight"]) is int and ix["stackHeight"] == 2)
    parsed = ix["parsed"]
    info = parsed["info"]
    _check(parsed["type"] == "transferChecked" and info["source"] == source
           and info["destination"] == destination and info["mint"] == mint and info["authority"] == authority)
    amount = info["tokenAmount"]
    raw, decimals = _amount(amount["amount"]), amount["decimals"]
    _check(raw > 0 and type(decimals) is int and 0 <= decimals <= 255)
    return raw, decimals


def _balance_change(before, after, address, identity, delta, *, created=False):
    post = after[address]
    pre = before.get(address)
    _check(post[:4] == identity and (pre[:4] == identity if pre else created))
    _check(post[4] - (pre[4] if pre else 0) == delta)


def _initializations(outer, inner, index, owner, source, destination, target, base_program, raw, wrapped):
    """Check the allowed setup and cleanup around a single direct swap."""
    creations = {destination: (target, base_program)}
    if wrapped:
        creations[source] = (WSOL, LEGACY_TOKEN_PROGRAM)
    created = set()
    wrap_steps = []
    for i, ix in enumerate(outer):
        if i == index:
            continue
        program = ix["programId"]
        if program == ASSOCIATED_TOKEN_PROGRAM:
            parsed = ix["parsed"]
            info = parsed["info"]
            account = info["account"]
            mint, token_program = creations[account]
            _check(i < index and account not in created and parsed["type"] in {"create", "createIdempotent"}
                   and info["wallet"] == owner and info["mint"] == mint and info["tokenProgram"] == token_program
                   and info["systemProgram"] == SYSTEM
                   and account == canonical_token_account(owner, mint, token_program))
            if account == source:
                _check(info["source"] == owner)
                wrap_steps.append("create")
            created.add(account)
            continue
        _check(not inner.get(i))
        if program == COMPUTE:
            continue
        _check(wrapped)
        parsed = ix["parsed"]
        kind, info = parsed["type"], parsed["info"]
        if program == SYSTEM and kind == "transfer":
            _check(i < index and info == {"source": owner, "destination": source, "lamports": raw}
                   and type(info["lamports"]) is int)
        elif program == LEGACY_TOKEN_PROGRAM and kind == "syncNative":
            _check(i < index and info["account"] == source)
        else:
            _check(i > index and program == LEGACY_TOKEN_PROGRAM and kind == "closeAccount"
                   and info["account"] == source and info["destination"] == owner and info["owner"] == owner)
        wrap_steps.append(kind)
    if wrapped:
        _check(wrap_steps == ["create", "transfer", "syncNative", "closeAccount"])
    return created


def prove_dbc_history_buy(signature, tx, owner, target):
    """Return an instruction-bound trade, or None for a route outside this proof."""
    try:
        return _prove(signature, tx, owner, target)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def _prove(signature, tx, owner, target):
    transaction, meta = tx["transaction"], tx["meta"]
    message = transaction["message"]
    _b58(signature, 64)
    version = tx.get("version", "legacy")
    _check(type(version) in (int, str) and version in ("legacy", 0, 1))
    _check(type(tx["slot"]) is int and tx["slot"] > 0 and transaction["signatures"][0] == signature
           and meta["err"] is None)
    keys = message["accountKeys"]
    names = [key["pubkey"] for key in keys]
    _check(len(names) == len(set(names)) and keys[names.index(owner)]["signer"] is True and target != WSOL)

    outer = message["instructions"]
    (index,) = [i for i, ix in enumerate(outer) if ix["programId"] == PROGRAM]
    swap = outer[index]
    _check(type(swap["stackHeight"]) is int and swap["stackHeight"] == 1)
    data = _b58(swap["data"], 25)
    _check(data[:8] == SWAP2 and data[-1] == 0)
    exact_in, minimum_out = int.from_bytes(data[8:16], "little"), int.from_bytes(data[16:24], "little")
    (
        authority, config, pool, source, destination, base_vault, quote_vault, base, quote, payer,
        base_program, quote_program, referral, event_authority, event_program,
    ) = swap["accounts"]
    _check(all(address in names for address in swap["accounts"]) and payer == owner and base == target
           and quote == WSOL and base_program in PROGRAMS and quote_program == LEGACY_TOKEN_PROGRAM)
    _check(referral == event_program == PROGRAM and event_authority == _pda(b"__event_authority")
           and authority == _pda(b"pool_authority"))
    _check(len({owner, authority, config, pool, source, destination, base_vault, quote_vault, base, quote}) == 10)
    # The pool seeds use the two Mint addresses in descending pubkey-byte order.
    first, second = sorted((base, quote), key=b58decode32, reverse=True)
    _check(pool == _pda(b"pool", config, first, second)
           and base_vault == _pda(b"token_vault", base, pool) and quote_vault == _pda(b"token_vault", quote, pool))

    inner = {}
    for group in meta["innerInstructions"]:
        i = group["index"]
        _check(type(i) is int and 0 <= i < len(outer) and i not in inner)
        inner[i] = group["instructions"]
    payment, receipt, *events = inner[index]
    _check(all(ix["programId"] == PROGRAM and type(ix["stackHeight"]) is int and ix["stackHeight"] == 2
               and ix["accounts"] == [event_authority] for ix in events))
    paid, quote_decimals = _transfer(payment, quote_program, source, quote_vault, quote, owner)
    bought, base_decimals = _transfer(receipt, base_program, base_vault, destination, base, authority)
    _check(paid == exact_in and quote_decimals == 9 and bought >= minimum_out)

    before = _balances(meta["preTokenBalances"], names)
    after = _balances(meta["postTokenBalances"], names)
    wrapped = source not in before and source not in after
    created = _initializations(outer, inner, index, owner, source, destination, base, base_program, paid, wrapped)
    _balance_change(before, after, destination, (base, owner, base_program, base_decimals), bought,
                    created=destination in created)
    _balance_change(before, after, base_vault, (base, authority, base_program, base_decimals), -bought)
    _balance_change(before, after, quote_vault, (quote, authority, quote_program, quote_decimals), paid)
    if wrapped:
        i = names.index(source)
        _check(all(len(meta[key]) == len(names) and type(meta[key][i]) is int and meta[key][i] == 0
                   for key in ("preBalances", "postBalances")))
    else:
        _balance_change(before, after, source, (quote, owner, quote_program, quote_decimals), -paid)
    other_accounts = (before.keys() | after.keys()) - {destination, base_vault, quote_vault, source}
    _check(all(before.get(account) == after.get(account) for account in other_accounts))

    return {
        "mint": target, "direction": "BUY", "token_amount_raw": str(bought), "token_decimals": base_decimals,
        "quote_asset": quote, "quote_amount_raw": str(paid), "quote_decimals": quote_decimals,
        "quote_legs": [{"asset": quote, "raw_delta": str(-paid), "decimals": quote_decimals}],
        "amount_predicate": "UNDETERMINED", "amount_predicate_reason": "NON_USDC_QUOTE",
        "route_amount_semantics": "DIRECT_OR_SINGLE_TARGET_QUOTE",
        "instruction_evidence": {
            "program": PROGRAM, "outer_index": index, "payment_transfer": f"{index}:0",
            "target_transfer": f"{index}:1",
        },
    }
