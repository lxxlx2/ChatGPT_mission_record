"""Opening-market evidence from a chain-verified launch pool."""

from collections import Counter, defaultdict
import hashlib
from itertools import groupby

from ..frank.parser import WSOL
from .cluster import CA_BLOCK_SIGNATURE_OPTIONS, RPCJobBudgetExceeded
from .historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
from .holder_ranks import LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM, holder_percent, on_ed25519_curve, valid_pubkey
from .launch_identity import PUMP_PROGRAM
from .pool_vaults import PROGRAM as PUMP_SWAP_PROGRAM
from .transaction_batch import OPTIONS as TX_OPTIONS

SIGNATURE_PAGE = 1000
MAX_BUYERS = 70
SNIPER_SLOTS = 3
TX_TTL = 3650 * 86400
BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
TOKEN_PROGRAMS = {
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
}
SYSTEM_PROGRAM = "11111111111111111111111111111111"
PUMP_ROUTED_NATIVE = {
    hashlib.sha256(b"global:buy").digest()[:8]: ("BUY", 16, 8),
    hashlib.sha256(b"global:sell").digest()[:8]: ("SELL", 14, 9),
}
PUMP_FEE_SWEEPS = {hashlib.sha256(f"global:{name}".encode()).digest()[:8]
                   for name in ("sweep_creator_fee", "sweep_protocol_fee")}
PUMP_V3_ACTIONS = {"buy_v3": "BUY", "buy_exact_quote_in_v3": "BUY", "sell_v3": "SELL"}
PUMP_V3_TRAILING_BYTES = {"buy_v3": (0, 1), "buy_exact_quote_in_v3": (0, 1)}
JITO_DONT_FRONT_PREFIX = "jitodontfront"
PUMP_ACTIONS = {
    hashlib.sha256(f"global:{name}".encode()).digest()[:8]: action
    for action, names in {
        "CREATE": ("create", "create_v2"),
        "BUY": ("buy", "buy_exact_sol_in", "buy_v2", "buy_exact_quote_in_v2"),
        "SELL": ("sell", "sell_v2"),
        "NON_TRADE": ("migrate_bonding_curve_creator", "distribute_creator_fees_v2"),
    }.items()
    for name in names
}
PUMP_ACTIONS.update({hashlib.sha256(f"global:{name}".encode()).digest()[:8]: name for name in PUMP_V3_ACTIONS})


class OpeningEvidenceError(ValueError):
    """Stable public reason codes for incomplete opening evidence."""


def _signature_page(page, seen, before, previous_slot):
    if not isinstance(page, list) or len(page) > SIGNATURE_PAGE:
        raise OpeningEvidenceError("MALFORMED_SIGNATURE_PAGE")
    page_signatures = set()
    for row in page:
        if not isinstance(row, dict):
            raise OpeningEvidenceError("MALFORMED_SIGNATURE_PAGE")
        signature, slot, error = row.get("signature"), row.get("slot"), row.get("err")
        if (not isinstance(signature, str) or not signature or len(signature) > 128
                or type(slot) is not int or slot < 0 or "err" not in row
                or (error is not None and not isinstance(error, (dict, str)))):
            raise OpeningEvidenceError("MALFORMED_SIGNATURE_PAGE")
        if signature == before:
            raise OpeningEvidenceError("CURSOR_STALLED")
        if signature in seen or signature in page_signatures or (previous_slot is not None and slot > previous_slot):
            raise OpeningEvidenceError("SOURCE_PAGE_CONFLICT")
        previous_slot = slot
        page_signatures.add(signature)
    seen.update(page_signatures)
    return previous_slot


