"""Shared Solana vault authorities, independent of a pool's token accounts."""
from .dbc_history_payment import _pda as dbc_pda
from .holder_ranks import (JUPITER_LIQUIDITY_AUTHORITY, PROGRAMS, b58decode32,
                           find_program_address, on_ed25519_curve)
from .kamino_markets import LENDING_MARKETS
from .pool_programs import AMM_V4, CPMM, DLMM, PUMP, WHIRLPOOL, RAYDIUM_VAULT_SEEDS, decode_pool
from .pool_vaults import METEORA_DAMM_V2_AUTHORITY, _data
from .pump_mayhem import MAYHEM_SOL_VAULT, MAYHEM_VAULT_ROLE, MAYHEM_VAULT_ROLE_SOURCE

# A program's canonical shared authority cannot be a wallet signer even when
# funded with SOL, missing from getMultipleAccounts, or owning several vaults.
DBC_POOL_AUTHORITY = dbc_pda(b"pool_authority")
LAUNCHLAB_AUTHORITY = find_program_address(
    [b"vault_auth_seed"], "LanMV9sAd7wArD4vJFi2qDdfnVhFxYSUg6eADduJ3uj")[0]
# MeteoraAg/dlmm-pro-sdk src/constants.ts and src/idl/dlmm-pro/dlmm_pro.ts.
# Kamino-Finance/klend programs/klend/src/utils/seeds.rs (lending_market_auth).
DLMM_PRO = "dPro1D5wiqnGMH8vMDG23jh35btTHoWdyqXjqkqxe8n"
KAMINO_LEND = "KLend2g3cP87fffoy8q1mQqGKjrxjC8boSyAYavgmjD"
ASSOCIATED_TOKEN_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
STATIC_VAULT_ROLES = {
    find_program_address([b"pool_auth"], DLMM_PRO)[0]: ("PROTOCOL_VAULT", "METEORA_DLMM_PRO_POOL_AUTHORITY_PDA"),
    **{find_program_address([b"lma", b58decode32(market)], KAMINO_LEND)[0]:
       ("PROTOCOL_VAULT", "KAMINO_LEND_MARKET_AUTHORITY_PDA") for market in LENDING_MARKETS},
    LAUNCHLAB_AUTHORITY: ("PROTOCOL_VAULT", "RAYDIUM_LAUNCHLAB_VAULT_PDA"),
    METEORA_DAMM_V2_AUTHORITY: ("PROTOCOL_VAULT", "METEORA_DAMM_V2_POOL_AUTHORITY_PDA"),
    DBC_POOL_AUTHORITY: ("PROTOCOL_VAULT", "METEORA_DBC_POOL_AUTHORITY_PDA"),
    MAYHEM_SOL_VAULT: (MAYHEM_VAULT_ROLE, MAYHEM_VAULT_ROLE_SOURCE),
    JUPITER_LIQUIDITY_AUTHORITY: ("PROTOCOL_VAULT", "JUPITER_LEND_LIQUIDITY_PDA"),
    find_program_address([RAYDIUM_VAULT_SEEDS[CPMM]], CPMM)[0]: ("PROTOCOL_VAULT", "RAYDIUM_CPMM_VAULT_PDA"),
    find_program_address([RAYDIUM_VAULT_SEEDS[AMM_V4]], AMM_V4)[0]: ("PROTOCOL_VAULT", "RAYDIUM_AMM_V4_VAULT_PDA"),
}


def system_owner_role(address):
    # No curve point means this address cannot sign on its own. It does not
    # identify the program that controls it or establish any specific role.
    on_curve = on_ed25519_curve(address)
    if on_curve is True:
        return "ORDINARY", "RPC_SYSTEM_OWNED"
    if on_curve is False:
        return "UNRESOLVED", "RPC_SYSTEM_OWNED_OFF_CURVE"
    return "UNRESOLVED", "ACCOUNT_INFO_UNAVAILABLE"


def saved_owner_role(owner, role, source, vaults):
    if owner in vaults:
        return vaults[owner]
    if (role, source) == ("ORDINARY", "RPC_SYSTEM_OWNED"):
        return system_owner_role(owner)
    return role, source


def _associated_address(authority, token_program, mint):
    seeds = [b58decode32(key) for key in (authority, token_program, mint)]
    return find_program_address(seeds, ASSOCIATED_TOKEN_PROGRAM)[0]


def pool_related_authority(mint, token_program, pool, account, hint, account_owners):
    """Bind a non-reserve SPL authority using only this enumeration and pool metadata.

    Neither a DEX program owner nor a deposit into an unrelated pool proves
    that the pool trades this mint. Keep these out of verified_pool_authorities.
    Only the canonical PDA's signing role is fixed, not its beneficiary.
    """
    program = account.get("owner") if isinstance(account, dict) else None
    if (program not in (DLMM, WHIRLPOOL, PUMP) or not isinstance(account_owners, dict)
            or not isinstance(token_program, str) or token_program not in PROGRAMS):
        return None
    try:
        d = decode_pool(account, pool)
        raw = _data(account, program)
        if (d["authority"] != pool or on_ed25519_curve(pool) is not False
                or account.get("space", len(raw)) != len(raw)):
            return None
        if program == PUMP:
            # pump-public-docs/idl/pump_amm.json: create_pool and
            # coin_creator_vault_authority. Creator fees use the quote mint.
            if (not isinstance(hint, dict) or hint.get("authority") != pool
                    or hint.get("target_vault") != d["quote_vault"]
                    or account_owners.get(d["quote_vault"]) != pool
                    or d["quote_mint"] != mint or len(raw) < 243 or not any(raw[211:243])):
                return None
            seeds = [b"pool", raw[9:11], raw[11:43], raw[43:75], raw[75:107]]
            if (find_program_address(seeds, program) != (pool, raw[8])
                    or _associated_address(pool, token_program, mint) != d["quote_vault"]):
                return None
            authority = find_program_address([b"creator_vault", raw[211:243]], program)[0]
            role = ("PROTOCOL_VAULT", "PUMPSWAP_CREATOR_FEE_AUTHORITY_PDA")
        else:
            if mint in (d["base_mint"], d["quote_mint"]):
                return None
            if program == DLMM:
                # MeteoraAg/dlmm-sdk deriveReserve(lbPair, token).
                for side in ("base", "quote"):
                    seeds = [b58decode32(pool), b58decode32(d[side + "_mint"])]
                    if find_program_address(seeds, program)[0] != d[side + "_vault"]:
                        return None
            else:
                # orca-so/whirlpools Whirlpool.seeds uses fee_tier_index_seed,
                # which can differ from tick_spacing on adaptive fee pools.
                seeds = [b"whirlpool", raw[8:40], raw[101:133], raw[181:213], raw[43:45]]
                if find_program_address(seeds, program) != (pool, raw[40]):
                    return None
            authority = pool
            role = ("PUBLIC_INFRA", d["protocol"] + "_OTHER_PAIR_AUTHORITY")
        ata = _associated_address(authority, token_program, mint)
        if account_owners.get(ata) == authority:
            return authority, role, ata
    except (ValueError, TypeError, KeyError, OverflowError):
        return None
    return None
