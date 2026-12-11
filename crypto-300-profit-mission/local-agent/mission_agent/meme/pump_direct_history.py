"""Direct native-quote Pump legacy trades, with instruction-bound fees and whole-tx reconciliation."""

from collections import Counter
from hashlib import sha256

from ..frank.parser import WSOL
from ..signals.multi_buy_proof import COMPUTE, _b58, _balances, _check
from .historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
from .holder_ranks import LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM, b58decode32, valid_pubkey
from .launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
from .pump_mayhem_history import PUMP_EVENT_AUTHORITY, PUMP_FEE, PUMP_GLOBAL, PUMP_TRADE_EVENT, SELL, SYSTEM

# Pump legacy native SOL ABI. TradeEvent has two deployed trailing-field variants.
# https://github.com/pump-fun/pump-public-docs/blob/main/idl/pump.json
DIRECT_BUY = "PUMP_BOUND_DIRECT_NATIVE_BUY"
DIRECT_SELL = "PUMP_BOUND_DIRECT_NATIVE_SELL"
GET_FEES = bytes.fromhex("9aed8a5ca202a2bb")
EXACT_SOL_BUY = sha256(b'global:buy_exact_sol_in').digest()[:8]


def _decode_variant(encoded, size, alternate):
    try:
        return _b58(encoded, size)
    except ValueError:
        return _b58(encoded, alternate)


def _money_move(changes, source, destination, amount):
    _check(type(amount) is int and 0 <= amount < 2**64 and source != destination)
    changes[source] -= amount
    changes[destination] += amount


def _outside_cash(message, groups, swap_index, wallet_ata, mint, owner, program, cash):
    """Separate explicit outside transfers, transaction fee and canonical ATA funding from the fill."""
    for pos, ix in enumerate(message['instructions']):
        if pos == swap_index:
            continue
        children = groups.get(pos, [])
        if ix.get('programId') == COMPUTE and not children:
            continue
        parsed = ix['parsed']
        info = parsed['info']
        if ix['programId'] == SYSTEM and parsed['type'] == 'transfer' and not children:
            _money_move(cash, info['source'], info['destination'], info['lamports'])
            continue
        _check(ix['programId'] == ASSOCIATED_TOKEN_PROGRAM and parsed['type'] in ('create', 'createIdempotent')
               and (info['account'], info['mint'], info['wallet'], info['tokenProgram']) == (wallet_ata, mint, owner, program))
        for child in children:
            _check(child['stackHeight'] == 2)
            body = child['parsed']
            if child['programId'] == program:
                info_child = body['info']
                if body['type'] == 'getAccountDataSize':
                    _check(info_child['mint'] == mint)
                elif body['type'] == 'initializeImmutableOwner':
                    _check(info_child['account'] == wallet_ata)
                else:
                    _check(body['type'] == 'initializeAccount3' and info_child['account'] == wallet_ata
                           and info_child['mint'] == mint and info_child['owner'] == owner)
                continue
            move = body['info']
            _check(child['programId'] == SYSTEM and body['type'] == 'createAccount' and
                   (move['source'], move['newAccount'], move['owner']) == (info['source'], wallet_ata, program))
            _money_move(cash, move['source'], wallet_ata, move['lamports'])


def _event_amounts(encoded, name, owner, mint, fee_recipient, buy):
    tail = 270 + len(name)
    data = _decode_variant(encoded, tail + 125, tail + 133)
    _check(data[233] in (0, 1) and data[tail] in (0, 1) and data[:16] == PUMP_TRADE_EVENT and
           data[16:48] == b58decode32(mint) and data[64] == int(buy) and data[65:97] == b58decode32(owner)
           and data[137:169] == b58decode32(fee_recipient) and data[266:270] == len(name).to_bytes(4, 'little')
           and data[270:tail] == name and data[tail+33:tail+37] == bytes(4)
           and data[tail+37:tail+69] in (bytes(32), b58decode32(WSOL)))
    def u64(offset):
        return int.from_bytes(data[offset:offset+8], 'little')
    gross, protocol, creator, buyback = u64(48), u64(177), u64(225), u64(tail+25)
    _check(gross > 0 and buyback <= protocol and u64(tail+69) == gross
           and not any(u64(tail+o) for o in range(117, len(data)-tail, 8))
           and not (u64(tail+1) or u64(tail+9)))
    return u64(56), gross, protocol, creator, buyback