def _instruction_data(value):
    if not isinstance(value, str) or len(value) > 2600:
        return None
    number = 0
    try:
        for char in value:
            number = number * 58 + BASE58.index(char)
    except ValueError:
        return None
    zeros = len(value) - len(value.lstrip("1"))
    return b"\0" * zeros + number.to_bytes((number.bit_length() + 7) // 8, "big")


def _program(instruction, names):
    if isinstance(instruction.get("programId"), str):
        return instruction["programId"]
    index = instruction.get("programIdIndex")
    if type(index) is not int or not 0 <= index < len(names):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    return names[index]


def _action(instruction, names, mint, curve):
    if _program(instruction, names) != PUMP_PROGRAM:
        return None
    accounts = instruction.get("accounts")
    if not isinstance(accounts, list) or any(not isinstance(a, str) for a in accounts):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    if mint not in accounts or curve not in accounts:
        return None
    data = _instruction_data(instruction.get("data"))
    if data is None:
        return "OTHER"
    if data[:8] == PUMP_MULTI_HOP_CURVE_SWAP:
        return "multi_hop_curve_swap"
    if data[:8] in PUMP_FEE_SWEEPS:
        if (len(data) == 8 and len(accounts) == 13 and accounts[2] == mint and accounts[7] == curve
                and valid_pubkey(accounts[3]) and accounts[3] != mint and accounts[4] in TOKEN_PROGRAMS
                and accounts[5:7] == [ASSOCIATED_TOKEN_PROGRAM, SYSTEM_PROGRAM] and accounts[12] == PUMP_PROGRAM):
            return "NON_TRADE"
        return "OTHER"
    return PUMP_ACTIONS.get(data[:8], "OTHER")


def _token_accounts(meta, names, mint):
    owners = {}
    observed = set()
    complete_indexes = True
    for k in ("preTokenBalances", "postTokenBalances"):
        balances = meta.get(k)
        if not isinstance(balances, list):
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        seen = set()
        for row in balances:
            if not isinstance(row, dict):
                raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
            index, owner = row.get("accountIndex"), row.get("owner")
            valid_index = type(index) is int and 0 <= index < len(names)
            if valid_index:
                observed.add(names[index])
            else:
                complete_indexes = False
            if row.get("mint") != mint:
                continue
            if not valid_index or index in seen or not isinstance(owner, str) or not owner:
                raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
            address = names[index]
            if address in owners and owners[address] != owner:
                raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
            seen.add(index)
            owners[address] = owner
    return owners, observed if complete_indexes else None


def _token_batch_members(ix):
    """Preserve the CPI tree. Expand only SPL account effects in execution order."""
    parsed = ix.get("parsed")
    if ix.get("programId") in TOKEN_PROGRAMS and isinstance(parsed, dict) and parsed.get("type") == "batch":
        inner = parsed.get("info", {}).get("instructions")
        if not isinstance(inner, list) or not inner:
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        for member in inner:
            if (not isinstance(member, dict) or not isinstance(member.get("info"), dict)
                    or not isinstance(member.get("type"), str) or member["type"] == "batch"):
                raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
            yield {**ix, "parsed": member}
    else:
        yield ix


def _transient_sell_sources(instructions, grouped, names, mint, observed):
    """Prove the lifetime of a token account absent from both balance snapshots."""
    if observed is None:
        return {}
    starts = defaultdict(list)
    closes = defaultdict(list)
    ambiguous = set()
    for index, top in enumerate(instructions):
        for offset, ix in enumerate((top, *grouped.get(index, ()))):
            if not isinstance(ix, dict):
                return {}
            program = _program(ix, names)
            if program not in TOKEN_PROGRAMS:
                continue
            parsed = ix.get("parsed")
            if not isinstance(parsed, dict):
                accounts = ix.get("accounts")
                if not isinstance(accounts, list) or any(not isinstance(a, str) for a in accounts):
                    return {}
                ambiguous.update(accounts)
                continue
            kind = parsed.get("type")
            initializes = kind in ("initializeAccount", "initializeAccount2", "initializeAccount3")
            if not initializes and kind not in ("closeAccount", "setAuthority"):
                continue
            info = parsed.get("info")
            if not isinstance(info, dict):
                return {}
            account = info.get("account")
            if kind == "setAuthority":
                account = account or info.get("mint")
                if not isinstance(account, str):
                    return {}
                ambiguous.add(account)
                continue
            if not isinstance(account, str):
                return {}
            if account in observed:
                continue
            position = (index, offset)
            if initializes:
                starts[account].append((position, program, info.get("owner"), info.get("mint")))
            else:
                closes[account].append((position, program, info.get("owner")))
    sources = {}
    for account, records in starts.items():
        ended = closes.get(account, [])
        if account in ambiguous or account not in names or len(records) != 1 or len(ended) != 1:
            continue
        opened, program, owner, initialized_mint = records[0]
        closed, close_program, close_owner = ended[0]
        if (initialized_mint == mint and isinstance(owner, str) and owner in names
                and program == close_program and owner == close_owner and opened < closed):
            sources[account] = (owner, program, opened, closed)
    return sources


def _bound_transfers(instructions, names, token_owners, users, mint, curve, direction, transient_sources):
    matched = Counter()
    for position, ix in instructions:
        program = _program(ix, names)
        if program not in TOKEN_PROGRAMS:
            continue
        parsed = ix.get("parsed")
        if not isinstance(parsed, dict) or parsed.get("type") not in {"transfer", "transferChecked"}:
            continue
        info = parsed.get("info")
        if not isinstance(info, dict):
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        source_address, destination_address = info.get("source"), info.get("destination")
        if not isinstance(source_address, str) or not isinstance(destination_address, str):
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        source, dest = token_owners.get(source_address), token_owners.get(destination_address)
        owner = None
        if direction == "BUY" and source == curve:
            owner = dest
        if direction == "SELL" and dest == curve:
            owner = source
            if owner is None and source_address in transient_sources:
                seller, token_program, opened, closed = transient_sources[source_address]
                if token_program == program and opened < position < closed and info.get("authority") == seller:
                    owner = seller
        if owner not in users:
            continue
        if parsed["type"] == "transferChecked":
            if info.get("mint") != mint or not isinstance(info.get("tokenAmount"), dict):
                raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
            value = info["tokenAmount"].get("amount")
        else:
            value = info.get("amount")
        if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 20:
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        amount = int(value)
        if not 0 < amount < 2**64:
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        matched[owner] += amount
    if len(matched) != 1:
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    return next(iter(matched.items()))


def _v3_bound_transfer(ix, action, children, names, token_owners, signers, mint, curve,
                       transient_sources, meta, *, nested=False):
    """Bind the declared Pump V3 wallet and token accounts to its immediate CPI."""
    accounts = ix["accounts"]
    data = _instruction_data(ix.get("data"))
    extended = data is not None and len(data) == 25 and data[24] in PUMP_V3_TRAILING_BYTES.get(action, ())
    # Jito's optional anti-front-running marker follows the Pump accounts.
    jito_marker = (len(accounts) == 18 and accounts[17].startswith(JITO_DONT_FRONT_PREFIX)
                   and valid_pubkey(accounts[17]) and accounts[17] in names and accounts[17] not in signers)
    if (not data or (len(data) != 24 and not extended)
            or (len(accounts) != 17 and not jito_marker) or accounts[1] != mint or accounts[5] != curve
            or not valid_pubkey(accounts[2]) or accounts[2] == mint or accounts[2] not in names
            or accounts[3] not in TOKEN_PROGRAMS or accounts[4] not in TOKEN_PROGRAMS
            or accounts[14] != SYSTEM_PROGRAM or accounts[16] != PUMP_PROGRAM):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    program, vault, trader, trader_token = (accounts[i] for i in (3, 6, 8, 9))
    routed = trader not in signers
    if (not valid_pubkey(trader) or trader not in names or trader in {curve, mint}
            or (routed and not (nested and accounts[2] == WSOL and on_ed25519_curve(trader) is False))
            or vault != canonical_token_account(curve, mint, program) or token_owners.get(vault) != curve
            or trader_token not in names or trader_token in {vault, trader, mint, curve}):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    direction = PUMP_V3_ACTIONS[action]
    first, second = int.from_bytes(data[8:16], "little"), int.from_bytes(data[16:24], "little")
    recipient = token_owners.get(trader_token) if direction == "BUY" else trader
    if direction == "BUY" and (routed or recipient != trader):
        if accounts[2] != WSOL or not valid_pubkey(recipient) or recipient in {curve, mint, vault, trader_token}:
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        # The declared trade account paid the curve even when the token was delivered to another owner.
        _native_curve_payment(children, names, trader, curve, first if action == "buy_exact_quote_in_v3" else second)
    raw = _checked_trade_amount(children, names, token_owners, direction, mint, curve,
                                program, vault, recipient, trader_token, transient_sources, meta)
    if (action == "buy_exact_quote_in_v3" and (not first or raw < second)
            or action != "buy_exact_quote_in_v3" and raw != first):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    return direction, trader, raw


def _native_curve_payment(children, names, trader, curve, maximum):
    payments = []
    for _, child in children:
        if _program(child, names) != SYSTEM_PROGRAM:
            continue
        parsed = child.get("parsed")
        info = parsed.get("info") if isinstance(parsed, dict) and parsed.get("type") == "transfer" else None
        if isinstance(info, dict) and info.get("source") == trader and info.get("destination") == curve:
            payments.append(info.get("lamports"))
    if len(payments) != 1 or type(payments[0]) is not int or not 0 < payments[0] <= maximum:
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    return payments[0]


def _checked_trade_amount(children, names, token_owners, direction, mint, curve,
                          program, vault, wallet, wallet_token, transient_sources, meta):
    """Read a single direct checked token transfer between the declared accounts."""
    source, destination, authority = ((vault, wallet_token, curve) if direction == "BUY"
                                     else (wallet_token, vault, wallet))
    protected_accounts = (vault, wallet_token)
    bound = []
    for position, child in children:
        called_program = _program(child, names)
        if called_program not in TOKEN_PROGRAMS:
            continue
        parsed = child.get("parsed")
        info = parsed.get("info") if isinstance(parsed, dict) else None
        if not isinstance(info, dict):
            child_accounts = child.get("accounts")
            if (not isinstance(child_accounts, list) or any(not isinstance(account, str) for account in child_accounts)
                    or any(account in child_accounts for account in protected_accounts)):
                raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
            continue
        if not any(info.get(key) in protected_accounts for key in ("source", "destination", "account")):
            continue
        if (called_program != program or parsed.get("type") != "transferChecked"
                or (info.get("source"), info.get("destination"), info.get("mint"), info.get("authority"))
                != (source, destination, mint, authority)):
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        amount = info.get("tokenAmount")
        decimals = amount.get("decimals") if isinstance(amount, dict) else None
        if type(decimals) is not int or not 0 <= decimals <= 255:
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        bound.append((position, child))
    if len(bound) != 1:
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    protected_indexes = {names.index(account) for account in protected_accounts}
    for field in ("preTokenBalances", "postTokenBalances"):
        for row in meta[field]:
            account_index = row.get("accountIndex")
            if type(account_index) is not int or account_index not in protected_indexes:
                continue
            token_amount = row.get("uiTokenAmount")
            if (row.get("mint") != mint or row.get("programId", program) != program
                    or not isinstance(token_amount, dict) or type(token_amount.get("decimals")) is not int
                    or token_amount["decimals"] != decimals):
                raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    _, raw = _bound_transfers(bound, names, token_owners, {wallet}, mint, curve, direction, transient_sources)
    return raw


def _cpi_stack(top, nested):
    root_height = top.get("stackHeight", 1)
    if type(root_height) is not int or root_height != 1:
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    previous_height = 1
    for child in nested:
        height = child.get("stackHeight")
        if type(height) is not int or not 2 <= height <= previous_height + 1:
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        previous_height = height


def _routed_native_trade(data, layout, accounts, children, names, token_owners, mint, curve, meta):
    """Attribute an executed Pump CPI to its trade account, including program-derived signers."""
    direction, minimum_accounts, program_index = layout
    if (len(accounts) < minimum_accounts or accounts[2:4] != [mint, curve]
            or accounts[7] != SYSTEM_PROGRAM or accounts[11] != PUMP_PROGRAM
            or not (len(data) == 24 or (direction == "BUY" and len(data) == 25 and data[24] in (0, 1)))):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    vault, token_account, trader = accounts[4:7]
    program = accounts[program_index]
    if (program not in TOKEN_PROGRAMS or on_ed25519_curve(trader) is not False
            or trader not in names or trader in {curve, mint} or token_account not in names
            or len({vault, token_account, trader, curve, mint}) != 5
            or vault != canonical_token_account(curve, mint, program)
            or token_owners.get(vault) != curve or token_owners.get(token_account) != trader):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    raw = _checked_trade_amount(children, names, token_owners, direction, mint, curve,
                                program, vault, trader, token_account, {}, meta)
    if raw != int.from_bytes(data[8:16], "little"):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    if direction == "BUY":
        _native_curve_payment(children, names, trader, curve, int.from_bytes(data[16:24], "little"))
    return direction, trader, raw


PUMP_MULTI_HOP_SWAP = hashlib.sha256(b"global:multi_hop_swap").digest()[:8]
PUMP_MULTI_HOP_CURVE_SWAP = hashlib.sha256(b"global:multi_hop_curve_swap").digest()[:8]


def _multi_hop_curve_buy(ix, parent, children, names, token_owners, signers, mint, curve, meta):
    """Bind a native one-hop PumpSwap route to its Pump curve payment and receipt.

    The two program IDLs define the fixed account prefixes and Borsh args.
    This path proves the observed Mint/WSOL curve hop from its five extra accounts
    and transfers. Additional hops, other assets and unproved accounts remain open.
    """
    data = _instruction_data(ix.get("data"))
    parent_data = _instruction_data(parent.get("data"))
    accounts, outer_accounts = ix["accounts"], parent.get("accounts")
    if (data is None or len(data) != 21 or data[16:20] != b"\x01\x00\x00\x00"
            or parent_data is None or len(parent_data) != 24 or parent_data[:8] != PUMP_MULTI_HOP_SWAP
            or _program(parent, names) != PUMP_SWAP_PROGRAM or len(accounts) != 18
            or not isinstance(outer_accounts, list) or len(outer_accounts) != 21
            or not all(isinstance(account, str) and account in names for account in [*accounts, *outer_accounts])):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")

    trader, source, destination = outer_accounts[:3]
    legacy, token_2022 = LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM
    if (outer_accounts[7:10] != [legacy, token_2022, SYSTEM_PROGRAM]
            or outer_accounts[11:13] != [PUMP_SWAP_PROGRAM, PUMP_PROGRAM]
            or accounts[:8] != [outer_accounts[13], outer_accounts[14], outer_accounts[3], trader, trader,
                                source, destination, outer_accounts[6]]
            or accounts[8:13] != [legacy, token_2022, SYSTEM_PROGRAM, outer_accounts[15], PUMP_PROGRAM]
            or accounts[13:] != outer_accounts[16:]
            or accounts[13:16] != [mint, WSOL, curve]
            or not valid_pubkey(trader)
            or (trader not in signers and (ix["stackHeight"] <= 2 or on_ed25519_curve(trader) is not False))
            or source != canonical_token_account(trader, WSOL, legacy)):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")

    vault = accounts[16]
    program = next((pid for pid in (legacy, token_2022)
                    if vault == canonical_token_account(curve, mint, pid)
                    and destination == canonical_token_account(trader, mint, pid)), None)
    if (program is None or len({trader, curve, mint, source, destination, vault}) != 6
            or token_owners.get(vault) != curve or token_owners.get(destination) != trader):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    raw = _checked_trade_amount(children, names, token_owners, "BUY", mint, curve,
                                program, vault, trader, destination, {}, meta)
    expected_paid = int.from_bytes(data[8:16], "little")
    minimum_received = int.from_bytes(parent_data[16:24], "little")
    if (data[8:16] != parent_data[8:16] or raw < minimum_received
            or _native_curve_payment(children, names, trader, curve, expected_paid) != expected_paid):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")

    indexes = (names.index(vault), names.index(destination))
    before, after = ({row["accountIndex"]: row["uiTokenAmount"].get("amount") for row in meta[field]
                      if type(row.get("accountIndex")) is int and row["accountIndex"] in indexes}
                     for field in ("preTokenBalances", "postTokenBalances"))
    balances = (before.get(indexes[0]), after.get(indexes[0]),
                before.get(indexes[1], "0"), after.get(indexes[1]))
    if any(not isinstance(value, str) or not 0 < len(value) <= 20
           or not value.isascii() or not value.isdecimal() or int(value) >= 2**64 for value in balances):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    pre_vault, post_vault, pre_destination, post_destination = map(int, balances)
    if pre_vault - post_vault != raw or post_destination - pre_destination != raw:
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    return "BUY", trader, raw


def _opening_actions(tx, row, mint, curve, pool=None):
    if not isinstance(tx, dict) or tx.get("slot") != row["slot"] or type(tx.get("slot")) is not int:
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    wrapper, meta = tx.get("transaction"), tx.get("meta")
    block_time = tx.get("blockTime")
    listed_block_time = row.get("blockTime")
    if block_time is not None and listed_block_time is not None and block_time != listed_block_time:
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    if not isinstance(wrapper, dict) or not isinstance(meta, dict) or "err" not in meta or meta["err"] is not None:
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    signatures, message = wrapper.get("signatures"), wrapper.get("message")
    if not isinstance(signatures, list) or not signatures or signatures[0] != row["signature"] or not isinstance(message, dict):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    keys, instructions, inner = message.get("accountKeys"), message.get("instructions"), meta.get("innerInstructions")
    if not isinstance(keys, list) or not isinstance(instructions, list) or not isinstance(inner, list):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
    names, signers = [], set()
    for key in keys:
        if not isinstance(key, dict) or not isinstance(key.get("pubkey"), str) or type(key.get("signer")) is not bool:
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        names.append(key["pubkey"])
        if key["signer"]:
            signers.add(key["pubkey"])
    if not names or len(set(names)) != len(names):
        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")

    grouped = {}
    for group in inner:
        if not isinstance(group, dict):
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        index, members = group.get("index"), group.get("instructions")
        if type(index) is not int or not 0 <= index < len(instructions) or index in grouped or not isinstance(members, list):
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        grouped[index] = members

    if pool is not None:
        if pool.get("program") is not None:
            from . import dlmm_opening, launchlab_opening, whirlpool_opening
            pool_actions = {module.PROGRAM: module.actions for module in (
                launchlab_opening, dlmm_opening, whirlpool_opening)}.get(pool["program"])
            if pool_actions is None:
                raise OpeningEvidenceError("UNSUPPORTED_POOL_PROGRAM")
        elif pool.get("hook") is True:
            from .dbc_hook_opening import actions as pool_actions
        else:
            from .dbc_opening import actions as pool_actions
        return pool_actions(pool, names, signers, instructions, grouped, meta)

    actions = []
    token_owners = transient_sources = None
    for index, top in enumerate(instructions):
        nested = grouped.get(index, [])
        if any(not isinstance(ix, dict) for ix in [top, *nested]):
            raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
        group_actions = [(ix, _action(ix, names, mint, curve)) for ix in [top, *nested]]
        if any(action in PUMP_V3_ACTIONS or action == "multi_hop_curve_swap" for _, action in group_actions):
            _cpi_stack(top, nested)
        for offset, (ix, action) in enumerate(group_actions):
            if action == "CREATE":
                actions.append(("CREATE", None, None))
                continue
            if action in (None, "NON_TRADE"):
                continue
            if action == "OTHER":
                raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
            if token_owners is None:
                token_owners, observed = _token_accounts(meta, names, mint)
            direction = PUMP_V3_ACTIONS.get(action, action)
            if direction == "SELL" and transient_sources is None:
                transient_sources = _transient_sell_sources(instructions, grouped, names, mint, observed)
            if offset == 0:
                children = [((index, child_offset), child)
                            for child_offset, child in enumerate(nested, start=1)
                            if action not in PUMP_V3_ACTIONS or child["stackHeight"] == 2]
                # A nested market invocation is not evidence for the parent's own fill.
                if any(PUMP_V3_ACTIONS.get(other, other) in {"BUY", "SELL", "multi_hop_curve_swap"}
                       for _, other in group_actions[1:]):
                    raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
            else:
                height = ix.get("stackHeight")
                if type(height) is not int or height < 2:
                    raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
                children = []
                for child_offset, child in enumerate(nested[offset:], start=offset + 1):
                    child_height = child.get("stackHeight")
                    if type(child_height) is not int:
                        raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
                    if child_height <= height:
                        break
                    if child_height == height + 1:
                        children.append(((index, child_offset), child))
            if action in PUMP_V3_ACTIONS:
                actions.append(_v3_bound_transfer(ix, action, children, names, token_owners, signers,
                                                  mint, curve, transient_sources or {}, meta, nested=bool(offset)))
                continue
            if action == "multi_hop_curve_swap":
                if not offset:
                    raise OpeningEvidenceError("TRANSACTION_EVIDENCE_INCOMPLETE")
                parent = next((ancestor for ancestor in reversed(nested[:offset - 1])
                               if ancestor["stackHeight"] < ix["stackHeight"]), top)
                actions.append(_multi_hop_curve_buy(ix, parent, children, names, token_owners, signers,
                                                    mint, curve, meta))
                continue
            if offset and len(ix["accounts"]) >= 7 and ix["accounts"][6] not in signers:
                data = _instruction_data(ix.get("data"))
                routed = PUMP_ROUTED_NATIVE.get(data[:8]) if data is not None else None
                if routed is not None:
                    _cpi_stack(top, nested)
                    actions.append(_routed_native_trade(data, routed, ix["accounts"], children, names,
                                                        token_owners, mint, curve, meta))
                    continue
            users = signers.intersection(ix["accounts"]) - {curve}
            owner, raw = _bound_transfers(children, names, token_owners, users, mint, curve, action,
                                          transient_sources or {})
            actions.append((action, owner, raw))
    return actions


def _valid_block_signature(value):
    if not isinstance(value, str) or not 64 <= len(value) <= 88:
        return False
    number = 0
    try:
        for char in value:
            number = number * 58 + BASE58.index(char)
    except ValueError:
        return False
    leading_zeros = len(value) - len(value.lstrip("1"))
    return leading_zeros + (number.bit_length() + 7) // 8 == 64


def _finalized_cutoff_order(rpc, slot, curve_signatures):
    evidence = {"basis": "FINALIZED_BLOCK_SIGNATURE_ORDER", "slot": slot}
    try:
        block = rpc.call("getBlock", [slot, CA_BLOCK_SIGNATURE_OPTIONS.copy()], ttl=TX_TTL)
    except RPCJobBudgetExceeded:
        raise
    except Exception:
        return {**evidence, "status": "SOURCE_UNAVAILABLE"}, {}
    if block is None:
        return {**evidence, "status": "SOURCE_UNAVAILABLE"}, {}
    if not isinstance(block, dict):
        return {**evidence, "status": "BLOCK_EVIDENCE_INVALID"}, {}
    signatures, blockhash, parent = block.get("signatures"), block.get("blockhash"), block.get("parentSlot")
    if (not valid_pubkey(blockhash) or type(parent) is not int or not 0 <= parent < slot
            or not isinstance(signatures, list) or not signatures
            or any(not _valid_block_signature(signature) for signature in signatures)
            or len(set(signatures)) != len(signatures)):
        return {**evidence, "status": "BLOCK_EVIDENCE_INVALID"}, {}
    positions = {signature: index for index, signature in enumerate(signatures) if signature in curve_signatures}
    if len(positions) != len(curve_signatures):
        return {**evidence, "status": "CURVE_SIGNATURES_MISSING", "blockhash": blockhash,
                "parent_slot": parent, "matched_signature_count": len(positions),
                "expected_signature_count": len(curve_signatures)}, {}
    return {**evidence, "status": "VERIFIED", "blockhash": blockhash, "parent_slot": parent,
            "curve_signature_positions": [{"signature": signature, "block_index": index}
                                          for signature, index in positions.items()]}, positions


def _pool_order(rpc, pages, buyers, leg_order, create, trades, output):
    """Order a pool's first fills by finalized block and instruction position.

    One block read per tied slot, including repeat purchases by the same payer.
    Address-page order is never used as a substitute for execution order.
    """
    groups = defaultdict(list)
    for owner, evidence in buyers.items():
        groups[evidence["slot"]].append((owner, evidence["purchases"]))
    needed = {slot for slot, rows in groups.items() if len(rows) > 1 or len(rows[0][1]) > 1}
    signatures = defaultdict(set)
    for page in pages:
        for row in page:
            if row["slot"] in needed:
                signatures[row["slot"]].add(row["signature"])
    positions, ranks, proofs = {}, {}, {}
    first = 1
    for slot in sorted(groups):
        rows = groups[slot]
        if slot in needed:
            fills = {sig for _, purchases in rows for sig, _, _ in purchases}
            if len(fills) == 1:
                # The decoder visits outer instructions and their CPIs in execution order.
                slot_positions = {next(iter(fills)): 0}
                proof = {"slot": slot, "basis": "ONE_TRANSACTION_INSTRUCTION_ORDER", "status": "VERIFIED"}
            else:
                params = [slot, CA_BLOCK_SIGNATURE_OPTIONS.copy()]
                optional = getattr(rpc, "can_read_optional", None)
                if optional and not optional("getBlock", params, ttl=TX_TTL):
                    first += len(rows)
                    continue
                proof, slot_positions = _finalized_cutoff_order(rpc, slot, signatures[slot])
                if slot_positions and slot == create["slot"] and any(
                        slot_positions[sig] < slot_positions[create["signature"]] for sig in trades & fills):
                    raise OpeningEvidenceError("LAUNCH_CREATION_NOT_VERIFIED")
            proofs[slot] = proof
            if slot_positions:
                positions.update(slot_positions)
                indexes = {owner: min((positions[sig], leg_order[sig, owner]) for sig, _, _ in purchases)
                           for owner, purchases in rows}
                for rank, owner in enumerate(sorted(indexes, key=indexes.get), first):
                    ranks[owner] = rank
        first += len(rows)
    if proofs:
        output["slot_orders"] = list(proofs.values())
    return ranks, positions, proofs


def holding_status(bought_raw, current_raw):
    if current_raw is None or bought_raw is None:
        return "UNRESOLVED"
    if current_raw <= 0:
        return "CLEARED"
    if current_raw > bought_raw:
        return "ADDED"
    if current_raw < bought_raw:
        return "PARTIAL_REDUCED"
    return "HOLDING"


def collect_launch_flow(mint, rpc, *, launch=None, current_balances=None, supply_raw=None,
                        excluded_owners=(), progress=None, prefetch_page_transactions=True,
                        prefetch_slot_transactions=False, market=None, opening_pool=None):
    """Read the verified curve's finalized history, then classify its opening.

    The source is read to an explicit empty page. The parse stops only once the
    first-70 cutoff slot and the independent sniper window have both been read.
    Full wallet history and the Scanner do not use this opening view.
    """
    pump = (launch or {}).get("pump") or {}
    verified = (opening_pool is None and pump.get("status") == "VERIFIED_CHAIN_STATE"
                and isinstance(pump.get("bonding_curve"), str) and bool(pump["bonding_curve"]))
    curve = pump["bonding_curve"] if verified else None
    creator = pump.get("creator") if verified else None
    known_balance = current_balances is not None

    def pct(raw):
        if raw is None or not supply_raw:
            return None
        return holder_percent(int(raw), int(supply_raw))

    def creator_details(owner, scope):
        current = current_balances.get(owner, 0) if known_balance else None
        return {"creator": owner, "current_raw": str(current) if current is not None else None,
                "current_pct": pct(current), "early_bought_raw": None, "status": "UNRESOLVED",
                "sell_status": "UNRESOLVED", "verified_sell": None, "verified_sales": [],
                "scope": scope + "; OPENING_WINDOW_TRADES"}

    dev = creator_details(creator, "CHAIN_VERIFIED_CREATOR") if creator else None
    out = {"version": 2, "address": curve or mint, "address_kind": "PUMP_BONDING_CURVE" if verified else "MINT",
           "creator": creator, "dev": dev, "current_balance_source": (
               "COMPLETE_MINT_ENUMERATION" if known_balance else "UNRESOLVED"),
           "limits": {"buyers": MAX_BUYERS, "sniper_slots": SNIPER_SLOTS},
           "definitions": {"sniper": "BUY_WITHIN_3_SLOTS_AFTER_CREATE_EXCLUDING_CREATOR",
                           "bundle": "BUY_IN_CREATE_SLOT_OR_MULTIPLE_BUYERS_IN_ONE_TRANSACTION",
                           "signal_scope": "EARLY_TRADE_BEHAVIOUR_NOT_CONTROL_PROOF",
                           "purchase": "PUMP_PROGRAM_INSTRUCTION_AND_BOUND_TOKEN_TRANSFER" if verified else None,
                           "buy_count": "DISTINCT_BUY_SIGNATURES_IN_FIRST_BUY_SLOT",
                           "buyer": "ONCHAIN_TRADE_ACCOUNT"}}
    pool = None
    basis = "PUMP_MINT_AND_CURVE_CREATE"
    if not verified:
        reason = "MARKET_LAUNCH_ADDRESS_NOT_VERIFIED"
        from . import opening_pools, launchlab_opening
        if opening_pool is not None:
            out.update(address=opening_pool, address_kind="TRADING_POOL", opening_scope="POOL")
            pool, reason = opening_pools.trading_pool(mint, pump.get("slot"), rpc, opening_pool)
        elif (pump.get("status") == "NOT_PUMP_LAUNCH" and valid_pubkey(mint)
                and type(pump.get("slot")) is int and pump["slot"] > 0):
            pool, reason = opening_pools.discover(mint, pump["slot"], rpc, market)
        if pool is None:
            return {**out, "status": "UNAVAILABLE", "reason": reason}
        curve = pool["pool"]
        ray = pool.get("program") == launchlab_opening.PROGRAM
        family = "RAYDIUM_LAUNCHLAB" if ray else "METEORA_DBC"
        if opening_pool is not None:
            from .pool_programs import LAYOUTS
            family = LAYOUTS[pool["program"]]["name"]
            out["quote_mint"] = pool["quote"]
            out["definitions"]["sniper"] = "BUY_WITHIN_3_SLOTS_AFTER_POOL_INIT_EXCLUDING_INITIALIZER"
        basis = family + "_POOL_INITIALIZE"
        out.update(address=curve, address_kind=family + ("_VIRTUAL_POOL" if family == "METEORA_DBC" else "_POOL"))
        if pool.get("hook"):
            out["pool_variant"] = "TRANSFER_HOOK_POOL"
        out["definitions"]["purchase"] = family + "_SWAP_AND_BOUND_TOKEN_TRANSFERS"

    pages, parsed, previous_slot, before, seen = [], 0, None, None, set()
    out.update(signature_requests=0, signature_count=0, window_method="CURVE_CURSOR_TO_PROVIDER_EMPTY")
    curve_slot = (pool or pump).get("slot")
    anchored_slot = None
    while True:
        options = {"commitment": "finalized", "limit": SIGNATURE_PAGE}
        if before is None and type(curve_slot) is int and curve_slot > 0:
            replay = getattr(rpc, "replays_request", None)
            if not callable(replay) or not replay("getSignaturesForAddress", [curve, options], ttl=300):
                options["minContextSlot"] = anchored_slot = curve_slot
        if before is not None:
            options["before"] = before
        out["signature_requests"] += 1
        try:
            page = rpc.call("getSignaturesForAddress", [curve, options], ttl=300)
            previous_slot = _signature_page(page, seen, before, previous_slot)
        except RPCJobBudgetExceeded:
            raise
        except OpeningEvidenceError as exc:
            return {**out, "status": "PARTIAL", "reason": str(exc)}
        except Exception:
            return {**out, "status": "PARTIAL", "reason": "SIGNATURE_SOURCE_UNAVAILABLE"}
        if not page:
            break
        pages.append(page)
        out["signature_count"] += len(page)
        before = page[-1]["signature"]
    out["oldest_reach"] = "PROVIDER_EMPTY_PAGE"
    excluded = set(excluded_owners) | {curve}
    create, cutoff = None, None
    error_slots = Counter()
    buy_evidence = {}
    sales_by_owner = defaultdict(list)
    possible_launch_trades = set()
    multi_buyer_txs = 0
    leg_order = {}

    def transactions():
        if prefetch_slot_transactions:
            # The scoped opening needs every transaction of a cutoff slot,
            # but never a later slot. Schedule same-slot batches only after
            # the previous slot has been processed, including page seams.
            chronological=(row for page in reversed(pages) for row in reversed(page))
            for slot, group in groupby(chronological,key=lambda r:r["slot"]):
                if create is not None and cutoff is not None and slot > max(cutoff,create["slot"]+SNIPER_SLOTS):
                    return
                rows=list(group)
                if getattr(rpc,"supports_transaction_batches",False):
                    signatures=[r["signature"] for r in rows if r["err"] is None]
                    if len(signatures)>1:
                        rpc.prefetch_transactions(signatures,ttl=TX_TTL)
                yield from rows
            return
        for page in reversed(pages):
            if prefetch_page_transactions and getattr(rpc, "supports_transaction_batches", False):
                signatures = [row["signature"] for row in reversed(page) if row["err"] is None]
                rpc.prefetch_transactions(signatures, ttl=TX_TTL)
            yield from reversed(page)

    for row in transactions():
        slot, signature = row["slot"], row["signature"]
        if create is not None and cutoff is not None and slot > max(cutoff, create["slot"] + SNIPER_SLOTS):
            break
        if row["err"] is not None:
            continue
        try:
            tx = rpc.call("getTransaction", [signature, TX_OPTIONS], ttl=TX_TTL)
        except RPCJobBudgetExceeded:
            raise
        except Exception:
            error_slots[slot] += 1
            continue
        try:
            actions = _opening_actions(tx, row, mint, curve, pool) if pool else _opening_actions(tx, row, mint, curve)
        except OpeningEvidenceError:
            error_slots[slot] += 1
            continue
        parsed += 1
        if progress is not None and parsed % 25 == 0:
            progress(parsed)
        creations = [owner for action, owner, _ in actions if action == "CREATE"]
        if creations:
            if create is not None or len(creations) != 1:
                return {**out, "status": "PARTIAL", "reason": "CONFLICTING_LAUNCH_CREATION"}
            # Unlike the order of signatures in a slot, instruction order
            # within a single transaction is known, including nested swaps.
            if actions[0][0] != "CREATE":
                return {**out, "status": "PARTIAL", "reason": "LAUNCH_CREATION_NOT_VERIFIED"}
            if pool:
                creator = creations[0]
            create = {"signature": signature, "slot": slot, "block_time": row.get("blockTime"),
                      "create_instruction_observed": True, "basis": basis}
            if opening_pool is None:
                from .issuance import attest
                proof, reason = attest(tx, mint, curve, pool, create)
                if proof:
                    create["issuance"] = proof
                else:
                    create["issuance_gap"] = reason
        if (create is None or slot == create["slot"]) and any(side in {"BUY", "SELL"} for side, _, _ in actions):
            possible_launch_trades.add(signature)
        tx_buyers, tx_sellers = Counter(), Counter()
        for action, owner, amount in actions:
            if action == "BUY" and owner not in excluded:
                prior = tx_buyers[owner]
                tx_buyers[owner] = None if amount is None or prior is None else prior + amount
            if action == "SELL":
                # The creator may be learned later in this very slot, even
                # on a different page. Bind the full fill by owner first.
                tx_sellers[owner] += amount
        for owner, amount in tx_sellers.items():
            sales_by_owner[owner].append({"signature": signature, "slot": slot, "token_raw": str(amount)})
        if not tx_buyers:
            continue
        multi_buyer_txs += len(tx_buyers) > 1
        for index, (owner, amount) in enumerate(tx_buyers.items()):
            leg_order[signature, owner] = index
            buyer = buy_evidence.setdefault(owner, {"slot": slot, "purchases": [],
                                                     "bundle": False})
            if buyer["slot"] == slot:
                buyer["purchases"].append((signature, amount, row.get("blockTime")))
            if cutoff is None or slot <= cutoff:
                buyer["bundle"] |= len(tx_buyers) > 1
        if cutoff is None and len(buy_evidence) >= MAX_BUYERS:
            cutoff = slot

    transaction_errors = sum(error_slots.values())
    out.update(create=create, parsed_transactions=parsed, transaction_errors=transaction_errors,
               multi_buyer_transactions=multi_buyer_txs,
               parse_stop="BUYER_LIMIT" if cutoff is not None else "EARLIEST_TRANSACTIONS_EXHAUSTED")
    if create is None or any(b["slot"] < create["slot"] for b in buy_evidence.values()):
        return {**out, "status": "PARTIAL", "reason": "LAUNCH_CREATION_NOT_VERIFIED"}

    # A finalized address page can list same-slot buys before its creation
    # record. The proved curve and mint bind these buys to the same launch.
    start = create["slot"]
    end = start + SNIPER_SLOTS
    latest = pages[0][0]["slot"]
    if anchored_slot is not None:
        latest = max(latest, anchored_slot)
    window_complete = bool(creator) and latest >= end and not any(start <= s <= end for s in error_slots)
    ranked_errors = any(cutoff is None or s <= cutoff for s in error_slots)
    # Stable display only. Neither address nor signature is evidence of
    # execution order. Only finalized block positions can resolve a cutoff.
    ordered_buyers = sorted(((o, e) for o, e in buy_evidence.items() if cutoff is None or e["slot"] <= cutoff),
                            key=lambda item: (item[1]["slot"], item[0]))
    tie_overflow = len(ordered_buyers) > MAX_BUYERS
    slot_counts = Counter(buyer["slot"] for buyer in buy_evidence.values())
    rank_by_slot = {}
    rank = 1
    for slot in sorted(slot_counts):
        rank_by_slot[slot] = rank if slot_counts[slot] == 1 else None
        rank += slot_counts[slot]
    ranked_cutoff = {}
    outside_cutoff = set()
    positions = {}
    order_incomplete = False
    if pool and not ranked_errors:
        try:
            ranked_cutoff, positions, proofs = _pool_order(
                rpc, pages, buy_evidence, leg_order, create, possible_launch_trades, out)
        except OpeningEvidenceError as exc:
            return {**out, "status": "PARTIAL", "reason": str(exc)}
        order_incomplete = any(
            owner not in ranked_cutoff and (slot_counts[item["slot"]] > 1 or len(item["purchases"]) > 1)
            for owner, item in ordered_buyers)
        ordered_buyers.sort(key=lambda pair: (pair[1]["slot"], ranked_cutoff.get(pair[0], 0)))
        if tie_overflow and cutoff in proofs:
            out["cutoff_order"] = proofs[cutoff]
            if all(owner in ranked_cutoff for owner, e in ordered_buyers if e["slot"] == cutoff):
                outside_cutoff = {owner for owner, _ in ordered_buyers[MAX_BUYERS:]}
                tie_overflow = False
    elif tie_overflow and not ranked_errors:
        cutoff_signatures = {row["signature"] for page in pages for row in page if row["slot"] == cutoff}
        order_evidence, positions = _finalized_cutoff_order(rpc, cutoff, cutoff_signatures)
        out["cutoff_order"] = order_evidence
        if positions:
            if cutoff == start and any(positions[sig] < positions[create["signature"]]
                                       for sig in possible_launch_trades & cutoff_signatures):
                return {**out, "status": "PARTIAL", "reason": "LAUNCH_CREATION_NOT_VERIFIED"}
            previous = [(owner, evidence) for owner, evidence in ordered_buyers if evidence["slot"] != cutoff]
            cutoff_buyers = [(owner, evidence) for owner, evidence in ordered_buyers if evidence["slot"] == cutoff]
            first_indexes = {owner: min(positions[signature] for signature, _, _ in evidence["purchases"])
                             for owner, evidence in cutoff_buyers}
            cutoff_buyers.sort(key=lambda item: first_indexes[item[0]])
            seats = MAX_BUYERS - len(previous)
            if first_indexes[cutoff_buyers[seats - 1][0]] != first_indexes[cutoff_buyers[seats][0]]:
                counts = Counter(first_indexes.values())
                for index, (owner, _) in enumerate(cutoff_buyers, start=len(previous) + 1):
                    ranked_cutoff[owner] = index if counts[first_indexes[owner]] == 1 else None
                    if index > MAX_BUYERS:
                        outside_cutoff.add(owner)
                ordered_buyers = previous + cutoff_buyers
                tie_overflow = False
            else:
                order_evidence["status"] = "BOUNDARY_WITHIN_ONE_TRANSACTION"

    def sales_for(owner, through=None):
        return sorted((sale for sale in sales_by_owner.get(owner, ())
                       if sale["slot"] >= start and (through is None or sale["slot"] <= through)),
                      key=lambda sale: (sale["slot"], positions.get(sale["signature"], 0), sale["signature"]))

    result, tied, excluded_at_cutoff, sniper_rows = [], [], [], []
    after_ranked_window = [(o, e) for o, e in buy_evidence.items() if cutoff is not None and e["slot"] > cutoff]
    for owner, evidence in ordered_buyers + after_ranked_window:
        slot, purchases = evidence["slot"], evidence["purchases"]
        ranked_purchases = all(p[0] in positions for p in purchases)
        if ranked_purchases:
            purchases = sorted(purchases, key=lambda purchase: positions[purchase[0]])
        else:
            purchases = sorted(purchases, key=lambda purchase: purchase[0])
        # A finalized transaction index can order multiple buys by the same
        # wallet. Buys in unresolved slots still have no established first tx.
        signature, first_amount, block_time = (
            purchases[0] if len(purchases) == 1 or ranked_purchases else (None, None, None))
        current = current_balances.get(owner, 0) if known_balance else None
        buyer_rank = ranked_cutoff.get(owner, rank_by_slot[slot]) if not ranked_errors else None
        # Sales are proved opening trades, independent of the first buy's
        # ordering within its slot or any change in the current holding.
        verified_sales = sales_for(owner, cutoff)
        row = {"owner": owner, "rank": buyer_rank,
               "first_signature": signature, "first_signatures": [s for s, _, _ in purchases],
               "first_slot": slot, "first_block_time": block_time, "buy_count": len(purchases),
               "bought_raw": None if first_amount is None else str(first_amount),
               "verified_sales": verified_sales,
               "current_raw": None if current is None else str(current), "current_pct": pct(current),
               "status": holding_status(first_amount, current), "sol_outflow_lamports": None,
               "is_creator": owner == creator, "bundle": owner != creator and (slot == start or evidence["bundle"]),
               "sniper": bool(creator) and owner != creator and start <= slot <= end}
        if row["sniper"]:
            sniper_rows.append(row)
        if cutoff is None or slot <= cutoff:
            rows = tied if tie_overflow and slot == cutoff else excluded_at_cutoff if owner in outside_cutoff else result
            rows.append(row)
    if pool:
        dev = creator_details(creator, "POOL_INITIALIZER" if opening_pool else "LAUNCH_CREATOR_INSTRUCTION")
        out.update(creator=creator, dev=dev)
    if dev is not None:
        # The creator window also covers sniper slots beyond the buyer
        # cutoff, even when the creator never made a ranked purchase.
        dev["verified_sales"] = sales_for(creator)
        if dev["verified_sales"]:
            # Backwards-compatible proof of a sale, not a first-sale claim.
            dev["verified_sell"] = dev["verified_sales"][0]
            dev["sell_status"] = "VERIFIED"
        elif not transaction_errors:
            dev["sell_status"] = "NOT_OBSERVED_IN_READ_WINDOW"
        if not transaction_errors and not tie_overflow:
            creator_buy = next((row for row in result if row["is_creator"]), None)
            if creator_buy is not None:
                dev["early_bought_raw"] = creator_buy["bought_raw"]
                dev["status"] = creator_buy["status"]
    out["buyers"] = result
    if excluded_at_cutoff:
        out["cutoff_slot"] = cutoff
        out["verified_after_cutoff_buyers"] = excluded_at_cutoff
    if tied:
        out["cutoff_slot"] = cutoff
        out["unranked_cutoff_buyers"] = tied

    def group(rows):
        held = sum(int(r["current_raw"]) for r in rows) if known_balance else None
        bought = sum(int(r["bought_raw"]) for r in rows) if all(r["bought_raw"] is not None for r in rows) else None
        return {"count": len(rows), "bought_raw": None if bought is None else str(bought), "bought_pct": pct(bought),
                "current_raw": None if held is None else str(held), "current_pct": pct(held),
                "cleared": sum(r["status"] == "CLEARED" for r in rows) if known_balance else None}

    out["sniper_window"] = {
        "start_slot": start, "end_slot": end, "status": "OK" if window_complete else "PARTIAL",
        "verified_count": len(sniper_rows) if creator else None,
        "owners": sorted(row["owner"] for row in sniper_rows),
    }
    summary = {}
    if window_complete:
        summary["snipers"] = group(sniper_rows)
    if not (ranked_errors or tie_overflow):
        summary.update(first_buyers=group(result), bundles=group([r for r in result if r["bundle"]]))
    if summary:
        out["summary"] = summary
    if transaction_errors or tie_overflow:
        return {**out, "status": "PARTIAL", "reason": ("TRANSACTION_EVIDENCE_INCOMPLETE"
                if transaction_errors else "BUYER_ORDER_AT_CUTOFF_UNRESOLVED")}
    if order_incomplete and opening_pool is not None:
        return {**out, "status": "PARTIAL", "reason": "BUYER_ORDER_UNRESOLVED"}
    return {**out, "status": "OK", "reason": None}
