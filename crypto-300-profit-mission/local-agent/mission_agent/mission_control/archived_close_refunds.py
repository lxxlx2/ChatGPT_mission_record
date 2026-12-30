"""Recover gross SPL CloseAccount proceeds without guessing a rent amount."""

from collections import Counter
from itertools import groupby

from ..frank.parser import WSOL
from ..meme.holder_ranks import LEGACY_TOKEN_PROGRAM as TOKEN, PROGRAMS
from ..meme.launch_identity import PUMP_PROGRAM
from ..signals.route_buy import SYSTEM
from .archived_pump_native import PUMP_SWAP, pump_movements, volume_close
from .archived_route_legs import _transfer
from .frank_swap_amounts import _balances, _raw, _require


def _units(n):
    _require(type(n) is int and 0 <= n < 2**64)
    return n


def _pump_legs(instructions, wallet, timestamp, before, after):
    # Direct program debits have no System transfer. Decode only a supported
    # parent with its own contiguous children, never a neighbouring CPI.
    for _, group in groupby(instructions, key=lambda pair: pair[0][0]):
        group = list(group)
        for i, (ref, call) in enumerate(group):
            program, height = call["programId"], call.get("stackHeight")
            if program not in (PUMP_PROGRAM, PUMP_SWAP) or height not in (1, 2):
                continue
            is_close = len(call["accounts"]) == 4
            # Older Pump buys pay each native leg via visible System CPIs.
            # They contribute no synthetic debit. The full balance vector
            # still has to reconcile, including any nested volume close.
            if not is_close and (program != PUMP_PROGRAM or height != 2 or len(call["accounts"]) not in (17, 26)):
                continue
            _require((height == 1) == (ref[1] == -1) and
                     set(call["accounts"]) <= set(group[0][1]["accounts"]))
            children = []
            for _, child in group[i + 1:]:
                if child["stackHeight"] <= height:
                    break
                _require(child["stackHeight"] == height + 1)
                children.append(child)
            end = (ref[0], ref[1] + len(children))
            if is_close:
                account = volume_close(call, children, wallet, timestamp, after)
                yield end, (program, account, ())
            else:
                yield end, (program, None, pump_movements(call, children, wallet, timestamp, before, after))


