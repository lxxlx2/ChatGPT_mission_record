"""Original + fresh parser only. Route receipts never authorize positions, signals or mail."""
from collections import Counter, defaultdict

from ..frank.parser import WSOL, ParsedTransaction
from ..meme.fomo_crosschain import SOL_ROUTERS, b58decode
from ..meme.holder_ranks import LEGACY_TOKEN_PROGRAM, PROGRAMS
from .buy_admission import EXCLUDED_MINTS, _units, exact_mint
from .classifier import USDT
from .policy import USDC

QUOTE_UNITS = {USDC: ("USDC", 6), USDT: ("USDT", 6), WSOL: ("SOL", 9)}

SYSTEM = "11111111111111111111111111111111"
_DFLOW = "DF1ow4tspfHX9JwWJsAb9epbkA8hmpSEAtxXy1V27QBH"
_EVENT_AUTHORITY = "8xeaWCsJYxRoudEZGJWURdfrtFhLYZz9b4iHJnW5tb3d"

def _require(condition):
    if not condition:
        raise ValueError("INCOMPLETE_ROUTE")

def _movement(ix, flow, wallet, owner, precision):
    parsed, info, asset = ix["parsed"], ix["parsed"]["info"], flow["mint"]
    _require(ix["programId"] in PROGRAMS and parsed["type"] in ("transfer", "transferChecked")
             and info["source"] == flow["source"] and info["destination"] == flow["destination"])
    for key in ("source", "destination"):
        token, account_owner, program = owner[info[key]]
        _require(token == asset and program == ix["programId"]
                 and (account_owner == wallet) == ((key == "source") == (flow["direction"] == "OUT")))
    if parsed["type"] == "transferChecked":
        _require(info["mint"] == asset and info["tokenAmount"]["decimals"] == precision[asset])
    _require(flow["direction"] == "IN" or (flow["direction"] == "OUT" and info["authority"] == wallet))
    raw = (info["tokenAmount"] if parsed["type"] == "transferChecked" else info)["amount"]
    _require(raw == flow["raw_amount"] and 0 < int(raw) < 2**64)
    return int(raw)

def _dflow_fee(router, inner, calls, owner, vaults, direct, quote, wallet):
    """Match the fee relay and every SwapEvent byte-for-byte. Events cannot apportion retained inventory."""
    try:
        _require(direct and router["programId"] == _DFLOW and router["stackHeight"] == 1
                 and _EVENT_AUTHORITY in router["accounts"]
                 and _DFLOW in router["accounts"] and len(router["data"]) <= 1700
                 and b58decode(router["data"])[:8] == bytes.fromhex("f8c69e91e17587c8"))
        # Only the observed input-fee layout: signer -> relay -> recipient, then self-CPI.
        for ix in inner[:2]:
            _require(ix["programId"] == LEGACY_TOKEN_PROGRAM and ix["stackHeight"] == 2
                     and ix["parsed"]["type"] == "transfer" and ix["parsed"]["info"]["amount"] == str(direct))
        first, second = (ix["parsed"]["info"] for ix in inner[:2])
        via, dest = second["source"], second["destination"]
        _require(first["authority"] == wallet and first["destination"] == via and dest in router["accounts"]
                 and owner[via] == (quote, second["authority"], LEGACY_TOKEN_PROGRAM)
                 and owner[dest][0] == quote and owner[dest][1] != wallet and via != dest
                 and vaults[via] == 0 and vaults[dest] == direct)
        fee = bytes.fromhex("e445a52e51cb9a1d494f4e7fb8d50ddc")  # Anchor self-CPI + FeeEvent
        swap = bytes.fromhex("e445a52e51cb9a1d40c6cde8260871e2")  # Anchor self-CPI + SwapEvent
        expected = {2: fee + b58decode(dest) + b58decode(quote) + direct.to_bytes(8, "little")}
        transfers, changes = {0, 1}, Counter({dest: direct})
        for parent, group in calls.items():
            for f in group:
                transfers.add(f["inner_index"])
                out = f["direction"] == "OUT"
                changes[f["destination" if out else "source"]] += (1 if out else -1) * int(f["raw_amount"])
            i = next(j for j in range(parent + 1, len(inner)) if inner[j]["stackHeight"] == 2)
            payload = swap + b58decode(inner[parent]["programId"])
            for direction in ("OUT", "IN"):
                legs = [f for f in group if f["direction"] == direction]
                amount = sum(int(f["raw_amount"]) for f in legs)
                payload += b58decode(legs[0]["mint"]) + amount.to_bytes(8, "little")
            expected[i] = payload
        for i, ix in enumerate(inner):
            if ix["programId"] == _DFLOW:
                _require(ix["stackHeight"] == 2 and ix["accounts"] == [_EVENT_AUTHORITY]
                         and len(ix["data"]) <= 175 and b58decode(ix["data"]) == expected.pop(i))
            if ix["programId"] in PROGRAMS and ix["parsed"]["type"] in ("transfer", "transferChecked"):
                transfers.remove(i)
        return not expected and not transfers and all(vaults[k] == v for k, v in changes.items())
    except (IndexError, KeyError, TypeError, ValueError, StopIteration, OverflowError):
        return False

