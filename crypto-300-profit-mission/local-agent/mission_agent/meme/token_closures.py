"""Transaction-local SPL closes in execution order.

A close names its authority and lamport destination. Only token balances,
initialization and account-owner changes establish the holder. Never carry a
binding across a close, even if the same address is reused in this transaction.
"""
from dataclasses import dataclass
import hashlib
import json

from .holder_ranks import PROGRAMS, valid_pubkey

_INIT = {"initializeAccount", "initializeAccount2", "initializeAccount3"}


class HistoricalAccountEvidenceError(ValueError):
    pass


def _address(value):
    return value if valid_pubkey(value) else None


def _authority(info, single, multi):
    values = [info[k] for k in (single, multi) if k in info]
    return _address(values[0]) if len(values) == 1 else None


def _ordered(message, meta, projected):
    outer, groups = message.get("instructions", []), meta.get("innerInstructions")
    if not isinstance(outer, list) or not isinstance(groups, (type(None), list)):
        raise HistoricalAccountEvidenceError("TRANSACTION_INSTRUCTIONS_INVALID")
    inner = {}
    # Older balance-only projections retain group 0 without its parent payload.
    count = max(1, len(outer)) if projected else len(outer)
    for group in groups or []:
        i = group.get("index") if isinstance(group, dict) else None
        if (type(i) is not int or not 0 <= i < count or i in inner
                or not isinstance(group.get("instructions"), list)):
            raise HistoricalAccountEvidenceError("TRANSACTION_INSTRUCTION_ORDER_INVALID")
        inner[i] = group["instructions"]
    for i in range(count):
        if i < len(outer):
            yield i, None, outer[i]
        for j, ix in enumerate(inner.get(i, ())):
            yield i, j, ix


def _token_actions(message, meta, names, projected):
    for i, j, ix in _ordered(message, meta, projected):
        if not isinstance(ix, dict):
            raise HistoricalAccountEvidenceError("TRANSACTION_INSTRUCTIONS_INVALID")
        program = ix.get("programId")
        if "programIdIndex" in ix:
            n = ix["programIdIndex"]
            if (type(n) is not int or not 0 <= n < len(names)
                    or (program is not None and names[n] != program)):
                raise HistoricalAccountEvidenceError("TRANSACTION_PROGRAM_INDEX_INVALID")
            program = names[n]
        if not isinstance(program, str) or program not in PROGRAMS:
            continue
        parsed = ix.get("parsed")
        if isinstance(parsed, dict) and parsed.get("type") == "batch":
            info = parsed.get("info")
            members = info.get("instructions") if isinstance(info, dict) else None
            if not isinstance(members, list) or not members:
                raise HistoricalAccountEvidenceError("TRANSACTION_BATCH_INVALID")
            for k, member in enumerate(members):
                if not isinstance(member, dict) or member.get("type") == "batch":
                    raise HistoricalAccountEvidenceError("TRANSACTION_BATCH_INVALID")
                yield (i, j, k), program, member, None
        else:
            yield (i, j, None), program, parsed, ix.get("accounts")


def _lamports(meta, phase, index, count):
    values = meta.get(phase + "Balances")
    if index is not None and isinstance(values, list) and len(values) == count:
        n = values[index]
        if type(n) is int and 0 <= n < 2**64:
            return n
    return None


@dataclass
class _Lifetime:
    program: str | None
    owner: str | None
    mint: str | None
    basis: str
    initialized: bool = False
    # A pre-token balance does not disclose an existing close delegate.
    close_known: bool = False
    delegate: str | None = None

    @property
    def identity(self):
        return self.program, self.owner, self.mint

    def change(self, program, info):
        kind = info.get("authorityType")
        authority = _authority(info, "authority", "multisigAuthority")
        target = _address(info.get("newAuthority"))
        if self.program != program or not authority:
            return False
        if kind == "accountOwner" and target and authority == self.owner:
            self.owner, self.basis = target, "SET_AUTHORITY"
            return True
        if (kind == "closeAccount" and "newAuthority" in info
                and (target or info["newAuthority"] is None)
                and (not self.close_known or authority == (self.delegate or self.owner))):
            self.close_known, self.delegate = True, target
            return True
        return False