def prove_direct_trade(tx, owner, mint, *, include_sells):
    try:
        return _prove(tx, owner, mint, include_sells)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def _prove(tx, owner, mint, include_sells):
    _check(valid_pubkey(owner) and valid_pubkey(mint) and mint != WSOL
           and type(tx['slot']) is int and tx['slot'] > 0)
    message, meta = tx['transaction']['message'], tx['meta']
    names = [k['pubkey'] for k in message['accountKeys']]
    targets = [(i, x) for i, x in enumerate(message['instructions']) if x.get('programId') == PUMP_PROGRAM]
    if len(targets) != 1:
        return None
    idx, ix = targets[0]
    args = _decode_variant(ix['data'], 26, 24)
    if not args or args[:8] not in (EXACT_SOL_BUY, SELL):
        return None
    buy = args[:8] == EXACT_SOL_BUY
    if not buy and not include_sells:
        return None
    name = b'buy_exact_sol_in' if buy else b'sell'
    _check((buy and len(args) == 26 and args[24:] in (b'\x01\x00', b'\x01\x01'))
           or (not buy and len(args) == 24))
    accounts = ix['accounts']
    _check(len(accounts) in ((17, 18) if buy else (16,)) and len(set(names)) == len(names))
    curve = pump_bonding_curve_address(mint)[0]
    program = accounts[8 if buy else 9]
    _check(program in (LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM) and accounts[0] == PUMP_GLOBAL
           and accounts[2:4] == [mint, curve] and accounts[6:8] == [owner, SYSTEM]
           and accounts[10:12] == [PUMP_EVENT_AUTHORITY, PUMP_PROGRAM] and accounts[15 if buy else 13] == PUMP_FEE
           and message['accountKeys'][0]['signer'] is True and set(accounts).issubset(names)
           and any(k['pubkey'] == owner and k['signer'] is True for k in message['accountKeys']))
    vault, wallet_ata = accounts[4:6]
    _check(vault == canonical_token_account(curve, mint, program) and wallet_ata == canonical_token_account(owner,mint,program))
    groups = {g['index']: g['instructions'] for g in meta['innerInstructions']}
    _check(len(groups) == len(meta['innerInstructions']) and all(type(i) is int and 0<=i<len(message['instructions']) for i in groups))
    children = groups[idx]
    _check(len(children) >= 3 and children[0]['programId'] == PUMP_FEE and children[-1]['programId'] == PUMP_PROGRAM
           and children[0]['accounts'] == [accounts[14 if buy else 12], PUMP_PROGRAM]
           and _b58(children[0]['data'], 57)[:8] == GET_FEES
           and children[-1]['accounts'] == [PUMP_EVENT_AUTHORITY] and all(c['stackHeight'] == 2 for c in children))
    amount, gross, fees, creator_fee, buyback = _event_amounts(
        children[-1]['data'],name,owner,mint,accounts[1],buy)
    quote = gross+fees+creator_fee if buy else gross-fees-creator_fee
    first, second = (int.from_bytes(args[i:i+8], 'little') for i in (8,16))
    _check(quote > 0 and amount > 0 and ((quote == first and amount >= second) if buy else (amount == first and quote >= second)))
    token = children[1]
    source, dest, authority = (vault,wallet_ata,curve) if buy else (wallet_ata,vault,owner)
    info = token['parsed']['info']
    _check(token['programId'] == program and token['parsed']['type'] == 'transferChecked'
           and (info['source'],info['destination'],info['authority'],info['mint']) == (source,dest,authority,mint)
           and info['tokenAmount']['amount'] == str(amount))
    decimals = info['tokenAmount']['decimals']
    before, after = (_balances(meta[k],names) for k in ('preTokenBalances','postTokenBalances'))
    _check(type(decimals) is int and 0 <= decimals <= 255)
    for account, holder, delta in ((wallet_ata,owner,amount if buy else -amount),(vault,curve,-amount if buy else amount)):
        post = after[account]
        pre = before.get(account)
        _check(post[:4] == (mint,holder,program,decimals) and (pre is None or pre[:4] == post[:4])
               and (pre is not None or (buy and account==wallet_ata and meta['preBalances'][names.index(account)] == 0))
               and post[4]-(pre[4] if pre else 0) == delta)

    # An unrelated token movement cannot be part of a single direct fill.
    for account in before.keys() | after.keys():
        if account not in (wallet_ata, vault):
            _check(before.get(account) == after.get(account))

    cash = Counter()
    fee_dest, creator_dest, buyback_dest = accounts[1], accounts[9 if buy else 8], accounts[-1]
    _check(len({owner, curve, fee_dest, creator_dest, buyback_dest}) == 5)
    distribution = {fee_dest:fees-buyback, creator_dest:creator_fee, buyback_dest:buyback}
    if buy:
        expected = Counter({**distribution, curve:gross})
        paid = Counter()
        for c in children[2:-1]:
            move = c['parsed']['info']
            _check(c['programId'] == SYSTEM and c['parsed']['type'] == 'transfer' and move['source'] == owner)
            _money_move(cash, owner, move['destination'], move['lamports'])
            paid[move['destination']] += move['lamports']
        _check(paid == expected)
    else:
        _check(len(children) == 3)
        for dest, value in {owner:quote, **distribution}.items():
            _money_move(cash, curve, dest, value)
    _check(meta['err'] is None and type(meta['fee']) is int and meta['fee'] >= 0)
    cash[names[0]] -= meta['fee']
    _outside_cash(message,groups,idx,wallet_ata,mint,owner,program,cash)
    pre, post = meta['preBalances'], meta['postBalances']
    _check(set(cash).issubset(names) and len(names)==len(pre)==len(post) and
           all(type(x) is int and type(y) is int and min(x,y)>=0 and y-x==cash[k] for k,x,y in zip(names,pre,post)))
    return {'mint':mint,'direction':'BUY' if buy else 'SELL','token_amount_raw':str(amount),'token_decimals':decimals,
            'quote_asset':'SOL','quote_amount_raw':str(quote),'quote_decimals':9,
            'quote_legs':[{'asset':'SOL','raw_delta':str(-quote if buy else quote),'decimals':9}],
            'instruction_evidence':{'program_id':PUMP_PROGRAM,'instruction':name.decode(),'outer_index':idx,
                                    'curve':curve,'token_transfer_inner_index':1,'trade_event_inner_index':len(children)-1}}
