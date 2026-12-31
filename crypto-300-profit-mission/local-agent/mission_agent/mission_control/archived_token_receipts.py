"""Reconcile executed Token-2022 transfers against each destination's spendable balance.

A transaction may credit an account more than once, then spend some of the
receipts. Never divide a shortfall among instructions or label it as a fee
without an explicit checked fee. Gross legs and ownership remain unchanged.
"""
from collections import defaultdict

from ..frank.parser import _program_id, checked_u64, spl_amount
from ..meme.holder_ranks import valid_pubkey
from .ata_backfill import TOKEN_2022
from .wallet_facts import _integer

_TRANSFERS = {"transfer", "transferChecked", "transferCheckedWithFee"}
_INITIALIZE = {"initializeAccount", "initializeAccount2", "initializeAccount3"}
_SUPPLY = {"mintTo", "mintToChecked", "burn", "burnChecked"}
_LIMIT = 2**64 - 1


def _check(condition):
    if not condition:
        raise ValueError("UNRECONCILED_TOKEN_FLOW")


def _quantity(raw):
    return checked_u64(raw) if type(raw) is int else spl_amount(raw)


def _checked(value, decimals):
    _check(_integer(value["decimals"], high=255) == decimals)
    return _quantity(value["amount"])


def _account(account, rows, ops):
    """One unbroken lifetime. Solve feasible balances forwards, then backwards."""
    opening, closing = rows.get("pre", []), rows.get("post", [])
    _check(len(opening) <= 1 and len(closing) <= 1)
    _check(all(_integer(b["accountIndex"], high=255) is not None for b in opening + closing))
    balances = opening + closing
    starts = [f for _, kind, f in ops if kind in _INITIALIZE]
    ends = [f for _, kind, f in ops if kind == "closeAccount"]
    _check(len(starts) + len(opening) == 1 and len(ends) + len(closing) == 1)
    identity = (balances or starts)[0]
    mint, owner = identity["mint"], identity["owner"]
    _check(valid_pubkey(owner) and valid_pubkey(mint) and valid_pubkey(account))
    _check(all(b["owner"] == owner and b["mint"] == mint for b in balances + starts))
    _check(all(b["programId"] == TOKEN_2022 for b in balances))
    precisions = {b["uiTokenAmount"]["decimals"] for b in balances}
    for _, kind, info in ops:
        if kind in _TRANSFERS and kind != "transfer":
            precisions.add(info["tokenAmount"]["decimals"])
    decimals, = precisions
    _check(_integer(decimals, high=255) is not None)
    pre = _checked(opening[0]["uiTokenAmount"], decimals) if opening else 0
    post = _checked(closing[0]["uiTokenAmount"], decimals) if closing else 0
    harvested = False
    live = bool(opening)
    low = high = pre
    incoming, outgoing, supply = [], 0, 0
    intervals = []
    for ref, kind, info in ops:
        if kind == "initializeImmutableOwner" and not live:
            continue
        if kind in _INITIALIZE:
            _check(not live)
            live = True
            continue
        _check(live)
        if kind == "closeAccount":
            live = False
            continue
        if kind == "harvestWithheldTokensToMint":
            _check(info["mint"] == mint)
            harvested = True
            continue
        if kind == "setAuthority" and info.get("authorityType") == "closeAccount":
            continue
        if kind in ("approve", "approveChecked", "revoke", "freezeAccount", "thawAccount"):
            continue
        _check(kind in _TRANSFERS or kind in _SUPPLY)
        checked = kind.endswith("Checked") or kind == "transferCheckedWithFee"
        if checked or kind in _SUPPLY:
            _check(info["mint"] == mint)
        qty = _checked(info["tokenAmount"], decimals) if checked else _quantity(info["amount"])
        leg = None
        if kind in _SUPPLY:
            lo = hi = qty if kind.startswith("mint") else -qty
            supply += lo
        elif info["destination"] == account:
            fee = _checked(info["feeAmount"], decimals) if kind == "transferCheckedWithFee" else None
            _check(fee is None or fee <= qty)
            hi = qty - (fee or 0)
            lo = hi if fee is not None or kind == "transfer" else 0
            leg = {"instruction_ref": ref, "source_account": info["source"], "gross_raw": str(qty),
                   "explicit_fee_raw": str(fee) if fee is not None else None, "received_raw": None}
            incoming.append(leg)
        else:
            outgoing += qty
            lo = hi = -qty
        intervals.append((low, high, lo, hi, leg))
        low, high = max(0, low + lo), min(_LIMIT, high + hi)
        _check(low <= high)
    _check(live == bool(closing) and low <= post <= high)
    # A native close can return a nonzero token balance. If the balance
    # equation alone is ambiguous, require an observed harvest on this
    # fee-bearing mint or precision incompatible with native lamports.
    if ends:
        _check(harvested or decimals != 9 or low == high == 0)
    low = high = post
    for before_min, before_max, lo, hi, leg in reversed(intervals):
        if leg is not None:
            minimum, maximum = max(lo, low - before_max), min(hi, high - before_min)
            _check(minimum <= maximum)
            if minimum == maximum:
                leg["received_raw"] = str(minimum)
        low, high = max(before_min, low - hi), min(before_max, high - lo)
        _check(low <= high)
    gross = sum(int(line["gross_raw"]) for line in incoming)
    actual = post - pre + outgoing - supply
    _check(0 <= actual <= gross)
    return {"account": account, "owner": owner, "mint": mint, "decimals": decimals,
            "pre_raw": str(pre) if opening else None, "post_raw": str(post) if closing else None,
            "initialized": bool(starts), "closed": bool(ends), "status": "VERIFIED",
            "gross_raw": str(gross), "received_raw": str(actual), "difference_raw": str(gross - actual),
            "balance_change_raw": str(post - pre), "outgoing_raw": str(outgoing), "supply_change_raw": str(supply),
            "explicit_fee_raw": str(gross - actual) if all(x["explicit_fee_raw"] is not None for x in incoming) else None,
            "legs": incoming}