def _balances(rows, names, gaps):
    balances = {}
    for row in rows:
        index = row.get("accountIndex") if isinstance(row, dict) else None
        if type(index) is not int or not 0 <= index < len(names):
            raise HistoricalAccountEvidenceError("TOKEN_BALANCE_INDEX_INVALID")
        account = names[index]
        if account in balances:
            gaps[account] = "DUPLICATE_TOKEN_BALANCE"
        balances[account] = tuple(_address(row.get(k)) for k in ("programId", "owner", "mint"))
    return balances


def _opaque_accounts(accounts, names):
    if not isinstance(accounts, list) or not accounts:
        return names
    result = []
    for value in accounts:
        if type(value) is int and 0 <= value < len(names):
            result.append(names[value])
        elif isinstance(value, str) and value in names:
            result.append(value)
        else:
            return names
    return result


def _closure_rows(message, meta, names, *, projected=False):
    actions = list(_token_actions(message, meta, names, projected))
    if not any(isinstance(body, dict) and body.get("type") == "closeAccount" for _, _, body, _ in actions):
        return []
    indexes = {name: i for i, name in enumerate(names)}
    gaps, last_closed, rows = {}, {}, []
    pre, post = meta.get("preTokenBalances"), meta.get("postTokenBalances")
    complete = isinstance(pre, list) and isinstance(post, list) and isinstance(meta.get("innerInstructions"), list)
    before = _balances(pre if isinstance(pre, list) else [], names, gaps)
    after = _balances(post if isinstance(post, list) else [], names, gaps)
    states = {key: _Lifetime(*identity, "PRE_TOKEN_BALANCE") for key, identity in before.items()}
    for (i, j, k), program, parsed, accounts in actions:
        op = parsed.get("type") if isinstance(parsed, dict) else None
        if not isinstance(op, str) or not op:
            for key in _opaque_accounts(accounts, names):
                gaps[key] = "OPAQUE_TOKEN_INSTRUCTION"
            continue
        if op not in _INIT and op not in ("closeAccount", "setAuthority"):
            continue
        info = parsed.get("info")
        info = info if isinstance(info, dict) else {}
        account = _address(info.get("account"))
        if op == "setAuthority":
            account = account or _address(info.get("mint"))
        if account is None:
            # A malformed write can target any of its supplied accounts. Do
            # not let an unbound authority change silently preserve ownership.
            for key in _opaque_accounts(accounts, names):
                gaps[key] = "TOKEN_TARGET_UNVERIFIED"
        if account not in indexes:
            gaps[account] = "ACCOUNT_NOT_INDEXED"
        if op in _INIT:
            owner, mint = _address(info.get("owner")), _address(info.get("mint"))
            if account in states:
                gaps[account] = "CONFLICTING_INITIALIZATION"
            if not owner or mint not in indexes or (op == "initializeAccount" and owner not in indexes):
                gaps[account] = "INITIALIZATION_UNVERIFIED"
            states[account] = _Lifetime(program, owner, mint, "INITIALIZE_ACCOUNT",
                                        initialized=True, close_known=True)
            previous = last_closed.pop(account, None)
            if previous is not None:
                previous["reinitialized_after_close"] = True
            continue
        if op == "setAuthority":
            if account not in states or not states[account].change(program, info):
                gaps[account] = "UNVERIFIED_AUTHORITY_CHANGE"
            continue

        state = states.pop(account, None)
        authority = _authority(info, "owner", "multisigOwner")
        destination = _address(info.get("destination"))
        if account in last_closed:
            gaps[account] = "REPEATED_CLOSE_WITHOUT_INITIALIZATION"
        elif not state or not state.owner or not state.mint:
            gaps.setdefault(account, "HOLDER_EVIDENCE_MISSING")
        elif state.program != program:
            gaps[account] = "TOKEN_PROGRAM_MISMATCH"
        elif state.close_known and authority != (state.delegate or state.owner):
            gaps[account] = "CLOSE_AUTHORITY_MISMATCH"
        elif (not authority or not destination or destination == account
              or (not projected and (authority not in indexes or destination not in indexes))):
            gaps[account] = "CLOSE_PARTIES_UNVERIFIED"
        row = dict(account=account, program_id=program, close_authority=authority,
                   destination=destination, owner=state.owner if state else None,
                   mint=state.mint if state else None, owner_basis=state.basis if state else None,
                   initialized_in_transaction=bool(state and state.initialized),
                   reinitialized_after_close=False, outer_index=i, inner_index=j, batch_index=k)
        last_closed[account] = row
        rows.append(row)

    # A later initialization proves a different lifetime only if the resulting
    # account is also closed or agrees with its final balance and lamports.
    for row in rows:
        account = row["account"]
        index = indexes.get(account)
        start = _lamports(meta, "pre", index, len(names))
        end = _lamports(meta, "post", index, len(names))
        current = states.get(account)
        if not complete or start is None or (account in before and not start):
            gaps.setdefault(account, "TRANSACTION_EVIDENCE_INCOMPLETE")
        if current:
            if not end or current.identity != after.get(account):
                gaps.setdefault(account, "REINITIALIZATION_UNVERIFIED")
        elif end != 0 or account in after:
            gaps.setdefault(account, "END_STATE_UNVERIFIED")
        gap = gaps.get(account)
        if gap:
            row.update(owner=None, mint=None, owner_basis=None, closed_at_transaction_end=None)
        else:
            row["closed_at_transaction_end"] = not row["reinitialized_after_close"]
        row.update(reason=gap, status="PENDING" if gap else "CONFIRMED")
    return rows


