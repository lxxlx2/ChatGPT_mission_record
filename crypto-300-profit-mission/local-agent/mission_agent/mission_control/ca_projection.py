"""Read-only display fields. Never write them back into a saved CA report."""
import re

from ..meme.holder_ranks import TOKEN_2022_PROGRAM, holder_percent
from ..meme.pool_programs import PUMP
from ..meme.pool_vaults import METEORA_DAMM_V2
from ..meme.special_roles import sufficient_top10_exclusions
from ..meme.vault_authorities import STATIC_VAULT_ROLES


def _dict(value):
    return value if isinstance(value, dict) else {}


def _key(value):
    # A display address (including legacy report identifiers), not RPC input.
    return isinstance(value, str) and re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", value)


def _uint(raw, bits=64):
    return (isinstance(raw, str) and len(raw) <= 39 and re.fullmatch(r"0|[1-9][0-9]*", raw)
            and int(raw) < 1 << bits)


def _pool_fact(report, pool):
    market = _dict(report.get("market"))
    pair = _dict(market.get("main_pair"))
    address, mint, quote = pool.get("pool_address"), report.get("mint"), pair.get("quote_address")
    vaults = pool.get("status") == "VAULT_BALANCE_SNAPSHOT"
    slot = pool.get("snapshot_slot" if vaults else "discovery_slot")
    if (not all(map(_key, (address, mint, quote))) or len({address, mint, quote}) != 3
            or type(slot) is not int or slot <= 0 or market.get("status") != "OK"
            or market.get("source") != "DEXSCREENER_API" or pair.get("pair_address") != address
            or not mint == pool.get("mint") == market.get("mint") == pair.get("base_address")):
        return None
    program = pool.get("pool_program")
    e = _dict(pool.get("lp_supply_evidence" if program == PUMP else "pool_lock_evidence"))
    if (type(e.get("version")) is not int or e["version"] != 1 or e.get("pool_address") != address
            or type(e.get("snapshot_slot")) is not int or e["snapshot_slot"] != slot
            or not re.fullmatch("[a-f0-9]{40}", str(e.get("layout_reference_blob")))
            or not re.fullmatch("[a-f0-9]{64}", str(e.get("response_sha256")))
            or (vaults and e["response_sha256"] != pool.get("response_sha256"))):
        return None
    if program == PUMP and pool.get("protocol") == "PUMPSWAP" and vaults:
        a, b = _dict(pool.get("target")), _dict(pool.get("quote"))
        supply, counter = e.get("mint_supply_raw"), e.get("pool_counter_raw")
        if (e.get("status") != "SUPPLY_OBSERVED" or e.get("token_program") != TOKEN_2022_PROGRAM
                or e.get("scope") != "SAME_FINALIZED_SLOT_SUPPLY_OBSERVATION_NOT_BURN_OR_LOCK"
                or e.get("lock_status") != "UNVERIFIED" or e.get("burn_attribution") != "UNVERIFIED"
                or a.get("mint") != mint or b.get("mint") != quote or a.get("vault") == b.get("vault")
                or not a.get("authority") == b.get("authority") == (pool.get("vault_authority") or address)
                or not _key(e.get("lp_mint")) or e["lp_mint"] in (mint, quote, address, a.get("vault"), b.get("vault"))
                or not _uint(counter) or not _uint(supply)
                or str(int(counter) - int(supply)) != e.get("counter_minus_mint_supply_raw")):
            return None
        decimals = e.get("decimals")
        return {"kind": "LP_SUPPLY", "raw": supply,
                "decimals": decimals if type(decimals) is int and 0 <= decimals <= 255 else None}
    if program == METEORA_DAMM_V2 and pool.get("protocol") == "METEORA_DAMM_V2":
        native = pool.get("status") == "INCOMPLETE_EVIDENCE" and pool.get("reason") == "VAULTS_NOT_VERIFIED_FOR_METEORA_DAMM_V2"
        locked, total = e.get("permanent_lock_liquidity_raw"), e.get("liquidity_raw")
        if ((native or (vaults and pool.get("shared_vault_authority") is True))
                and e.get("scope") == "NATIVE_POOL_LIQUIDITY_UNITS_NOT_VAULT_BALANCES_OR_POSITION_RIGHTS"
                and e.get("status") == "PERMANENT_LOCK_AGGREGATE_OBSERVED" and e.get("pool_program") == program
                and e.get("commitment") == "finalized" and e.get("target_mint") == mint and e.get("quote_mint") == quote
                and type(e.get("layout_version")) is int and e["layout_version"] in (0, 1)
                and _uint(total, 128) and _uint(locked, 128) and int(locked) <= int(total)):
            return {"kind": "LOCKED_LIQUIDITY", "raw": locked}
    return None