def _matched_legs(by_call, target, precision, funded_accounts, owner, inner, quote):
    """Report pool exchanges, never allocate router fees or retained inventory."""
    matches, candidates, covered = [], {}, set()
    visits = Counter(f["mint"] for group in by_call.values() for f in group)
    for parent, group in sorted(by_call.items()):
        # Multiple sends/receipts in the same pool call may include fees.
        if len(group) != 2:
            continue
        debit, credit = sorted(group, key=lambda f: f["direction"] != "OUT")
        # Simultaneous movements against different counterparties do not
        # establish the exchange rate for this particular leg.
        pool = owner[credit["source"]][1]
        if (debit["direction"] != "OUT" or credit["direction"] != "IN"
                or owner[debit["destination"]][1] != pool or pool not in inner[parent]["accounts"]
                or inner[credit["inner_index"]]["parsed"]["info"].get("authority") != pool):
            continue
        spent, received = debit["mint"], credit["mint"]
        if spent == quote and received != target:
            if (visits[received] == 2 and credit["destination"] not in funded_accounts
                    and precision.get(received) is not None and exact_mint(received)):
                candidates[received] = (parent, debit, credit)
            continue
        if received != target:
            continue
        leg = {"quantity": _units(credit["raw_amount"], precision[target])}
        if spent != quote:
            if spent not in candidates:
                continue
            start, first, hop = candidates[spent]
            if hop["destination"] != debit["source"] or hop["raw_amount"] != debit["raw_amount"]:
                continue
            leg.update(via_mint=spent, via_quantity=_units(hop["raw_amount"], precision[spent]))
            debit = first
        leg["paid"] = _units(debit["raw_amount"], precision[quote])
        if all(leg.values()):
            matches.append(leg)
            covered.add(parent)
            if spent != quote:
                covered.add(start)
    return matches, covered

def _residual_legs(by_call, covered, target, precision, owner, inner, vault_deltas, retained, quote):
    """Retained inventory is unpriced. Multiple recipients can share a gross wallet debit."""
    starts, legs, vaults = {}, [], set()
    for parent, group in sorted(by_call.items()):
        if parent in covered:
            continue
        sends = [f for f in group if f["direction"] == "OUT"]
        credits = [f for f in group if f["direction"] == "IN"]
        if not sends or len(credits) != 1:
            return []
        credit = credits[0]
        pool = owner[credit["source"]][1]
        if (pool not in inner[parent]["accounts"]
                or inner[credit["inner_index"]]["parsed"]["info"].get("authority") != pool
                or sum(owner[f["destination"]][1] == pool for f in sends) != 1):
            return []
        # Require a separate, fully reconciled counterparty account for
        # each movement, including small additional debits in this call.
        for f in group:
            out = f["direction"] == "OUT"
            vault = f["destination"] if out else f["source"]
            expected = (1 if out else -1) * int(f["raw_amount"])
            if vault in vaults or vault_deltas[vault] != expected:
                return []
            vaults.add(vault)
        # _extract has already proved a single outgoing mint per call.
        via = sends[0]["mint"]
        if via == quote:
            mint = credit["mint"]
            if len(sends) != 1 or mint not in retained or mint in starts:
                return []
            starts[mint] = (sends[0], credit)
            continue
        if via not in starts or credit["mint"] != target:
            return []
        debit, hop = starts.pop(via)
        incoming = int(hop["raw_amount"])
        outgoing = sum(int(f["raw_amount"]) for f in sends)
        if (any(f["source"] != hop["destination"] for f in sends)
                or incoming - outgoing != retained[via]):
            return []
        leg = dict(input_amount=_units(debit["raw_amount"], precision[quote]), via_mint=via,
                   via_received=_units(hop["raw_amount"], precision[via]),
                   via_spent=_units(str(outgoing), precision[via]),
                   via_retained=_units(str(retained[via]), precision[via]),
                   quantity=_units(credit["raw_amount"], precision[target]))
        if not all(leg.values()):
            return []
        legs.append(leg)
    if starts or Counter(leg["via_mint"] for leg in legs) != Counter(retained.keys()):
        return []
    return legs

