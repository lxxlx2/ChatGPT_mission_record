"""Find launch accounts without requiring a scan of every pool in a program.

A market pair is only an address hint. A migrated or unrelated trading pair
cannot establish the launch. Validate the account owner, mint, PDAs, vaults
and eventually the on-chain initialization before reporting an opening.
"""
from ..market.sol_usd import USDC, WSOL
from . import dbc_hook_opening as hook, dbc_opening as dbc, launchlab_opening as lab
from .holder_ranks import valid_pubkey


def candidate_addresses(mint, market):
    pairs = [market.get("main_pair"), *(market.get("pool_candidates") or [])]
    quotes = dict.fromkeys((WSOL, USDC))
    addresses = {}
    for item in pairs:
        if not isinstance(item, dict) or item.get("base_address") != mint:
            continue
        quote, pair = item.get("quote_address"), item.get("pair_address")
        if not valid_pubkey(quote) or quote == mint:
            continue
        quotes[quote] = None
        if valid_pubkey(pair):
            addresses.setdefault(pair, set()).add(quote)
    for quote in quotes:
        if quote != mint:
            addresses.setdefault(lab._pda(b"pool", mint, quote), set()).add(quote)
    return addresses


def _direct(mint, slot, rpc, market):
    hints = candidate_addresses(mint, market)
    keys = sorted(hints)
    pools = []
    for offset in range(0, len(keys), 100):
        batch = keys[offset:offset + 100]
        params = [batch, {"commitment": "finalized", "encoding": "base64", "minContextSlot": slot}]
        can_read = getattr(rpc, "can_read_optional", None)
        if can_read and not can_read("getMultipleAccounts", params, ttl=60):
            return None
        result = rpc.call("getMultipleAccounts", params, ttl=60)
        accounts, observed = result["value"], result["context"]["slot"]
        if (type(observed) is not int or observed < slot or result.get("pageKey")
                or not isinstance(accounts, list) or len(accounts) != len(batch)):
            raise ValueError
        for address, account in zip(batch, accounts):
            if not account:
                continue
            if account["owner"] == dbc.PROGRAM:
                try:
                    pool = dbc.decode_account(mint, observed, address, account)
                except ValueError:
                    pool = hook.decode_account(mint, observed, address, account)
                if any(dbc._pool_and_vault(mint, q, pool["config"]) ==
                       (address, pool["quote_vault"]) for q in hints[address]):
                    pools.append(pool)
            elif account["owner"] == lab.PROGRAM:
                pool = lab.decode_account(mint, slot, address, {"context": result["context"], "value": account})
                if pool["quote"] in hints[address]:
                    pools.append(pool)
    if len(pools) > 1:
        return None, "AMBIGUOUS_LAUNCH_POOL"
    return (pools[0], None) if pools else None


def discover(mint, slot, rpc, market):
    from .cluster import RPCJobBudgetExceeded
    if isinstance(market, dict) and market:
        try:
            result = _direct(mint, slot, rpc, market)
            if result:
                return result
        except RPCJobBudgetExceeded:
            raise
        except (ValueError, KeyError, TypeError, IndexError, RuntimeError, OSError):
            pass
    pool, reason = dbc.discover(mint, slot, rpc)
    if pool is not None or reason != "MARKET_LAUNCH_ADDRESS_NOT_VERIFIED":
        return pool, reason
    pool, reason = lab.discover(mint, slot, rpc)
    if pool is not None or reason != hook.ABSENT:
        return pool, reason
    return hook.discover(mint, slot, rpc)


def valid_query(params):
    return dbc.valid_query(params) or lab.valid_query(params) or hook.valid_query(params)