def _ordinary(report, ranks):
    """Audit serialized ranks once, including old rounded receipts. Keep gaps local."""
    owners = ranks.get("owners")
    proof = _dict(ranks.get("role_sufficient_top10"))
    slot, supply = ranks.get("snapshot_slot"), ranks.get("supply_raw")
    if (not proof or ranks.get("status") != "COMPLETE_SNAPSHOT" or not isinstance(owners, list)
            or not owners or len(owners) != ranks.get("nonzero_owner_count")
            or ranks.get("source") not in ("SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS", "ALCHEMY_FINALIZED_GET_TOKEN_HOLDERS_AT_SLOT")
            or ranks.get("mint") != report.get("mint") or ranks.get("top20_reconciled") is False
            or type(slot) is not int or slot <= 0 or type(ranks.get("decimals")) is not int
            or not 0 <= ranks["decimals"] <= 255 or report.get("decimals") != ranks["decimals"]
            or not re.fullmatch("[a-f0-9]{64}", str(ranks.get("response_sha256")))
            or not _uint(supply) or supply == "0" or ranks.get("total_raw") != supply):
        return None
    total, previous, seen = 0, None, set()
    pools = ranks.get("verified_pool_authorities") or []
    if not isinstance(pools, list) or not all(map(_key, pools)):
        return None
    for row in owners:
        owner, raw = _dict(row).get("owner"), _dict(row).get("raw")
        if not _key(owner) or owner in seen or not _uint(raw) or not int(raw) or not isinstance(row.get("role"), str):
            return None
        order = (-int(raw), owner)
        if previous and order <= previous:
            return None
        previous = order
        total += int(raw)
        seen.add(owner)
    if total != int(supply):
        return None
    # Include global program authorities absent from old serialized owner labels.
    recomputed = sufficient_top10_exclusions({
        **ranks, "verified_pool_authorities": [*pools, *STATIC_VAULT_ROLES]})
    key = "GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"
    expected = recomputed["prefix"][key]
    recorded = _dict(proof.get("prefix")).get(key)
    pct = _dict(proof.get("metrics")).get(key)
    if (expected["blocker"] is not None or proof.get("method") != recomputed["method"]
            or recorded != expected or type(recorded["owners_scanned"]) is not int
            or not isinstance(pct, str) or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{4,48}", pct)):
        return None
    exclude = set(expected["excluded_owners"])
    rows = [dict(r, supply_pct=holder_percent(int(r["raw"]), total))
            for r in owners[:expected["owners_scanned"]] if r["owner"] not in exclude]
    amount = sum(int(r["raw"]) for r in rows)
    if len(pct.split(".")[1]) == 4:
        if 2 * abs(int(pct.replace(".", "")) * total - amount * 1000000) > total:
            return None
    elif pct != recomputed["metrics"][key]:
        return None
    return {"slot": slot, "rows": rows, "share": recomputed["metrics"][key]}


def project(report):
    """Server-owned fields are always regenerated, even for historical reports."""
    pool, ranks = _dict(report.get("pool_vaults")), _dict(report.get("holder_rankings"))
    if not ("lp_supply_evidence" in pool or "pool_lock_evidence" in pool or
            "role_sufficient_top10" in ranks or "ca_display" in report):
        return report
    return {**report, "ca_display": {"pool": _pool_fact(report, pool), "ordinary": _ordinary(report, ranks)}}


def display_report(report):
    from ..meme.cluster import saved_report_permissions
    return project(saved_report_permissions(report))
