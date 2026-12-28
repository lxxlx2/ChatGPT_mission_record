"""CA account-history interpretations; never change the shared Frank classifier.

An absent wallet message account has no native balance/authority evidence. Token
Program ownership plus conserved inbound instructions can still prove a passive
receipt. A caller-selected Mint also disambiguates a strictly bound two-token
exchange, without assigning a USD value or an exact routed acquisition cost.
"""
from collections import defaultdict
import hashlib
import json

from ..frank.parser import _program_id, DEX_PROGRAMS, AUTH_FIELDS, WSOL
from ..signals.classifier import QUOTE_MINTS
from ..signals.multi_buy_proof import _b58, _balances
from .dbc_history_payment import PROGRAM as DBC_PROGRAM, prove_dbc_history_buy
from .historical_accounts import canonical_token_account
from .holder_ranks import LEGACY_TOKEN_PROGRAM, _b58 as encode_pubkey, b58decode32, find_program_address, valid_pubkey
from .launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
from .pump_direct_history import DIRECT_BUY, DIRECT_SELL, prove_direct_trade
from .pump_mayhem import MAYHEM_SOL_VAULT
from .pump_mayhem_history import resolve_mayhem_history
from .wallet_route_history import wallet_route

TOKEN_PROGRAMS = frozenset({'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA',
                            'TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'})
SYSTEM_PROGRAM = '11111111111111111111111111111111'
PUMP_NATIVE_BUYS = {
    hashlib.sha256(b'global:buy_v3').digest()[:8]: 'buy_v3',
    hashlib.sha256(b'global:buy_exact_quote_in_v3').digest()[:8]: 'buy_exact_quote_in_v3',
}
PUMP_SELL_V3 = hashlib.sha256(b'global:sell_v3').digest()[:8]
PUMP_TRADE_EVENT = bytes.fromhex('e445a52e51cb9a1d') + hashlib.sha256(b'event:TradeEvent').digest()[:8]
TOKEN_ACCOUNT_INITIALIZERS = {'initializeAccount', 'initializeAccount2', 'initializeAccount3'}


