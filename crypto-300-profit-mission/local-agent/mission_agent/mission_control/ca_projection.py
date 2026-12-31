"""Compile small display fields before a CA report is hashed and committed."""
from collections import OrderedDict
from copy import deepcopy
import re
from threading import Lock

from ..meme.holder_ranks import PROGRAMS, TOKEN_2022_PROGRAM, holder_percent
from ..meme.pool_holder_roles import _hash as valid_digest
from ..meme.pool_programs import LAYOUTS, PUMP, RAYDIUM_VAULT_SEEDS
from ..meme.pool_vaults import (
    LOCK_SCOPE, LP_SUPPLY_SCOPE, METEORA_DAMM_V2, METEORA_DAMM_V2_AUTHORITY, RESERVE_SCOPE,
)
from ..meme.pump_mayhem import MAYHEM_SOL_VAULT, MAYHEM_VAULT_ROLE
from ..meme.special_roles import LP_ROLES, sufficient_top10_exclusions
from ..meme.vault_authorities import STATIC_VAULT_ROLES
from .ca_saved import DISPLAY_VERSION, SavedReport

_PROTOCOLS = {program: layout["name"] for program, layout in LAYOUTS.items()}
_PROTOCOLS.update({PUMP: "PUMPSWAP", METEORA_DAMM_V2: "METEORA_DAMM_V2"})


def _dict(value):
    return value if isinstance(value, dict) else {}


def _key(value):
    # A display address (including legacy report identifiers), not RPC input.
    return isinstance(value, str) and re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", value)


def _uint(raw, bits=64):
    return (isinstance(raw, str) and len(raw) <= 39 and re.fullmatch(r"0|[1-9][0-9]*", raw)
            and int(raw) < 1 << bits)


def _selected_pair(report, pool):
    market = _dict(report.get("market"))
    pair = _dict(market.get("main_pair"))
    address, mint, quote = pool.get("pool_address"), report.get("mint"), pair.get("quote_address")
    vaults = pool.get("status") == "VAULT_BALANCE_SNAPSHOT"
    slot = pool.get("snapshot_slot" if vaults else "discovery_slot")
    if (not all(map(_key, (address, mint, quote))) or len({address, mint, quote}) != 3
            or type(slot) is not int or slot <= 0 or market.get("status") != "OK"
            or market.get("chain") not in (None, "solana")
            or market.get("source") != "DEXSCREENER_API" or pair.get("pair_address") != address
            or not mint == pool.get("mint") == market.get("mint") == pair.get("base_address")):
        return None
    return pair


def _vault_snapshot(pool):
    program = pool.get("pool_program")
    slot = pool.get("snapshot_slot")
    return (pool.get("status") == "VAULT_BALANCE_SNAPSHOT" and isinstance(program, str)
            and pool.get("source") == "SOLANA_FINALIZED_RAW_ACCOUNTS" and pool.get("commitment") == "finalized"
            and program in _PROTOCOLS and _PROTOCOLS[program] == pool.get("protocol")
            and type(slot) is int and 0 < slot < 2**53 and valid_digest(pool.get("response_sha256")))


def _sample_vault(report, pool):
    """Only the exact token account can be excluded from a legacy holder sample."""
    proof = _dict(report.get("pool_holder_roles"))
    target = _dict(pool.get("target"))
    mint, owner, vault = report.get("mint"), target.get("authority"), target.get("vault")
    if (not all(map(_key, (mint, owner, vault, pool.get("pool_address"))))
            or not mint == pool.get("mint") == proof.get("mint") == target.get("mint")
            or not owner == pool.get("vault_authority") == proof.get("authority")
            or vault != proof.get("vault_address") or proof.get("status") == "SAME_SLOT_CONTRADICTION"
            or proof.get("role") != "SELECTED_POOL_TARGET_TOKEN_VAULT"
            or proof.get("role_basis") != "PROGRAM_DISCRIMINATOR_STORED_VAULT_AND_TOKEN_AUTHORITY"
            or proof.get("pool_program") != pool.get("pool_program") or proof.get("pool_address") != pool.get("pool_address")
            or proof.get("pool_slot") != pool["snapshot_slot"] or proof.get("pool_response_sha256") != pool["response_sha256"]):
        return None
    return {"owner": owner, "token_account": vault}