def reconcile_receipts(instructions, names, snapshots, wallet):
    """Check both endpoints. A bad account invalidates only connected transfers."""
    events = defaultdict(list)
    neighbors = defaultdict(set)
    destinations = set()
    blocked = set()
    for ref, ix in instructions:
        if _program_id(ix, names) != TOKEN_2022:
            continue
        op = ix.get("parsed") or {}
        kind, info = op.get("type"), op.get("info") or {}
        if kind in _TRANSFERS:
            src, dst = info["source"], info["destination"]
            if src == dst:
                continue  # SPL self-transfers have no balance effect.
            destinations.add(dst)
            neighbors[src].add(dst)
            neighbors[dst].add(src)
            events[src].append((ref, kind, info))
            events[dst].append((ref, kind, info))
        elif kind == "harvestWithheldTokensToMint":
            for account in info["sourceAccounts"]:
                events[account].append((ref, kind, info))
        elif "account" in info:
            events[info["account"]].append((ref, kind, info))
        elif kind not in ("getAccountDataSize", "initializeMint", "initializeMint2",
                           "initializeMetadataPointer", "initializeTokenMetadata", "updateTokenMetadataAuthority"):
            # An opaque token operation can move spendable units without
            # exposing its endpoints. The other archived evidence survives.
            return None
    if not destinations:
        return []
    by_name = {names[i]: sides for i, sides in snapshots.items() if 0 <= i < len(names)}
    resolved = {}
    for account in neighbors:
        try:
            _check(account in names)
            resolved[account] = _account(account, by_name.get(account, {}), events[account])
        except (KeyError, ValueError, TypeError, AttributeError):
            blocked.add(account)
    for account, entry in resolved.items():
        for peer in neighbors[account]:
            other = resolved.get(peer)
            if not other or any(other[k] != entry[k] for k in ("mint", "decimals")):
                blocked.add(account)
    queue = list(blocked)
    while queue:
        for peer in neighbors[queue.pop()] - blocked:
            blocked.add(peer)
            queue.append(peer)
    result = []
    for account in sorted(destinations):
        if account in blocked:
            if valid_pubkey(account):
                result.append({"account": account, "status": "UNRESOLVED", "received_raw": None,
                               "difference_raw": None, "explicit_fee_raw": None, "legs": []})
            continue
        row = resolved[account]
        row["wallet_owned"] = row["owner"] == wallet
        result.append(row)
    return result


def attach_receipts(fact, instructions, names, snapshots):
    try:
        rows = reconcile_receipts(instructions, names, snapshots, fact["wallet"])
    except (AttributeError, KeyError, TypeError, ValueError, IndexError):
        rows = None
    if rows == []:
        return
    fact["token_2022_receipts"] = rows
    by_ref = {(tuple(leg["instruction_ref"]), row["account"]): (row, leg)
              for row in rows or [] for leg in row["legs"]}
    for item in fact["token_transfers"] or []:
        key = tuple(item["instruction_ref"]), item["destination_account"]
        if key in by_ref:
            row, leg = by_ref[key]
            if (row["mint"] == item["mint"] and leg["source_account"] == item["source_account"]
                    and leg["gross_raw"] == item["raw_amount"]):
                item["destination_received_raw"] = leg["received_raw"]
