"""Shared Solana vault authorities, independent of a pool's token accounts."""
from .dbc_history_payment import _pda as dbc_pda
from .holder_ranks import JUPITER_LIQUIDITY_AUTHORITY, find_program_address, on_ed25519_curve
from .pool_programs import AMM_V4, CPMM, RAYDIUM_VAULT_SEEDS
from .pool_vaults import METEORA_DAMM_V2_AUTHORITY
from .pump_mayhem import MAYHEM_SOL_VAULT, MAYHEM_VAULT_ROLE, MAYHEM_VAULT_ROLE_SOURCE

# A program's canonical shared authority cannot be a wallet signer even when
# funded with SOL, missing from getMultipleAccounts, or owning several vaults.
DBC_POOL_AUTHORITY = dbc_pda(b"pool_authority")
LAUNCHLAB_AUTHORITY = find_program_address(
    [b"vault_auth_seed"], "LanMV9sAd7wArD4vJFi2qDdfnVhFxYSUg6eADduJ3uj")[0]
STATIC_VAULT_ROLES = {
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