def closed_pre_accounts(message, meta, names):
    """Match only the original balance's lifetime. Never synthesize a balance."""
    projected = not all(isinstance(key, dict) and "signer" in key for key in message["accountKeys"])
    try:
        rows = _closure_rows(message, meta, names, projected=projected)
    except HistoricalAccountEvidenceError:
        # A malformed instruction tree cannot prove any close. Keep independently
        # validated balance observations. The dedicated closure API remains strict.
        return set()
    return {(r["account"], r["owner"], r["mint"], r["program_id"]) for r in rows
            if r["closed_at_transaction_end"] and not r["initialized_in_transaction"]}


def observe_token_closures(tx, signature, *, expected_slot=None):
    """One record per recognized SPL close in a successful jsonParsed transaction."""
    if not isinstance(tx, dict) or type(tx.get("slot")) is not int or tx["slot"] <= 0:
        raise HistoricalAccountEvidenceError("TRANSACTION_CONTEXT_UNAVAILABLE")
    if expected_slot is not None and (type(expected_slot) is not int or tx["slot"] != expected_slot):
        raise HistoricalAccountEvidenceError("TRANSACTION_SLOT_CONFLICT")
    meta, transaction = tx.get("meta"), tx.get("transaction")
    if (not isinstance(transaction, dict) or not isinstance(transaction.get("signatures"), list)
            or not isinstance(signature, str) or not signature or transaction["signatures"][:1] != [signature]):
        raise HistoricalAccountEvidenceError("TRANSACTION_IDENTITY_MISMATCH")
    if not isinstance(meta, dict) or "err" not in meta:
        raise HistoricalAccountEvidenceError("TRANSACTION_SUCCESS_UNVERIFIED")
    if meta["err"] is not None:
        return []
    message = transaction.get("message")
    keys = message.get("accountKeys") if isinstance(message, dict) else None
    if not keys or not isinstance(keys, list):
        raise HistoricalAccountEvidenceError("ACCOUNT_KEYS_UNAVAILABLE")
    if message.get("addressTableLookups") and any(not isinstance(k, dict) for k in keys):
        raise HistoricalAccountEvidenceError("LOOKUP_KEYS_UNRESOLVED")
    names = [k.get("pubkey") if isinstance(k, dict) else k for k in keys]
    if len(names) > 256 or any(not valid_pubkey(k) for k in names) or len(set(names)) != len(names):
        raise HistoricalAccountEvidenceError("ACCOUNT_KEYS_INVALID")
    rows = _closure_rows(message, meta, names)
    if rows:
        digest = hashlib.sha256(json.dumps(tx, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        for row in rows:
            row.update(signature=signature, slot=tx["slot"], response_sha256=digest)
    return rows