def _reserves(report, pool, pair):
    a, b = _dict(pool.get("target")), _dict(pool.get("quote"))
    program, authority = pool["pool_program"], pool.get("vault_authority")
    addresses = [pool["pool_address"], a.get("mint"), b.get("mint"), a.get("vault"), b.get("vault")]
    discovery = pool.get("discovery_slot")
    expected = _dict(report.get("token_profile")).get("program_id")
    if (type(pool.get("version")) is not int or pool["version"] != 1 or pool.get("scope") != RESERVE_SCOPE
            or type(discovery) is not int or not 0 < discovery <= pool["snapshot_slot"]
            or not _key(authority) or not all(map(_key, addresses)) or len(set(addresses)) != len(addresses)
            or a.get("mint") != report["mint"] or b.get("mint") != pair["quote_address"]
            or a.get("decimals") != report.get("decimals") or (expected and a.get("token_program") != expected)):
        return None
    if program == METEORA_DAMM_V2:
        if authority != METEORA_DAMM_V2_AUTHORITY or pool.get("shared_vault_authority") is not True:
            return None
    elif (authority in addresses if program in RAYDIUM_VAULT_SEEDS else authority != pool["pool_address"]):
        return None
    sides = []
    for side in (a, b):
        token, decimals = side.get("token_program"), side.get("decimals")
        if (side.get("authority") != authority or not isinstance(token, str) or token not in PROGRAMS
                or not _uint(side.get("raw")) or type(decimals) is not int or not 0 <= decimals <= 255):
            return None
        sides.append({key: side[key] for key in ("mint", "raw", "decimals")})
    return {"slot": pool["snapshot_slot"], "sides": sides}


