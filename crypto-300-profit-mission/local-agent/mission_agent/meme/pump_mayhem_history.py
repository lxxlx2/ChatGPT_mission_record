"""Prove selected Mayhem-vault history from successful finalized transactions."""

from hashlib import sha256

from ..frank.parser import WSOL, _program_id
from ..signals.multi_buy_proof import COMPUTE, _amount, _b58, _balances
from .historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
from .holder_ranks import ALPHABET, TOKEN_2022_PROGRAM, b58decode32, find_program_address
from .launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
from .pump_mayhem import MAYHEM_BUY, MAYHEM_PROGRAM, MAYHEM_SELL, MAYHEM_SOL_VAULT

MAYHEM_MINT_ALLOCATION = 'PUMP_MAYHEM_MINT_ALLOCATION'
SYSTEM = '11111111111111111111111111111111'
PUMP_FEE = 'pfeeUxB6jkeY1Hxd7CsFCAjcbHA9rWtchMGdZ6VojVZ'

# Pump's published legacy buy/sell and TradeEvent ABI:
# https://github.com/pump-fun/pump-public-docs/blob/main/idl/pump.json
PUMP_TRADE_EVENT = bytes.fromhex('e445a52e51cb9a1d') + sha256(b'event:TradeEvent').digest()[:8]
BUY = sha256(b'global:buy').digest()[:8]
SELL = sha256(b'global:sell').digest()[:8]
CREATE_V2 = sha256(b'global:create_v2').digest()[:8]
MAYHEM_INIT = bytes.fromhex('9dbd5e485545cc2d')

PUMP_EVENT_AUTHORITY = find_program_address([b'__event_authority'], PUMP_PROGRAM)[0]
PUMP_GLOBAL = find_program_address([b'global'], PUMP_PROGRAM)[0]
PUMP_MINT_AUTHORITY = find_program_address([b'mint-authority'], PUMP_PROGRAM)[0]
MAYHEM_EVENT_AUTHORITY = find_program_address([b'__event_authority'], MAYHEM_PROGRAM)[0]
MAYHEM_GLOBAL = find_program_address([b'global-params'], MAYHEM_PROGRAM)[0]

# The recorded Mayhem instructions wrap legacy Pump CPI. Route arguments
# describe the strategy; the nested Pump instruction supplies actual limits.
BUY_BRIDGE = (2, 5, 6, 7, 8, 0, 3, 1, 4, 9, 10, 11, 12, 13, 14, 15, None, None, 16, 17)
SELL_BRIDGE = (6, 2, 5, 9, 7, 0, 3, 1, 4, 8, 10, 11, 12, 13, None, None, 14, 15)


def _u64(data, offset):
    return int.from_bytes(data[offset:offset + 8], 'little')


def _mayhem_event_lamports(encoded, mint, amount, buy):
    name = b'buy' if buy else b'sell'
    tail = 270 + len(name)
    data = _b58(encoded, tail + 133)
    # This fee-exempt variant requires matching native quote and token fields
    # in the Pump event, with no creator, protocol, cashback or buyback fee.
    if (data[:16] != PUMP_TRADE_EVENT or data[16:48] != b58decode32(mint)
            or _u64(data, 56) != amount or data[64] != int(buy)
            or data[65:97] != b58decode32(MAYHEM_SOL_VAULT)
            or data[266:270] != len(name).to_bytes(4, 'little') or data[270:tail] != name
            or data[tail] != 1 or data[tail+33:tail+37] != bytes(4)
            or data[tail+37:tail+69] not in (bytes(32), b58decode32(WSOL))
            or any(_u64(data, offset) for offset in (177, 225, tail+1, tail+9, tail+25, tail+117, tail+125))):
        return None
    lamports = _u64(data, 48)
    return lamports if lamports == _u64(data, tail + 69) and lamports > 0 else None


def _native_cash(meta, names, curve, lamports, buy):
    before, after = meta['preBalances'], meta['postBalances']
    fee = meta['fee']
    if (len(before) != len(names) or len(after) != len(names) or type(fee) is not int or fee < 0
            or any(type(value) is not int or value < 0 for values in (before, after) for value in values)):
        return False
    curve_change = lamports if buy else -lamports
    expected = {names[0]: -fee, curve: curve_change, MAYHEM_SOL_VAULT: -curve_change}
    return len(expected) == 3 and all(b - a == expected.get(k, 0) for k, a, b in zip(names, before, after))