def _reconcile(tx, names, wallet, instructions, closures, funding):
    meta = tx["meta"]
    _require(meta["err"] is None and len(set(names)) == len(names))
    before, after = [dict(zip(names, map(_units, meta[side + "Balances"]), strict=True))
                     for side in ("pre", "post")]
    native = before.copy()
    native[names[0]] -= _units(meta["fee"])
    _require(native[names[0]] >= 0)
    pre, post = [_balances(meta[side + "TokenBalances"], names) for side in ("pre", "post")]
    accounts = {a: identity for a, (identity, _) in pre.items()}
    wrapped = {a: qty for a, (asset, qty) in pre.items() if asset[0] == WSOL}
    _require(all(native[a] >= qty for a, qty in wrapped.items()))
    initializing, unsynced, closed = {}, Counter(), set()
    results = {}
    # A non-native SPL account can pay the wallet even if a different
    # party owns it. Only support independently funded, empty temporary ATAs.
    temporary = {c["account"] for c in closures if c.get("destination") == wallet
                 and c.get("mint") != WSOL}
    units = {}
    total_in, total_out = Counter(), Counter()
    by_ref = {tuple(c["instruction_ref"]): c for c in closures}
    _require(len(by_ref) == len(closures))

    def pay(src, dst, amount):
        _require(src != dst or not amount)
        native[src] = _units(native[src] - amount)
        native[dst] = _units(native[dst] + amount)
        total_out[src] += amount
        total_in[dst] += amount

    settlements = {}
    for end, movement in _pump_legs(instructions, wallet, tx["blockTime"], before, after):
        _require(end not in settlements)
        settlements[end] = movement
    allocated, assigned, reopening = set(), {}, set()
    for ref, ix in instructions:
        issuer, volume, legs = settlements.pop(tuple(ref), (None, None, ()))
        if volume is not None:
            # A program-owned accumulator can be funded, used and drained in
            # one transaction. It is not an SPL close, nor part of WSOL.
            _require(volume not in closed and volume not in accounts and native[volume] > 0)
            if not before[volume]:
                _require(assigned.get(volume) == issuer)
            pay(volume, wallet, native[volume])
            closed.add(volume)
        for src, dst, amount in legs:
            _require(src not in closed and dst not in closed)
            pay(src, dst, amount)
        program = ix["programId"]
        if program != SYSTEM and program not in PROGRAMS:
            continue
        parsed = ix["parsed"]
        kind, info = parsed["type"], parsed["info"]
        if program == SYSTEM:
            if kind in ("allocate", "assign"):
                key = info["account"]
                _require(key not in accounts and key not in closed and key not in assigned)
                if kind == "allocate":
                    _require(key not in allocated)
                    allocated.add(key)
                elif key in allocated:
                    assigned[key] = info["owner"]
                continue
            _require(kind in ("transfer", "createAccount", "createAccountWithSeed"))
            dst = info["destination" if kind == "transfer" else "newAccount"]
            src, amount = info["source"], _units(info["lamports"])
            if dst in reopening:
                _require(kind == "createAccount" and not native[dst] and dst in closed)
                reopening.remove(dst)
                closed.remove(dst)
                initializing.pop(dst)
                total_in[dst] = total_out[dst] = 0
            _require(src not in accounts and src not in closed and dst not in closed)
            if kind != "transfer":
                _require(not native[dst] and dst not in initializing and dst not in accounts)
                initializing[dst] = (ref, info)
                assigned[dst] = info["owner"]
            elif dst in wrapped:
                unsynced[dst] += amount
            pay(src, dst, amount)
        elif kind in ("initializeAccount", "initializeAccount2", "initializeAccount3"):
            a, mint = info["account"], info["mint"]
            _require(a not in accounts and a not in closed)
            if mint == WSOL or a in temporary:
                index, create = initializing[a]
                matches = [row for row in funding["items"] if row["account"] == a and
                           row["status"] == "CONFIRMED_INITIAL_FUNDING" and row["funding_instruction_ref"] == index]
                row, = matches
                _require(program == create["owner"] == row["token_program"] == TOKEN
                         and index == row["funding_instruction_ref"] and row["payer"] == create["source"]
                         and row["mint"] == mint and row["owner"] == info["owner"] and not before[a]
                         and native[a] == create["lamports"] == _raw(row["amount_raw"]))
                if mint == WSOL:
                    wrapped[a] = 0
                else:
                    units[a] = 0
            accounts[a] = (mint, info["owner"], program, 9 if mint == WSOL else None)
        elif kind in ("transfer", "transferChecked", "transferCheckedWithFee"):
            src, dst = info["source"], info["destination"]
            _require(src in accounts and dst in accounts)
            if src in wrapped or dst in wrapped or info.get("mint") == WSOL:
                src, dst, mint, _, _, qty = _transfer(ix, accounts)
                _require(mint == WSOL)
                wrapped[src] = _units(wrapped[src] - qty)
                wrapped[dst] = _units(wrapped[dst] + qty)
                pay(src, dst, qty)
            elif src in temporary or dst in temporary:
                asset, owner, token, _ = accounts[src]
                other, _, other_token, _ = accounts[dst]
                _require(asset == other == info.get("mint", asset) and token == other_token == program == TOKEN
                         and info["authority"] == owner and kind in ("transfer", "transferChecked")
                         and src != dst)
                qty = _raw(info["amount"] if kind == "transfer" else info["tokenAmount"]["amount"])
                if src in temporary:
                    units[src] = _units(units[src] - qty)
                if dst in temporary:
                    units[dst] = _units(units[dst] + qty)
        elif kind == "syncNative":
            a = info["account"]
            # Existing unsynchronised deposits have no independently known reserve.
            _require(program == TOKEN and a in initializing and unsynced[a] > 0)
            wrapped[a] = _units(wrapped[a] + unsynced.pop(a))
        elif kind == "unwrapLamports":
            src, dst, qty = info["source"], info["destination"], _raw(info["amount"])
            _require(program == TOKEN and info["authority"] == accounts[src][1] and dst == wallet)
            wrapped[src] = _units(wrapped[src] - qty)
            pay(src, dst, qty)
        elif kind == "closeAccount":
            a, dst = info["account"], info["destination"]
            row = by_ref.pop(tuple(ref))
            mint, owner, token, _ = accounts.pop(a)
            _require(row["status"] == "CONFIRMED" and row["instruction_effect"] == "EXECUTED"
                     and row["account"] == a and row["destination"] == dst and row["owner"] == owner
                     and row["close_authority"] == info["owner"] and row["mint"] == mint
                     and row["program_id"] == token == program
                     and row["closed_at_transaction_end"] != row["reinitialized_after_close"]
                     and not after[a] and a not in post
                     and a not in (dst, names[0]) and dst not in closed and dst not in wrapped)
            if row["reinitialized_after_close"]:
                _require(a in initializing and not before[a] and not unsynced[a])
                reopening.add(a)
            value = native[a]
            if dst == wallet:
                _require(program == TOKEN and value > 0)
                if mint == WSOL:
                    _require(owner == wallet and not unsynced[a] and value >= wrapped[a])
                else:
                    _require(units.pop(a) == 0 and value == initializing[a][1]["lamports"])
                results[tuple(ref)] = {
                    "amount_raw": str(value), "basis": "RECONCILED_NATIVE_ACCOUNT_FLOWS",
                    "opening_lamports": str(before[a]), "credits_lamports": str(total_in[a]),
                    "debits_lamports": str(total_out[a]),
                    "wrapped_at_close_raw": str(wrapped[a]) if mint == WSOL else None,
                }
            wrapped.pop(a, None)
            closed.add(a)
            pay(a, dst, value)
        elif kind in ("mintTo", "burn"):
            a = info["account"]
            _require(a not in temporary and a not in wrapped and accounts[a][0] == info["mint"]
                     and accounts[a][2] == program and info["mint"] != WSOL)
        elif kind == "setAuthority":
            _require(info["authorityType"] == "closeAccount")
        else:
            _require(kind in ("initializeImmutableOwner", "getAccountDataSize", "harvestWithheldTokensToMint"))
    _require(not by_ref and {a for a, (asset, _) in post.items() if asset[0] == WSOL} == set(wrapped))
    for a, qty in wrapped.items():
        _require((accounts[a], qty) == post[a] and qty <= after[a])
    _require(not settlements and not reopening and native == after)
    return results


def reconciled_close_refunds(tx, names, wallet, instructions, closures, funding):
    """An unbound movement leaves the amount open, preserving the role evidence."""
    if not any(row.get("destination") == wallet and row.get("status") == "CONFIRMED" for row in closures or ()):
        return {}
    try:
        return _reconcile(tx, names, wallet, instructions, closures, funding)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError):
        return {}