def _pool_fact(pool, pair):
    address, mint, quote = pool["pool_address"], pool["mint"], pair["quote_address"]
    vaults = pool.get("status") == "VAULT_BALANCE_SNAPSHOT"
    slot = pool["snapshot_slot" if vaults else "discovery_slot"]
    program = pool.get("pool_program")
    e = _dict(pool.get("lp_supply_evidence" if program == PUMP else "pool_lock_evidence"))
    if (type(e.get("version")) is not int or e["version"] != 1 or e.get("pool_address") != address
            or type(e.get("snapshot_slot")) is not int or e["snapshot_slot"] != slot
            or not re.fullmatch("[a-f0-9]{40}", str(e.get("layout_reference_blob")))
            or not valid_digest(e.get("response_sha256"))
            or (vaults and e["response_sha256"] != pool.get("response_sha256"))):
        return None
    if program == PUMP and pool.get("protocol") == "PUMPSWAP" and vaults:
        a, b = _dict(pool.get("target")), _dict(pool.get("quote"))
        supply, counter = e.get("mint_supply_raw"), e.get("pool_counter_raw")
        if (e.get("status") != "SUPPLY_OBSERVED" or e.get("token_program") != TOKEN_2022_PROGRAM
                or e.get("scope") != LP_SUPPLY_SCOPE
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
                and e.get("scope") == LOCK_SCOPE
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
            or not valid_digest(ranks.get("response_sha256"))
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


def _legacy_vault_top(report, ranks):
    """Older LP labels may cover just one of a wallet's token accounts."""
    owners = ranks.get("owners")
    check = _dict(ranks.get("raw_balance_check"))
    audit = _dict(_dict(report.get("special_address_roles")).get("rankings"))
    coverage = _dict(audit.get("role_coverage"))
    net = _dict(_dict(audit.get("metrics")).get("known_ex_lp"))
    mint, supply = report.get("mint"), ranks.get("supply_raw")
    slot, receipt = check.get("snapshot_slot"), check.get("response_sha256")
    groups = coverage.get("owners")
    enumeration = ranks.get("snapshot_slot")
    if (ranks.get("normalization_complete") is not False or ranks.get("verified_pool_authorities")
            or ranks.get("status") != "COMPLETE_SNAPSHOT" or ranks.get("role_sufficient_top10")
            or _dict(ranks.get("metrics")).get("GLOBAL_EX_LP_OWNER_TOP10_PCT") != "UNRESOLVED"
            or not _key(mint) or not mint == check.get("mint") == ranks.get("mint") == audit.get("mint")
            or not _uint(supply) or supply == "0" or not supply == check.get("mint_supply_raw") == coverage.get("observed_raw")
            or not isinstance(owners, list) or not owners or not isinstance(groups, list) or len(groups) != len(owners)
            or check.get("status") != "RECONCILED_NONZERO_BALANCE_MASS" or check.get("full_positive_mass_reconciled") is not True
            or not valid_digest(receipt) or not valid_digest(ranks.get("response_sha256"))
            or check.get("enumeration_response_sha256") != ranks["response_sha256"]
            or type(enumeration) is not int or enumeration <= 0 or check.get("enumeration_slot") != enumeration
            or type(slot) is not int or slot <= 0
            or audit.get("holder_mass_verified") is not True or audit.get("conflicts") != []
            or coverage.get("status") != "EXACT_OBSERVED_ROLE_PARTITION" or coverage.get("attribution_claim_raw") != "0"
            or any(rec.get("holder_snapshot_slot") != slot or rec.get("holder_response_sha256") != receipt
                   for rec in (audit, coverage)) or net.get("status") != "EXACT_KNOWN_EXCLUSION_ARITHMETIC"):
        return None
    by_owner = {g["owner"]: g for g in groups if _key(_dict(g).get("owner"))}
    sample = report.get("holders")
    mayhem = {r["owner"] for r in (sample if isinstance(sample, list) else [])
              if _dict(r).get("role") == MAYHEM_VAULT_ROLE and _key(r.get("owner"))}
    rows, deducted, mixed = [], 0, False
    previous = int(supply)
    for row in owners:
        owner, amount = _dict(row).get("owner"), _dict(row).get("raw")
        group = by_owner.pop(owner, {}) if _key(owner) else {}
        vault, raw = group.get("chain_role_raw"), group.get("unknown_role_raw")
        if (not _uint(amount) or not 0 < int(amount) <= previous or group.get("raw") != amount
                or not _uint(vault) or not _uint(raw) or int(vault) + int(raw) != int(amount)
                or owner == MAYHEM_SOL_VAULT or owner in mayhem or row.get("role") == MAYHEM_VAULT_ROLE
                or (vault != "0" and group.get("chain_roles") != ["PROTOCOL_VAULT"])):
            return None
        previous = int(amount)
        deducted += int(vault)
        if raw == "0":
            continue
        role = row.get("role")
        if not isinstance(role, str) or owner in STATIC_VAULT_ROLES:
            return None
        if role == "LP" and group.get("mixed_evidence") is True and vault != "0":
            mixed = True
        elif role in LP_ROLES:
            return None
        rows.append({"owner": owner, "raw": raw, "role": "UNKNOWN" if vault != "0" else role})
    rows.sort(key=lambda r: (-int(r["raw"]), r["owner"]))
    remaining = sum(int(r["raw"]) for r in rows)
    top = sum(int(r["raw"]) for r in rows[:10])
    recorded = net.get("owners")
    if (not mixed or remaining + deducted != int(supply) or not isinstance(recorded, list) or len(recorded) != len(rows)
            or not str(deducted) == coverage.get("chain_role_raw") == net.get("deducted_raw")
            or str(remaining) != net.get("remaining_raw") or str(top) != net.get("top10_raw")
            or any(any(_dict(saved).get(k) != row[k] for k in ("owner", "raw")) for saved, row in zip(recorded, rows))):
        return None
    return {"slot": enumeration, "audit_slot": slot, "share": holder_percent(top, int(supply)),
            "rows": [dict(r, supply_pct=holder_percent(int(r["raw"]), int(supply))) for r in rows[:10]]}


def _compile(report):
    pool, ranks = _dict(report.get("pool_vaults")), _dict(report.get("holder_rankings"))
    pair = _selected_pair(report, pool)
    vaults = _vault_snapshot(pool)
    return {"version": DISPLAY_VERSION, "pool": _pool_fact(pool, pair) if pair else None,
            "reserves": _reserves(report, pool, pair) if pair and vaults else None,
            "sample_vault": _sample_vault(report, pool) if vaults else None,
            "ordinary": _ordinary(report, ranks), "legacy_vault": _legacy_vault_top(report, ranks)}


def _relevant(report):
    pool, ranks = _dict(report.get("pool_vaults")), _dict(report.get("holder_rankings"))
    return (pool.get("status") == "VAULT_BALANCE_SNAPSHOT" or "pool_lock_evidence" in pool
            or "lp_supply_evidence" in pool or "role_sufficient_top10" in ranks or "raw_balance_check" in ranks)


def prepare(report):
    """Replace any inherited display data before publishing a new child report."""
    report.pop("ca_display", None)
    if _relevant(report):
        report["ca_display"] = _compile(report)


# A small read-only migration cache. Store only display rows, never the full
# owner enumeration. New reports use the committed display fields directly.
_legacy = OrderedDict()
_lock = Lock()


def project(report):
    # Require both the writer marker and the version inside the hashed body.
    version = _dict(report.get("ca_display")).get("version")
    if (isinstance(report, SavedReport) and type(report.display_version) is int
            and type(version) is int and version == report.display_version == DISPLAY_VERSION):
        return report
    if "ca_display" not in report and not _relevant(report):
        return report
    if not isinstance(report, SavedReport):
        # Uncommitted objects have no verified identity and cannot share cache entries.
        return {**report, "ca_display": _compile(report)}
    with _lock:
        digest = report.digest
        if digest not in _legacy:
            _legacy[digest] = _compile(report)
            if len(_legacy) > 64:
                _legacy.popitem(last=False)
        _legacy.move_to_end(digest)
        return {**report, "ca_display": deepcopy(_legacy[digest])}