def _prove_swap(outer, group, names, key_rows, meta, mint, state, curve, curve_ata, mayhem_ata, index):
    kind = _b58(outer['data'], 28)[:8]
    if kind not in (BUY, SELL):
        return None
    buy = kind == BUY
    if len(group) != (6 if buy else 5):
        return None
    pump, fee, transfer = group[:3]
    event, wrapper_event = group[-2:]
    if ([(ix.get('stackHeight'), _program_id(ix, names)) for ix in group]
            != ([(2, PUMP_PROGRAM), (3, PUMP_FEE), (3, TOKEN_2022_PROGRAM)]
                + ([(3, SYSTEM)] if buy else []) + [(3, PUMP_PROGRAM), (2, MAYHEM_PROGRAM)])
            or event.get('accounts') != [PUMP_EVENT_AUTHORITY]
            or wrapper_event.get('accounts') != [MAYHEM_EVENT_AUTHORITY]
            or _b58(fee['data'], 57)[:8] != bytes.fromhex('9aed8a5ca202a2bb')):
        return None
    args = _b58(pump['data'], 25 if buy else 24)
    parent, accounts = outer['accounts'], pump['accounts']
    bridge = BUY_BRIDGE if buy else SELL_BRIDGE
    # Indices 0..2 of the wrapper are its signer, global parameters and mint-specific state.
    if (args[:8] != kind or (buy and args[24] != 0)
            or len(parent) != len(bridge) + 3 or len(accounts) != (18 if buy else 16)
            or not key_rows[0]['signer'] or parent[:3] != [names[0], MAYHEM_GLOBAL, state]
            or [parent[i + 3] for i, child in enumerate(bridge) if child is None] != [MAYHEM_EVENT_AUTHORITY, MAYHEM_PROGRAM]
            or any(parent[i + 3] != accounts[child] for i, child in enumerate(bridge) if child is not None)
            or accounts[0] != PUMP_GLOBAL or accounts[2:8] != [mint, curve, curve_ata, mayhem_ata, MAYHEM_SOL_VAULT, SYSTEM]
            or accounts[8 if buy else 9] != TOKEN_2022_PROGRAM or accounts[10:12] != [PUMP_EVENT_AUTHORITY, PUMP_PROGRAM]
            or accounts[15 if buy else 13] != PUMP_FEE):
        return None
    amount, limit = _u64(args, 8), _u64(args, 16)
    lamports = _mayhem_event_lamports(event['data'], mint, amount, buy)
    if (not amount or lamports is None or (lamports > limit if buy else lamports < limit)
            or not _native_cash(meta, names, curve, lamports, buy)):
        return None
    if buy:
        pay = group[3]['parsed']
        info = pay['info']
        if (pay['type'] != 'transfer' or (info.get('source'), info.get('destination')) != (MAYHEM_SOL_VAULT, curve)
                or type(info.get('lamports')) is not int or info['lamports'] != lamports):
            return None
    token = transfer['parsed']
    source, dest, authority = (curve_ata, mayhem_ata, curve) if buy else (mayhem_ata, curve_ata, MAYHEM_SOL_VAULT)
    info, token_amount = token['info'], token['info']['tokenAmount']
    decimals = token_amount['decimals']
    if (token['type'] != 'transferChecked' or (info.get('source'), info.get('destination'), info.get('authority'), info.get('mint'))
            != (source, dest, authority, mint) or type(decimals) is not int or _amount(token_amount['amount']) != amount):
        return None
    before, after = (_balances(meta[k], names) for k in ('preTokenBalances', 'postTokenBalances'))
    for account, holder, delta in ((source, authority, -amount), (dest, MAYHEM_SOL_VAULT if buy else curve, amount)):
        identity = (mint, holder, TOKEN_2022_PROGRAM, decimals)
        if before[account][:4] != identity or after[account][:4] != identity or after[account][4] - before[account][4] != delta:
            return None
    resolution = MAYHEM_BUY if buy else MAYHEM_SELL
    return resolution, {'mint': mint, 'direction': 'BUY' if buy else 'SELL',
                        'token_amount_raw': str(amount), 'token_decimals': decimals,
                        'quote_asset': 'SOL', 'quote_amount_raw': str(lamports), 'quote_decimals': 9,
                        'quote_legs': [{'asset': 'SOL', 'raw_delta': str(-lamports if buy else lamports), 'decimals': 9}],
                        'instruction_evidence': {'program_id': PUMP_PROGRAM, 'parent_program_id': MAYHEM_PROGRAM,
                                                 'instruction': 'buy' if buy else 'sell', 'curve': curve,
                                                 'outer_index': index, 'token_transfer_inner_index': 2,
                                                 'trade_event_inner_index': len(group) - 2}}