def _temporary_sol(ev, outer, route, temporary, refunds, owner, flows):
    """Reconcile the decoded WSOL payment, never price a fee/rent balance delta."""
    wallet = ev["wallet"]
    proof, = ev["decoded_transient_token_flows"]
    account = proof["account"]
    debit = int(proof["net_transfer_raw"])
    _require(proof["mint"] == WSOL and proof["decimals"] == 9 and proof["owner"] == wallet
             and account in temporary & refunds and owner[account] == (WSOL, wallet, LEGACY_TOKEN_PROGRAM)
             and debit < 0 and debit == int(ev["fee_adjusted_SOL_delta_lamports"])
             and all(f["source"] == account for f in flows if f["mint"] == WSOL))
    # A single explicit top-up, sync and later closure prove the wrapping.
    funded = synced = returned = False
    for i, ix in enumerate(outer):
        parsed = ix.get("parsed", {})
        info = parsed.get("info", {})
        if ix["programId"] == SYSTEM and info.get("destination") == account:
            _require(not funded and i < route and parsed["type"] == "transfer"
                     and info["source"] == wallet and info["lamports"] == -debit)
            funded = True
        if ix["programId"] != LEGACY_TOKEN_PROGRAM or info.get("account") != account:
            continue
        if parsed["type"] == "syncNative":
            _require(funded and not synced and i < route)
            synced = True
        elif parsed["type"] == "closeAccount":
            _require(i > route and not returned and info["owner"] == info["destination"] == wallet)
            returned = True
    _require(synced and returned)
    return {account: debit}

