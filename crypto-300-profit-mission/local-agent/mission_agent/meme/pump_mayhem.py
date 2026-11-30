"""Identities derived from the Pump Mayhem program's published account seeds."""

from .holder_ranks import find_program_address

MAYHEM_PROGRAM = "MAyhSmzXzV1pTf7LsNkrNwkWKTo4ougAJ1PPg47MD4e"
MAYHEM_SOL_VAULT = find_program_address([b"sol-vault"], MAYHEM_PROGRAM)[0]
MAYHEM_VAULT_ROLE = "PUMP_MAYHEM_VAULT"
MAYHEM_VAULT_ROLE_SOURCE = "PUMP_MAYHEM_SOL_VAULT_PDA"
MAYHEM_BUY = "PUMP_MAYHEM_BOUND_NATIVE_BUY"
MAYHEM_SELL = "PUMP_MAYHEM_BOUND_NATIVE_SELL"
