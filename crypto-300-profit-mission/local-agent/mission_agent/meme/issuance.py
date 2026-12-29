"""Require the launch invocation itself to initialize and issue the base mint.

The pair index is a discovery hint. No comparison of indexed dates, TVL,
account age or even two finalized pool-initialization slots establishes issuance.
"""
import re

from . import dbc_hook_opening as hook, dbc_opening as dbc, launchlab_opening as lab
from .historical_accounts import canonical_token_account
from .holder_ranks import LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM, find_program_address, valid_pubkey
from .launch_identity import PUMP_PROGRAM, pump_bonding_curve_address

BASIS = {"PUMP_BONDING_CURVE": "PUMP_MINT_AND_CURVE_CREATE",
         "METEORA_DBC_VIRTUAL_POOL": "METEORA_DBC_POOL_INITIALIZE",
         "RAYDIUM_LAUNCHLAB_POOL": "RAYDIUM_LAUNCHLAB_POOL_INITIALIZE"}


def _issuer(ix, mint, address, pool, token):
    from .launch_flow import PUMP_ACTIONS, _instruction_data
    op = (_instruction_data(ix.get("data")) or b"")[:8]
    a = ix.get("accounts") or []
    program = ix.get("programId")
    if pool is None:
        if program != PUMP_PROGRAM or PUMP_ACTIONS.get(op) != "CREATE":
            return None
        auth = find_program_address([b"mint-authority"], PUMP_PROGRAM)[0]
        vault = canonical_token_account(address, mint, token)
        if a[:4] == [mint, auth, address, vault] and pump_bonding_curve_address(mint)[0] == address:
            return auth, vault
    elif pool["pool"] == address and pool["mint"] == mint:
        if (program == lab.PROGRAM == pool.get("program") and op in lab.CREATE and
                a[4:9] == [lab.AUTHORITY, address, mint, pool["quote"], pool["base_vault"]]):
            return lab.AUTHORITY, pool["base_vault"]
        if (not pool.get("program") and program == dbc.PROGRAM and
                op in ({hook.CREATE} if pool.get("hook") else dbc.CREATE) and
                a[1] == dbc._authority() and a[3] == mint and a[5:7] == [address, pool["base_vault"]]):
            return a[1], pool["base_vault"]
    return None


def _mint_events(tx, mint):
    """Retain each token invocation's direct parent, including nested creates."""
    from .launch_flow import _cpi_stack
    inner = {g["index"]: g["instructions"] for g in tx["meta"]["innerInstructions"]}
    for i, top in enumerate(tx["transaction"]["message"]["instructions"]):
        children = inner.get(i, [])
        _cpi_stack(top, children)
        stack = []
        for ix in [top, *children]:
            del stack[ix.get("stackHeight", 1) - 1:]
            parsed = ix.get("parsed") or {}
            if (isinstance(parsed, dict) and parsed.get("type") in
                    {"initializeMint", "initializeMint2", "mintTo", "mintToChecked"} and
                    parsed["info"].get("mint") == mint):
                yield stack[-1] if stack else None, ix["programId"], parsed
            stack.append(ix)


def _amount(parsed, decimals):
    info = parsed["info"]
    if parsed["type"] == "mintToChecked":
        amount = info["tokenAmount"]
        if type(amount["decimals"]) is not int or amount["decimals"] != decimals:
            return None
        raw = amount["amount"]
    else:
        raw = info["amount"]
    if isinstance(raw, str) and re.fullmatch(r"[1-9][0-9]{0,19}", raw) and int(raw) < 1 << 64:
        return int(raw)
    return None


def _attest(tx, mint, address, pool, create):
    if (tx["meta"]["err"] is not None or tx["slot"] != create["slot"]
            or tx["transaction"]["signatures"][0] != create["signature"]):
        return None, "CREATION_TRANSACTION_MISMATCH"
    events = list(_mint_events(tx, mint))
    if not events or events[0][2]["type"] not in ("initializeMint", "initializeMint2"):
        return None, "MINT_INITIALIZATION_MISSING"
    parent, token, init = events[0]
    if not parent or token not in (LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM):
        return None, "UNBOUND_MINT_INITIALIZATION"
    issuer = _issuer(parent, mint, address, pool, token)
    if not issuer:
        return None, "ISSUER_MISMATCH"
    authority, vault = issuer
    decimals = init["info"]["decimals"]
    if (type(decimals) is not int or not 0 <= decimals <= 255 or
            init["info"]["mintAuthority"] != authority or not valid_pubkey(vault)):
        return None, "INVALID_MINT_CONFIG"
    # A launch may distribute across multiple accounts. Only transfers from
    # the same creation invocation can establish its initial issuance.
    total = deposited = 0
    for source, program, issued in events[1:]:
        if issued["type"] not in ("mintTo", "mintToChecked"):
            return None, "CONFLICTING_MINT_INITIALIZATION"
        info = issued["info"]
        if (source is not parent or program != token or info["mintAuthority"] != authority
                or not valid_pubkey(info.get("account"))):
            return None, "UNBOUND_MINT_TO"
        amount = _amount(issued, decimals)
        if amount is None or total + amount >= 1 << 64:
            return None, "INVALID_MINT_AMOUNT"
        total += amount
        if info["account"] == vault:
            deposited += amount
    if not deposited:
        return None, "INITIAL_VAULT_CREDIT_MISSING"
    return dict(mint=mint, address=address, token_program=token, decimals=decimals,
                vault=vault, initial_raw=str(total), vault_raw=str(deposited),
                signature=create["signature"], slot=create["slot"]), None


def attest(tx, mint, address, pool, create):
    """Return proof or a diagnostic, independently of the buy/sell window."""
    from .launch_flow import OpeningEvidenceError
    try:
        return _attest(tx, mint, address, pool, create)
    except OpeningEvidenceError:
        return None, "INVALID_ISSUANCE_STACK"
    except (KeyError, IndexError, TypeError, AttributeError):
        return None, "MALFORMED_ISSUANCE_INSTRUCTION"
    except ValueError:
        return None, "INVALID_ISSUANCE_ACCOUNT"


def confirmed_origin(flow, mint, profile):
    """Cross-check the issuance against this snapshot before naming it the origin."""
    if not isinstance(flow, dict) or flow.get("opening_scope") == "POOL":
        return None
    kind, create = flow.get("address_kind"), flow.get("create")
    if kind not in BASIS or not isinstance(create, dict) or create.get("basis") != BASIS[kind]:
        return None
    proof = create.get("issuance")
    if (not isinstance(proof, dict) or create.get("create_instruction_observed") is not True
            or not isinstance(profile, dict) or profile.get("mint_close_authority_excluded") is not True
            or proof.get("token_program") not in (LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM)
            or proof["token_program"] != profile.get("program_id")
            or type(proof.get("decimals")) is not int or proof["decimals"] != profile.get("decimals")
            or proof.get("mint") != mint or not valid_pubkey(mint)
            or not valid_pubkey(proof.get("address")) or proof["address"] != flow.get("address")
            or not valid_pubkey(proof.get("vault")) or not isinstance(proof.get("initial_raw"), str)
            or not re.fullmatch(r"[1-9][0-9]{0,19}", proof["initial_raw"]) or int(proof["initial_raw"]) >= 1 << 64
            or type(proof.get("slot")) is not int or proof["slot"] <= 0 or proof["slot"] != create.get("slot")
            or type(profile.get("slot")) is not int or proof["slot"] > profile["slot"]
            or proof.get("signature") != create.get("signature") or not isinstance(proof.get("signature"), str)
            or not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{64,88}", proof["signature"])):
        return None
    return {**proof, "kind": kind}