def _extract(tx, event):
    ev, wallet = event["evidence"], event["wallet"]
    original = ParsedTransaction(tx)
    meta, msg = original.meta, original.message
    _require(event["classification"] in ("UNKNOWN_NEEDS_REVIEW", "ACTIVE_TRADE")
             and meta["err"] is None and ev["tx_err"] is None and ev["wallet"] == wallet
             and event["frank_is_signer"] is True and ev["wallet_is_signer"] is True
             and tx["transaction"]["signatures"][0] == event["signature"] == ev["signature"]
             and tx["slot"] == event["slot"] and tx["blockTime"] == event["block_time"])
    keys = [a["pubkey"] for a in msg["accountKeys"]]
    _require(len(keys) == len(set(keys)) and msg["accountKeys"][keys.index(wallet)]["signer"] is True)
    flows = ev["wallet_token_transfer_flows"]
    route, = {f["outer_index"] for f in flows if f["scope"] == "inner"}
    outer, inner = original.trace.outer, list(original.trace.inner[route])
    router = outer[route]
    _require(router["programId"] in SOL_ROUTERS and wallet in router["accounts"] and set(router["accounts"]) <= set(keys))
    seen, by_call, changes = set(), defaultdict(list), Counter()
    received, spent, other, direct = set(), set(), 0, 0
    owner, precision = {}, {asset: dp for asset, (_, dp) in QUOTE_UNITS.items()}
    deltas, funded, vault_deltas = Counter(), set(), Counter()
    for sign, accounts in zip((-1, 1), original.accounts):
        for address, ((asset, who, program, dp), raw) in accounts.items():
            identity = (asset, who, program)
            _require((asset not in QUOTE_UNITS or program == LEGACY_TOKEN_PROGRAM)
                     and precision.setdefault(asset, dp) == dp and owner.setdefault(address, identity) == identity)
            (deltas if who == wallet else vault_deltas)[address] += sign * raw
            if raw and who == wallet:
                funded.add(address)
    temporary, closed, harvested, refunds = set(), set(), set(), set()
    for _, ix in original.instructions:
        if ix["programId"] not in PROGRAMS:
            continue
        parsed = ix["parsed"]
        info = parsed.get("info", {})
        if parsed["type"] in ("initializeAccount", "initializeAccount2", "initializeAccount3"):
            account = info["account"]
            _require(account in keys)
            identity = (info["mint"], info["owner"], ix["programId"])
            if account not in owner:
                temporary.add(account)
            _require(owner.setdefault(account, identity) == identity)
        elif parsed["type"] == "closeAccount" and info["owner"] == wallet:
            closed.add(info["account"])
            if info["destination"] == wallet:
                refunds.add(info["account"])
        elif parsed["type"] == "harvestWithheldTokensToMint" and ix["programId"] != LEGACY_TOKEN_PROGRAM:
            for address in info["sourceAccounts"]:
                if owner.get(address) == (info["mint"], wallet, ix["programId"]):
                    harvested.add(info["mint"])
    _require(temporary <= closed)
    balances, decimals = Counter(), {}
    for b in ev["token_balance_deltas"]:
        if b["wallet_owned"]:
            asset = b["mint"]
            balances[asset] += int(b["delta"])
            _require(decimals.setdefault(asset, b["decimals"]) == b["decimals"])
    # A quoted intermediate can be closed. Only the sent, never received input pays.
    incoming = {f["mint"] for f in flows if f["direction"] == "IN" and f["scope"] == "inner"}
    outgoing = {f["mint"] for f in flows if f["direction"] == "OUT" and f["scope"] == "inner"}
    quote, = outgoing - incoming
    currency, quote_dp = QUOTE_UNITS[quote]
    wrapped = {}
    if quote == WSOL and any(f["mint"] == WSOL and f["source"] in temporary for f in flows):
        _require(not balances[WSOL])
        wrapped = _temporary_sol(ev, outer, route, temporary, refunds, owner, flows)
        balances[quote], decimals[quote] = sum(wrapped.values()), quote_dp
    _require(balances[quote] < 0 and decimals[quote] == quote_dp)
    for flow in flows:
        asset, i, j = flow["mint"], flow["outer_index"], flow["inner_index"]
        _require((i, j) not in seen)
        seen.add((i, j))
        out = flow["direction"] == "OUT"
        deltas[flow["source" if out else "destination"]] += (1 if out else -1) * int(flow["raw_amount"])
        if flow["scope"] != "inner":
            _require(flow["scope"] == "outer" and i > route and asset == quote and j == -1
                     and flow["direction"] == "OUT" and flow["destination"] not in router["accounts"])
            other += _movement(outer[i], flow, wallet, owner, precision)
            continue
        _require(i == route and j >= 0 and flow["source"] in router["accounts"]
                 and flow["destination"] in router["accounts"])
        amount = _movement(inner[j], flow, wallet, owner, precision)
        (spent if out else received).add(asset)
        changes[asset] += -amount if out else amount
        # A step may use its own incoming tokens, never earlier inventory.
        _require(asset == quote or changes[asset] >= 0)
        if inner[j]["stackHeight"] == 2:
            _require(out and asset == quote)
            direct += amount
            continue
        parent = next(k for k in range(j - 1, -1, -1) if inner[k]["stackHeight"] == 2)
        _require(inner[j]["stackHeight"] == 3 and inner[parent]["programId"] not in PROGRAMS
                 and inner[parent]["programId"] != SYSTEM and inner[parent]["programId"] in router["accounts"]
                 and {flow["source"], flow["destination"]} <= set(inner[parent]["accounts"]))
        by_call[parent].append(flow)
    target, = received - spent - {WSOL}
    _require(exact_mint(target) and target not in EXCLUDED_MINTS and quote not in received
             and balances[target] > 0 and changes[quote] - other == balances[quote]
             and changes[quote] < 0 and changes[target] >= balances[target])
    _require(all(delta >= 0 or asset in (quote, WSOL) for asset, delta in balances.items()))
    _require(all(not delta or asset in received or asset == quote for asset, delta in balances.items()))
    for asset in received - {WSOL}:
        if changes[asset] == balances[asset]:
            continue
        # Token-2022 may withhold in transit. Only a proven net receipt
        # or a closed intermediate that harvested its fees is usable.
        _require(changes[asset] > balances[asset] and (
            (asset == target and all(owner[f["destination"]][2] != LEGACY_TOKEN_PROGRAM
                                     for f in flows if f["mint"] == asset))
            or (asset in harvested and not balances[asset])))
    # Connect each pool's input and output in the same CPI. Unrelated credits,
    # a second terminal asset or an unrelated payment cannot prove this buy.
    reachable = {quote}
    unwrapped, pool_payment = 0, None
    for parent, group in sorted(by_call.items()):
        outgoing = {f["mint"] for f in group if f["direction"] == "OUT"}
        incoming = {f["mint"] for f in group if f["direction"] == "IN"}
        if not outgoing and incoming == {target} and WSOL in reachable:
            # Unwrapped WSOL must be consumed by a system transfer to the
            # same pool that actually sent the target, in its swap call.
            pool, = {owner[f["source"]][1] for f in group}
            end = next((k for k in range(parent+1, len(inner)) if inner[k]["stackHeight"] == 2), len(inner))
            pay, = [ix["parsed"]["info"] for ix in inner[parent+1:end] if ix["programId"] == SYSTEM
                    and ix["parsed"]["type"] == "transfer" and ix["parsed"]["info"]["source"] == wallet]
            unwrap, = [ix["parsed"]["info"] for ix in inner[:parent] if ix["programId"] == LEGACY_TOKEN_PROGRAM
                       and ix["parsed"]["type"] == "unwrapLamports"]
            _require(unwrap["authority"] == unwrap["destination"] == wallet and pay["destination"] == pool
                     and any(f["mint"] == WSOL and f["destination"] == unwrap["source"] for f in flows)
                     and unwrapped == 0 and int(unwrap["amount"]) == pay["lamports"] > 0)
            unwrapped = pay["lamports"]
            pool_payment = pay
            outgoing = {WSOL}
        _require(len(outgoing) == 1 and outgoing <= reachable and len(incoming) == 1
                 and outgoing.isdisjoint(incoming))
        reachable.update(incoming)
    _require(target in reachable and (quote == WSOL or changes[WSOL] == unwrapped))
    qty = _units(str(balances[target]), decimals[target])
    _require(qty is not None)
    result = dict(mint=target, signature=event["signature"], slot=event["slot"], at=event["block_time"],
                  quantity=qty, paid=None, currency=None)
    # A separate SOL payment inside this route is not part of the quote debit. Permit
    # only the matched unwrap and a return of the temporary account deposit.
    deposits = Counter()
    for ix in inner:
        if ix["programId"] != SYSTEM:
            continue
        parsed = ix["parsed"]
        info = parsed["info"]
        if parsed["type"] == "createAccount" and info["newAccount"] in temporary & refunds:
            deposits[(info["source"], info["lamports"])] += 1
        if info.get("source") == wallet and info is not pool_payment:
            key = (info.get("destination"), info.get("lamports"))
            if parsed["type"] != "transfer" or deposits[key] <= 0:
                return result
            deposits[key] -= 1
    if quote != WSOL and balances[WSOL] != 0:
        # A pre-existing WSOL account may be closed back to the signer.
        closed = [ix["parsed"]["info"] for ix in outer[route+1:] if ix["programId"] == LEGACY_TOKEN_PROGRAM
                  and ix["parsed"]["type"] == "closeAccount" and ix["parsed"]["info"]["destination"] == wallet
                  and ix["parsed"]["info"]["owner"] == wallet]
        if not (balances[WSOL] < 0 and len(closed) == 1 and changes[WSOL] == 0
                and owner.get(closed[0]["account"]) == (WSOL, wallet, LEGACY_TOKEN_PROGRAM)
                and meta["postBalances"][keys.index(wallet)] - meta["preBalances"][keys.index(wallet)] == -balances[WSOL]):
            return result
    paid = _units(str(-changes[quote]), quote_dp)
    payment = dict(currency=currency, instruction_index=route, wallet_amount=_units(str(-balances[quote]), quote_dp),
                   other_outflow=_units(str(other), quote_dp) if other else "0")
    residuals = [{"mint": asset, "quantity": _units(str(delta), decimals[asset])}
                 for asset, delta in sorted(balances.items()) if delta and asset not in (target, quote, WSOL)]
    if residuals:
        # Several net assets for one payment. The route debit is proven but
        # the full target cost is not, even if one pool leg can be matched.
        if (not paid or not payment["wallet_amount"] or (other and not payment["other_outflow"])
                or any(not r["quantity"] or not exact_mint(r["mint"]) for r in residuals)
                or (quote != WSOL and balances[WSOL]) or unwrapped):
            return result
        # Reconcile each account separately. Mint-wide sums alone could hide
        # unrelated inventory or transfers across two accounts of the signer.
        deltas.update(wrapped)
        if any(deltas.values()):
            return result
        payment.update(route_amount=paid, residuals=residuals)
        legs, covered = _matched_legs(by_call, target, precision, funded, owner, inner, quote)
        if legs:
            payment["matched_legs"] = legs
        if balances[target] == changes[target]:
            retained = {r["mint"]: balances[r["mint"]] for r in residuals}
            split = _residual_legs(by_call, covered, target, precision, owner, inner, vault_deltas, retained, quote)
            if split:
                payment["residual_legs"] = split
                payment["unassigned_route_outflow"] = _units(str(direct), quote_dp) if direct else "0"
                if _dflow_fee(router, inner, by_call, owner, vault_deltas, direct, quote, wallet):
                    payment["dflow_fee_amount"] = payment["unassigned_route_outflow"]
        result["route_payment"] = payment
        return result

    result.update(paid=paid, currency=currency, swap_amounts={**payment, "dex_amount": paid})
    return result

def route_buy(tx, event):
    try:
        return _extract(tx, event)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, StopIteration, OverflowError):
        return None