def _uint(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise ValueError('RAW_AMOUNT_INVALID')
    number = int(value)
    if number >= 2**64: raise ValueError('RAW_AMOUNT_INVALID')
    return number


def _instructions(tx):
    message = tx['transaction']['message']; keys = message['accountKeys']
    if not keys or any(not isinstance(k, dict) or not isinstance(k.get('pubkey'), str)
                       or type(k.get('signer')) is not bool for k in keys):
        raise ValueError('KEYS_INVALID')
    names = [k['pubkey'] for k in keys]
    if len(names) != len(set(names)): raise ValueError('KEYS_INVALID')
    outer = message['instructions']; inner = tx['meta']['innerInstructions']
    if not isinstance(outer, list) or not isinstance(inner, list): raise ValueError('INSTRUCTIONS_INVALID')
    rows = [(i, ix) for i, ix in enumerate(outer)]
    for group in inner:
        i = group['index']
        if type(i) is not int or not 0 <= i < len(outer): raise ValueError('INSTRUCTIONS_INVALID')
        rows.extend((i, ix) for ix in group['instructions'])
    return names, rows


def _passive_owner_receipt(tx, owner, target):
    names, instructions = _instructions(tx); meta = tx['meta']
    version=tx.get('version','legacy')
    if owner in names or meta['err'] is not None or isinstance(version,bool) or version not in ('legacy', 0, 1): return False
    if type(meta.get('fee')) is not int or meta['fee'] < 0: return False
    if any(not isinstance(meta.get(k), list) or len(meta[k]) != len(names)
           or any(type(v) is not int or v < 0 for v in meta[k]) for k in ('preBalances', 'postBalances')): return False
    before, after = {}, {}
    for source, dest in ((meta['preTokenBalances'], before), (meta['postTokenBalances'], after)):
        if not isinstance(source, list): return False
        for row in source:
            i = row['accountIndex']; d = row['uiTokenAmount']['decimals']
            if type(i) is not int or not 0 <= i < len(names) or i in dest: return False
            if type(d) is not int or not 0 <= d <= 255: return False
            dest[i] = (row['owner'], row['mint'], d, _uint(row['uiTokenAmount']['amount']))
    owned = {}; expected = {}
    for i in before.keys() | after.keys():
        pre, post = before.get(i), after.get(i)
        if pre and post and pre[:3] != post[:3]: return False
        identity = post or pre
        if identity[0] != owner: continue
        delta = (post[3] if post else 0) - (pre[3] if pre else 0)
        if delta < 0 or (delta and identity[1] != target): return False
        owned[names[i]] = identity; expected[names[i]] = delta
    if not any(expected.values()): return False
    observed = defaultdict(int)
    for _, ix in instructions:
        program = _program_id(ix, names); parsed = ix.get('parsed')
        if not isinstance(parsed, dict): continue
        info = parsed.get('info')
        if not isinstance(info, dict): return False
        # Owner absence is not authority evidence, including parsed third-party
        # fields claiming that absent key. Do not promote such a payload.
        if any(info.get(field) == owner for field in AUTH_FIELDS): return False
        if program not in TOKEN_PROGRAMS or parsed.get('type') not in {'transfer', 'transferChecked'}: continue
        src, dst = info.get('source'), info.get('destination')
        if src in owned and dst not in owned: return False
        if dst not in owned or src in owned: continue
        if src not in names or info.get('authority', info.get('multisigAuthority')) not in names: return False
        identity = owned[dst]
        if parsed['type'] == 'transferChecked':
            amount = info['tokenAmount']
            if info.get('mint') != identity[1] or amount['decimals'] != identity[2]: return False
            raw = _uint(amount['amount'])
        else:
            raw = _uint(info['amount'])
            source_identity = next((v for i, v in {**before, **after}.items() if names[i] == src), None)
            if source_identity is None or source_identity[1:3] != identity[1:3]: return False
        observed[dst] += raw
    return all(observed[address] == delta for address, delta in expected.items())


def _seeded_receipt_initializer(outer_before, buyer, mint, program, destination, received_lamports, names):
    """Prove the setup of a new non-associated token account before the buy."""
    creation = None
    initializer = None
    for ix in outer_before:
        parsed = ix.get('parsed')
        if not isinstance(parsed, dict) or not isinstance(parsed.get('info'), dict):
            continue
        info, kind = parsed['info'], parsed.get('type')
        invoked = _program_id(ix, names)
        if invoked == SYSTEM_PROGRAM and info.get('newAccount') == destination:
            if creation is not None or initializer is not None or kind != 'createAccountWithSeed':
                return None
            creation = info
        elif invoked in TOKEN_PROGRAMS and info.get('account') == destination and kind in TOKEN_ACCOUNT_INITIALIZERS:
            if creation is None or initializer is not None or invoked != program:
                return None
            if (info.get('owner'), info.get('mint')) != (buyer, mint):
                return None
            initializer = ix
    if creation is None or initializer is None:
        return None
    lamports, seed = creation.get('lamports'), creation.get('seed')
    if ((creation.get('source'), creation.get('base'), creation.get('owner')) != (buyer, buyer, program)
            or type(lamports) is not int or type(received_lamports) is not int
            or not 0 < lamports < 2**64 or received_lamports != lamports or not isinstance(seed, str)):
        return None
    seed_bytes = seed.encode('utf-8')
    if len(seed_bytes) > 32:
        return None
    # System Program create_with_seed hashes the base, seed and owning program.
    derived = hashlib.sha256(b58decode32(buyer) + seed_bytes + b58decode32(program)).digest()
    return initializer if encode_pubkey(derived) == destination else None


def _pump_native_leg(ix, accounts, children, names, signers, mint, curve, meta):
    if len(accounts) != 17 or not isinstance(children, list):
        return None
    try:
        data = _b58(ix['data'], 24)
    except ValueError:
        data = _b58(ix['data'], 25)
        # The observed BuyV3 encoding appends zero after its two u64 arguments.
        if data[-1] != 0 or PUMP_NATIVE_BUYS.get(data[:8]) != 'buy_v3':
            return None
    action = PUMP_NATIVE_BUYS.get(data[:8])
    if not action or accounts[1:3] != [mint, WSOL] or accounts[4:6] != [LEGACY_TOKEN_PROGRAM, curve]:
        return None
    program, vault, buyer, destination = accounts[3], accounts[6], accounts[8], accounts[9]
    if (buyer not in signers or not valid_pubkey(buyer)
            or accounts[14] != SYSTEM_PROGRAM or accounts[16] != PUMP_PROGRAM
            or vault != canonical_token_account(curve, mint, program)
            or vault not in names or destination not in names or vault == destination):
        return None

    payments, receipts = [], []
    accumulator_created = False
    previous_height = 1
    for offset, child in enumerate(children):
        height = child.get('stackHeight')
        if type(height) is not int or not 2 <= height <= previous_height + 1:
            return None
        previous_height = height
        invoked = _program_id(child, names)
        if invoked not in TOKEN_PROGRAMS and invoked != SYSTEM_PROGRAM:
            continue
        parsed = child.get('parsed')
        if not isinstance(parsed, dict) or not isinstance(parsed.get('info'), dict):
            return None
        info = parsed['info']
        if invoked in TOKEN_PROGRAMS:
            if info.get('source') != vault and info.get('destination') != destination:
                continue
            if (invoked != program or height != 2 or parsed['type'] != 'transferChecked'
                    or (info.get('source'), info.get('destination'), info.get('authority'), info.get('mint'))
                    != (vault, destination, curve, mint)):
                return None
            amount = _uint(info['tokenAmount']['amount'])
            decimals = info['tokenAmount']['decimals']
            if not amount or type(decimals) is not int or not 0 <= decimals <= 255:
                return None
            receipts.append((offset, amount, decimals))
            continue
        if info.get('source') != buyer and info.get('destination') != curve:
            continue
        if parsed['type'] == 'createAccount' and info.get('source') == buyer and height == 2 and not accumulator_created:
            accumulator = find_program_address([b'user_volume_accumulator', b58decode32(buyer)], PUMP_PROGRAM)[0]
            if info.get('newAccount') != accumulator or accumulator != accounts[11] or info.get('owner') != PUMP_PROGRAM:
                return None
            account_index = names.index(accumulator)
            rent = info.get('lamports')
            if (type(rent) is not int or not 0 < rent < 2**64
                    or meta['preBalances'][account_index] != 0 or meta['postBalances'][account_index] != rent):
                return None
            accumulator_created = True
            continue
        lamports = info.get('lamports')
        if (height != 2 or parsed['type'] != 'transfer' or info.get('source') != buyer or info.get('destination') != curve
                or type(lamports) is not int or not 0 < lamports < 2**64):
            return None
        payments.append((offset, lamports))
    if len(payments) != 1 or len(receipts) != 1:
        return None
    payment_index, lamports = payments[0]
    transfer_index, amount, decimals = receipts[0]
    first, second = int.from_bytes(data[8:16], 'little'), int.from_bytes(data[16:24], 'little')
    if action == 'buy_v3' and (first != amount or lamports > second):
        return None
    if action == 'buy_exact_quote_in_v3' and (first != lamports or amount < second):
        return None
    return buyer, destination, program, vault, amount, decimals, lamports, action, transfer_index, payment_index


def _pump_native_buy(tx, owner, mint, evidence):
    """Bind one selected wallet's payment and reconcile the shared curve vault."""
    if not valid_pubkey(owner) or not valid_pubkey(mint) or mint == WSOL or type(tx['slot']) is not int or tx['slot'] <= 0:
        return None
    curve, _ = pump_bonding_curve_address(mint)
    names, instructions = _instructions(tx)
    message, meta = tx['transaction']['message'], tx['meta']
    signers = {key['pubkey'] for key in message['accountKeys'] if key['signer'] is True}
    if owner not in signers:
        return None
    groups = {group['index']: group['instructions'] for group in meta['innerInstructions']}
    if len(groups) != len(meta['innerInstructions']) or any(not isinstance(ix, dict) for _, ix in instructions):
        return None

    before = _balances(meta['preTokenBalances'], names)
    after = _balances(meta['postTokenBalances'], names)
    expected_vault_deltas = defaultdict(int)
    payments = {}
    bound_token_instructions = set()
    nonassociated_destinations = set()
    for index, ix in instructions:
        if _program_id(ix, names) != PUMP_PROGRAM:
            continue
        accounts = ix.get('accounts')
        if not isinstance(accounts, list):
            return None
        if mint not in accounts and curve not in accounts:
            continue
        if ix is not message['instructions'][index]:
            return None
        leg = _pump_native_leg(ix, accounts, groups.get(index), names, signers, mint, curve, meta)
        if leg is None:
            return None
        buyer, destination, program, vault, amount, decimals, lamports, action, transfer_index, payment_index = leg
        if buyer in payments:
            return None
        identity = (mint, buyer, program, decimals)
        post = after[destination]
        pre = before.get(destination)
        if post[:4] != identity or (pre is not None and pre[:4] != identity):
            return None
        destination_index = names.index(destination)
        if pre is None:
            pre_lamports = meta['preBalances'][destination_index]
            if type(pre_lamports) is not int or pre_lamports != 0:
                return None
        if post[4] - (pre[4] if pre is not None else 0) != amount:
            return None
        if destination != canonical_token_account(buyer, mint, program):
            if pre is None:
                initializer = _seeded_receipt_initializer(
                    message['instructions'][:index], buyer, mint, program, destination,
                    meta['postBalances'][destination_index], names,
                )
                if initializer is None:
                    return None
                bound_token_instructions.add(id(initializer))
            nonassociated_destinations.add(destination)
        expected_vault_deltas[(vault, program, decimals)] -= amount
        bound_token_instructions.add(id(groups[index][transfer_index]))
        payments[buyer] = {'mint': mint, 'direction': 'BUY', 'token_amount_raw': str(amount), 'token_decimals': decimals,
                           'quote_asset': 'SOL', 'quote_amount_raw': str(lamports), 'quote_decimals': 9,
                           'quote_legs': [{'asset': 'SOL', 'raw_delta': str(-lamports), 'decimals': 9}],
                           'instruction_evidence': {'program_id': PUMP_PROGRAM, 'instruction': action,
                                                    'curve': curve, 'outer_index': index,
                                                    'token_transfer_inner_index': transfer_index,
                                                    'payment_inner_index': payment_index}}

    trade = payments.get(owner)
    if trade is None or len(expected_vault_deltas) != 1:
        return None
    (vault, program, decimals), expected_delta = next(iter(expected_vault_deltas.items()))
    identity = (mint, curve, program, decimals)
    if before[vault][:4] != identity or after[vault][:4] != identity or after[vault][4] - before[vault][4] != expected_delta:
        return None
    protected_accounts = {vault} | nonassociated_destinations
    for _, ix in instructions:
        if id(ix) in bound_token_instructions or _program_id(ix, names) not in TOKEN_PROGRAMS:
            continue
        parsed = ix.get('parsed')
        if not isinstance(parsed, dict) or not isinstance(parsed.get('info'), dict):
            if protected_accounts.intersection(ix.get('accounts') or ()):
                return None
            continue
        info = parsed['info']
        if protected_accounts.intersection(info.get(key) for key in ('source', 'destination', 'account')):
            return None
    ref = trade['instruction_evidence']
    flows = [flow for flow in evidence['wallet_token_transfer_flows'] if
             flow['mint'] == mint or flow['outer_index'] == ref['outer_index']]
    if (len(flows) != 1 or flows[0]['outer_index'] != ref['outer_index']
            or flows[0]['inner_index'] != ref['token_transfer_inner_index'] or flows[0]['direction'] != 'IN'):
        return None
    return trade


def _pump_sell_proceeds(encoded, mint, owner, amount, minimum):
    # Pump TradeEvent IDL: the deployed event used "sell" where the current
    # v3 documentation says "sell_v3". Both have the same Borsh field layout.
    # https://github.com/pump-fun/pump-public-docs/blob/main/idl/pump.json
    try:
        data = _b58(encoded, 407)
    except ValueError:
        data = _b58(encoded, 410)
    name_size = int.from_bytes(data[266:270], 'little')
    tail = 270 + name_size
    u64 = lambda offset: int.from_bytes(data[offset:offset+8], 'little')
    if (data[:16] != PUMP_TRADE_EVENT or data[16:48] != b58decode32(mint)
            or u64(56) != amount or data[64] != 0 or data[65:97] != b58decode32(owner)
            or data[137:169] != bytes(32) or data[233] not in (0, 1)
            or (name_size, data[270:tail]) not in ((4, b'sell'), (7, b'sell_v3'))
            or len(data) != tail + 133 or data[tail] not in (0, 1)
            or any(u64(tail + offset) for offset in (1, 9, 117, 125))
            or data[tail+33:tail+37] != bytes(4)
            or data[tail+37:tail+69] not in (bytes(32), b58decode32(WSOL))):
        return None
    gross, fee, creator_fee, buyback_fee = u64(48), u64(177), u64(225), u64(tail+25)
    proceeds = gross - fee - creator_fee
    if u64(tail + 69) != gross or buyback_fee > fee or proceeds <= 0 or proceeds < minimum:
        return None
    return proceeds


def _pump_native_sell(tx, owner, mint, evidence):
    """Bind the exact sold quantity and quote to one direct Pump SellV3."""
    if not valid_pubkey(owner) or not valid_pubkey(mint) or mint == WSOL or type(tx['slot']) is not int or tx['slot'] <= 0:
        return None
    curve, _ = pump_bonding_curve_address(mint)
    names, instructions = _instructions(tx)
    message, meta = tx['transaction']['message'], tx['meta']
    signers = {key['pubkey'] for key in message['accountKeys'] if key['signer'] is True}
    if owner not in signers or any(not isinstance(ix, dict) for _, ix in instructions):
        return None
    matching = [(index, ix) for index, ix in instructions if _program_id(ix, names) == PUMP_PROGRAM
                and (mint in (ix.get('accounts') or []) or curve in (ix.get('accounts') or []))]
    if len(matching) != 1:
        return None
    index, ix = matching[0]
    accounts = ix.get('accounts')
    if ix is not message['instructions'][index] or not isinstance(accounts, list):
        return None
    try:
        data = _b58(ix.get('data'), 24)
    except ValueError:
        return None
    if data[:8] != PUMP_SELL_V3:
        return None
    jito_marker = (len(accounts) == 18 and valid_pubkey(accounts[17]) and accounts[17].startswith('jitodontfront')
                   and accounts[17] in names and accounts[17] not in signers)
    if ((len(accounts) != 17 and not jito_marker) or accounts[1:3] != [mint, WSOL]
            or accounts[3] not in TOKEN_PROGRAMS or accounts[4:6] != [LEGACY_TOKEN_PROGRAM, curve]
            or accounts[8] != owner or accounts[14] != SYSTEM_PROGRAM or accounts[16] != PUMP_PROGRAM):
        return None
    program, vault, source, event_authority = (accounts[i] for i in (3, 6, 9, 15))
    if (vault != canonical_token_account(curve, mint, program) or not valid_pubkey(source)
            or source in {vault, owner, mint, curve} or event_authority != find_program_address([b'__event_authority'], PUMP_PROGRAM)[0]):
        return None
    amount, minimum = int.from_bytes(data[8:16], 'little'), int.from_bytes(data[16:24], 'little')
    group = [row['instructions'] for row in meta['innerInstructions'] if row['index'] == index]
    if not amount or len(group) != 1 or len(group[0]) != 2:
        return None
    transfer, event = group[0]
    if (_program_id(transfer, names) != program or transfer.get('stackHeight') != 2
            or _program_id(event, names) != PUMP_PROGRAM or event.get('stackHeight') != 2
            or event.get('accounts') != [event_authority]):
        return None
    parsed = transfer['parsed']; info = parsed['info']; quantity = info['tokenAmount']
    decimals = quantity['decimals']
    if (parsed['type'] != 'transferChecked' or (info.get('source'), info.get('destination'), info.get('authority'), info.get('mint'))
            != (source, vault, owner, mint) or type(decimals) is not int or not 0 <= decimals <= 255
            or _uint(quantity['amount']) != amount):
        return None
    before, after = (_balances(meta[key], names) for key in ('preTokenBalances', 'postTokenBalances'))
    for account, holder, delta in ((source, owner, -amount), (vault, curve, amount)):
        pre, post = before[account], after[account]
        if pre[:4] != (mint, holder, program, decimals) or post[:4] != pre[:4] or post[4] - pre[4] != delta:
            return None
    flows = [flow for flow in evidence['wallet_token_transfer_flows']
             if flow['mint'] == mint or flow['outer_index'] == index]
    if (len(flows) != 1 or (flows[0]['outer_index'], flows[0]['inner_index'], flows[0]['direction']) != (index, 0, 'OUT')):
        return None
    proceeds = _pump_sell_proceeds(event['data'], mint, owner, amount, minimum)
    if proceeds is None:
        return None
    return {'mint': mint, 'direction': 'SELL', 'token_amount_raw': str(amount), 'token_decimals': decimals,
            'quote_asset': 'SOL', 'quote_amount_raw': str(proceeds), 'quote_decimals': 9,
            'quote_legs': [{'asset': 'SOL', 'raw_delta': str(proceeds), 'decimals': 9}],
            'instruction_evidence': {'program_id': PUMP_PROGRAM, 'instruction': 'sell_v3', 'curve': curve,
                                     'outer_index': index, 'token_transfer_inner_index': 0, 'proceeds_event_inner_index': 1}}


def resolve_history_classification(result, signature, tx, owner, target, *, include_native_sells=True,
                                   include_program_wallets=True):
    """Refine only a proved CA account-history context; default results stay intact."""
    classification = result.get('classification')
    if include_program_wallets and include_native_sells and classification in {'UNKNOWN_NEEDS_REVIEW', 'ACTIVE_TRADE'}:
        routed = wallet_route(tx, result, owner, target, signature)
        if routed:
            resolution, trade = routed
            if trade is None:
                return {**result, 'classification': 'UNKNOWN_NEEDS_REVIEW', 'classification_reason': resolution,
                        'history_resolution': resolution, 'trade': None}
            return {**result, 'classification': 'ACTIVE_TRADE', 'classification_reason': resolution,
                    'history_resolution': resolution, 'trade': trade}
    mayhem = include_program_wallets and owner == MAYHEM_SOL_VAULT and classification in {
        'UNKNOWN_NEEDS_REVIEW', 'PASSIVE_TRANSFER',
    }
    if classification != 'UNKNOWN_NEEDS_REVIEW' and not mayhem: return result
    try:
        if tx['transaction']['signatures'][0] != signature or tx['meta']['err'] is not None: return result
        if mayhem:
            names, instructions = _instructions(tx)
            proved = resolve_mayhem_history(tx, names, instructions, target)
            if proved is not None:
                resolution, trade = proved
                refined = {**result, 'classification': 'ACTIVE_TRADE' if trade else 'PASSIVE_TRANSFER',
                           'classification_reason': resolution, 'history_resolution': resolution}
                if trade is not None:
                    refined['trade'] = trade
                return refined
        if classification != 'UNKNOWN_NEEDS_REVIEW': return result
        reason = result.get('classification_reason')
        details = result.get('classification_details') or {}
        if details.get('chain_metadata_reason') == 'WALLET_NOT_REFERENCED' and _passive_owner_receipt(tx, owner, target):
            return {**result, 'classification': 'PASSIVE_TRANSFER',
                    'classification_reason': 'TOKEN_OWNER_CONSERVED_PASSIVE_INBOUND',
                    'classification_details': {'scope': 'TOKEN_OWNER_ACCOUNT_ONLY', 'native_balance': 'UNAVAILABLE',
                                               'authority': 'NOT_ESTABLISHED', 'market_buy': False},
                    'history_resolution': 'PASSIVE_TOKEN_OWNER_RECEIPT'}
        e = result.get('evidence') or {}
        programs = e.get('program_ids') or []
        if (reason == 'INSUFFICIENT_MARKET_EXCHANGE_EVIDENCE' and e.get('wallet_is_signer') is True
                and (PUMP_PROGRAM in programs or DBC_PROGRAM in programs)):
            raw_sha = hashlib.sha256(json.dumps(tx, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
            if e.get('signature') != signature or e.get('wallet') != owner or e.get('raw_transaction_sha256') != raw_sha:
                return result
            if DBC_PROGRAM in programs:
                trade = prove_dbc_history_buy(signature, tx, owner, target)
                resolution = 'METEORA_DBC_BOUND_BUY'
            else:
                trade = prove_direct_trade(tx, owner, target, include_sells=include_native_sells)
                if trade is not None:
                    resolution = DIRECT_BUY if trade['direction'] == 'BUY' else DIRECT_SELL
                else:
                    trade = _pump_native_sell(tx, owner, target, e) if include_native_sells else None
                    resolution = 'PUMP_V3_BOUND_NATIVE_SELL'
                if trade is None:
                    trade = _pump_native_buy(tx, owner, target, e)
                    resolution = 'PUMP_V3_BOUND_NATIVE_BUY'
            if trade is not None:
                return {**result, 'classification': 'ACTIVE_TRADE', 'classification_reason': resolution,
                        'history_resolution': resolution, 'trade': trade}
        changed = details.get('changed_assets') or []
        if reason != 'AMBIGUOUS_USER_EXCHANGE_ASSETS' or len(changed) != 2: return result
        if e.get('wallet_is_signer') is not True or e.get('mechanical_classification') != 'ACTIVE_SWAP_LIKE': return result
        raw_sha=hashlib.sha256(json.dumps(tx,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        if e.get('signature')!=signature or e.get('wallet')!=owner or e.get('raw_transaction_sha256')!=raw_sha: return result
        values = {x['mint']: (int(x['delta']), x['decimals']) for x in changed}
        if len(values) != 2 or target not in values or set(values) & QUOTE_MINTS: return result
        if any(type(d) is not int or not 0<=d<=255 or abs(delta)>=2**64 for delta,d in values.values()): return result
        quote = next(m for m in values if m != target)
        if values[target][0] * values[quote][0] >= 0: return result
        names, instructions = _instructions(tx)
        market_groups = {i for i, ix in instructions if _program_id(ix, names) in DEX_PROGRAMS}
        groups = []; flows = e.get('wallet_token_transfer_flows') or []
        for mint, (delta, _) in values.items():
            legs = [f for f in flows if f.get('mint') == mint]
            if any(f.get('direction') not in {'IN','OUT'} for f in legs): return result
            net = sum(_uint(f['raw_amount']) * (1 if f['direction'] == 'IN' else -1) for f in legs)
            if net != delta: return result
            groups.append((delta,legs))
        # A recognized swap somewhere else in the transaction cannot bind this
        # pair. With one market-bearing outer group, its verified swap evidence
        # and both conserved wallet legs share the same atomic route context.
        if len(market_groups) != 1: return result
        for delta,legs in groups:
            # All incoming units must come through this market context, not an
            # unrelated airdrop. Additional outgoing units may be fees or other
            # transfers: preserve them in the observed net pair and explicitly
            # withhold exact trade cost/USDC amount rather than dropping them.
            if any(f['direction']=='IN' and f['outer_index'] not in market_groups for f in legs): return result
            direction='IN' if delta>0 else 'OUT'
            if not any(f['direction']==direction and f['outer_index'] in market_groups for f in legs): return result
        delta, decimals = values[target]; quote_delta, quote_decimals = values[quote]
        return {**result, 'classification': 'ACTIVE_TRADE',
                'classification_reason': 'TARGET_MINT_BOUND_TWO_TOKEN_EXCHANGE',
                'history_resolution': 'TARGET_MINT_TWO_TOKEN_EXCHANGE',
                'trade': {'mint': target, 'direction': 'BUY' if delta > 0 else 'SELL',
                          'token_amount_raw': str(abs(delta)), 'token_decimals': decimals,
                          'quote_asset': quote, 'quote_amount_raw': str(abs(quote_delta)), 'quote_decimals': quote_decimals,
                          'amount_predicate': 'UNDETERMINED', 'amount_predicate_reason': 'NON_STANDARD_TOKEN_PAIR',
                          'route_amount_semantics': 'NET_WALLET_PAIR_NOT_EXACT_FINAL_TARGET_COST'}}
    except (KeyError, TypeError, ValueError, IndexError):
        return result


def resolution_record(result, signature, tx, owner, target):
    return {'owner': owner, 'signature': signature, 'mint': target,
            'classification': result['classification'], 'reason': result['history_resolution'],
            'raw_transaction_sha256': hashlib.sha256(json.dumps(tx, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()}