def _instruction_discriminator(value):
    # create_v2 includes three variable-length Borsh strings. Validate the
    # discriminator here; the authenticated Mayhem init supplies mode proof.
    if not isinstance(value, str) or not 11 <= len(value) <= 1388:
        return None
    n = 0
    for ch in value:
        n = n * 58 + ALPHABET.index(ch)
    return (b'\0' * (len(value) - len(value.lstrip('1'))) + n.to_bytes((n.bit_length() + 7)//8, 'big'))[:8]


def _prove_initial_allocation(outer, groups, rows, names, key_rows, meta, mint, state, curve, curve_ata, mayhem_ata):
    signers = {key['pubkey'] for key in key_rows if key['signer']}
    tail = [SYSTEM, TOKEN_2022_PROGRAM, ASSOCIATED_TOKEN_PROGRAM, MAYHEM_PROGRAM, MAYHEM_GLOBAL,
            MAYHEM_SOL_VAULT, state, mayhem_ata, PUMP_EVENT_AUTHORITY, PUMP_PROGRAM]
    creates = [(i, ix['accounts'][5]) for i, ix in enumerate(outer)
               if _program_id(ix, names) == PUMP_PROGRAM and len(ix.get('accounts', ())) == 16
               and ix['accounts'][:5] == [mint, PUMP_MINT_AUTHORITY, curve, curve_ata, PUMP_GLOBAL]
               and ix['accounts'][5] in signers and ix['accounts'][6:] == tail
               and _instruction_discriminator(ix['data']) == CREATE_V2]
    if len(creates) != 1 or mint not in signers:
        return None
    index, creator = creates[0]
    expected_init = [creator, MAYHEM_GLOBAL, PUMP_MINT_AUTHORITY, MAYHEM_SOL_VAULT, mint, mayhem_ata,
                     state, SYSTEM, TOKEN_2022_PROGRAM, ASSOCIATED_TOKEN_PROGRAM]
    initializers = [ix for ix in groups[index] if _program_id(ix, names) == MAYHEM_PROGRAM
                    and ix.get('stackHeight') == 2 and ix.get('accounts') == expected_init
                    and _b58(ix['data'], 8) == MAYHEM_INIT]
    if len(initializers) != 1:
        return None
    mints = []
    for parent_index, ix in rows:
        if _program_id(ix, names) != TOKEN_2022_PROGRAM:
            continue
        parsed = ix.get('parsed', {})
        info = parsed.get('info', {})
        if mayhem_ata in (info.get('source'), info.get('destination')) or mayhem_ata in ix.get('accounts', ()):
            return None
        if info.get('account') != mayhem_ata:
            continue
        if parent_index == index and parsed['type'] in {'initializeImmutableOwner', 'initializeAccount3'}:
            continue
        if (parent_index != index or ix.get('stackHeight') != 2 or parsed['type'] != 'mintTo'
                or (info.get('mint'), info.get('mintAuthority')) != (mint, PUMP_MINT_AUTHORITY)):
            return None
        mints.append(_amount(info['amount']))
    before, after = (_balances(meta[k], names) for k in ('preTokenBalances', 'postTokenBalances'))
    balance = after[mayhem_ata]
    return (MAYHEM_MINT_ALLOCATION, None) if (mayhem_ata not in before and len(mints) == 1 and mints[0] > 0
            and balance[:3] == (mint, MAYHEM_SOL_VAULT, TOKEN_2022_PROGRAM) and balance[4] == mints[0]) else None


def resolve_mayhem_history(tx, names, instructions, mint):
    """Return one protocol-proven exchange or a cost-unknown genesis receipt."""
    message, meta = tx['transaction']['message'], tx['meta']
    if type(tx['slot']) is not int or tx['slot'] <= 0 or MAYHEM_SOL_VAULT not in names:
        return None
    groups = {group['index']: group['instructions'] for group in meta['innerInstructions']}
    if len(groups) != len(meta['innerInstructions']):
        return None
    outer, key_rows = message['instructions'], message['accountKeys']
    state = find_program_address([b'mayhem-state', b58decode32(mint)], MAYHEM_PROGRAM)[0]
    curve = pump_bonding_curve_address(mint)[0]
    curve_ata = canonical_token_account(curve, mint, TOKEN_2022_PROGRAM)
    mayhem_ata = canonical_token_account(MAYHEM_SOL_VAULT, mint, TOKEN_2022_PROGRAM)
    wrappers = [i for i, ix in enumerate(outer) if _program_id(ix, names) == MAYHEM_PROGRAM]
    if wrappers:
        if len(wrappers) != 1:
            return None
        index = wrappers[0]
        # A single value-bearing outer instruction prevents attributing unrelated
        # SOL activity to the nested trade when reconciling finalized balances.
        if any(_program_id(ix, names) != COMPUTE or groups.get(i) for i, ix in enumerate(outer) if i != index):
            return None
        return _prove_swap(outer[index], groups[index], names, key_rows, meta, mint, state, curve, curve_ata, mayhem_ata, index)
    return _prove_initial_allocation(outer, groups, instructions, names, key_rows, meta, mint, state, curve, curve_ata, mayhem_ata)
