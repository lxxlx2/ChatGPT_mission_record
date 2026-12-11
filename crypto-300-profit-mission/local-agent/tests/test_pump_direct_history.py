"""Selected-wallet attribution for a native Pump fill with split fees and external transfers."""
from collections import Counter
from copy import deepcopy

import pytest

from mission_agent.frank.parser import WSOL
from mission_agent.meme.historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
from mission_agent.meme.holder_ranks import TOKEN_2022_PROGRAM, _b58, b58decode32
from mission_agent.meme.launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
from mission_agent.meme.pump_direct_history import EXACT_SOL_BUY, GET_FEES, prove_direct_trade
from mission_agent.meme.pump_mayhem_history import PUMP_EVENT_AUTHORITY, PUMP_FEE, PUMP_GLOBAL, PUMP_TRADE_EVENT, SELL, SYSTEM
from mission_agent.meme.wallet_trade_replay import _observed
from test_ca_pump_mayhem_history import _parsed_instruction, _raw_instruction, address

MINT, OWNER, SPONSOR, RECIPIENT, CREATOR, BUYBACK = (address(i) for i in range(101, 107))
CURVE = pump_bonding_curve_address(MINT)[0]
VAULT, ATA = (canonical_token_account(owner, MINT, TOKEN_2022_PROGRAM) for owner in (CURVE, OWNER))
SIGNATURE = _b58(bytes([27]) * 64)


def event_bytes(buy, *, quote=830, token=201, fee=19, creator=6, buyback=8, extra=0):
    name = b'buy_exact_sol_in' if buy else b'sell'
    tail = 270 + len(name)
    raw = bytearray(tail + 125 + extra)
    raw[:16] = PUMP_TRADE_EVENT
    raw[16:48] = b58decode32(MINT)
    raw[64] = int(buy)
    raw[65:97] = b58decode32(OWNER)
    raw[137:169] = b58decode32(RECIPIENT)
    raw[266:270] = len(name).to_bytes(4, 'little')
    raw[270:tail] = name
    for index, value in ((48, quote), (56, token), (177, fee), (225, creator), (tail + 25, buyback), (tail + 69, quote)):
        raw[index:index+8] = value.to_bytes(8, 'little')
    return bytes(raw)


def direct_tx(buy, *, create=False):
    program = TOKEN_2022_PROGRAM
    accounts = [PUMP_GLOBAL, RECIPIENT, MINT, CURVE, VAULT, ATA, OWNER, SYSTEM]
    accounts += [program, CREATOR] if buy else [CREATOR, program]
    accounts += [PUMP_EVENT_AUTHORITY, PUMP_PROGRAM]
    if buy:
        accounts += [address(107), address(108)]
    accounts += [address(109), PUMP_FEE, address(110), BUYBACK]
    args = (EXACT_SOL_BUY if buy else SELL) + (855 if buy else 201).to_bytes(8, 'little')
    args += (190 if buy else 730).to_bytes(8, 'little') + (b'\1\0' if buy else b'')
    source, target, authority = (VAULT, ATA, CURVE) if buy else (ATA, VAULT, OWNER)

    outer = []
    groups = []
    if create:
        outer.append(_parsed_instruction(ASSOCIATED_TOKEN_PROGRAM, 1, 'create', account=ATA, mint=MINT,
                                         source=OWNER, tokenProgram=program, wallet=OWNER))
        groups.append({'index': 0, 'instructions': [
            _parsed_instruction(SYSTEM, 2, 'createAccount', newAccount=ATA, owner=program, source=OWNER, lamports=31),
            _parsed_instruction(program, 2, 'initializeAccount3', account=ATA, mint=MINT, owner=OWNER)]})
    swap_at = len(outer)
    outer.append(_raw_instruction(PUMP_PROGRAM, 1, accounts, args))
    outer.append(_parsed_instruction(SYSTEM, 1, 'transfer', source=SPONSOR, destination=OWNER, lamports=13))
    children = [
        _raw_instruction(PUMP_FEE, 2, [address(109), PUMP_PROGRAM], GET_FEES + bytes(49)),
        _parsed_instruction(program, 2, 'transferChecked', source=source, destination=target,
                            mint=MINT, authority=authority, tokenAmount={'amount': '201', 'decimals': 6}),
    ]
    if buy:
        children.extend(_parsed_instruction(SYSTEM, 2, 'transfer', source=OWNER, destination=dest, lamports=n)
                        for dest, n in ((CREATOR, 6), (CURVE, 830), (RECIPIENT, 11), (BUYBACK, 8)))
    children.append(_raw_instruction(PUMP_PROGRAM, 2, [PUMP_EVENT_AUTHORITY], event_bytes(buy, extra=8 if buy else 0)))
    groups.append({'index': swap_at, 'instructions': children})

    names = list(dict.fromkeys([SPONSOR, *accounts, ASSOCIATED_TOKEN_PROGRAM]))
    cash = Counter({RECIPIENT: 11, CREATOR: 6, BUYBACK: 8, CURVE: 830 if buy else -830,
                    OWNER: (-855 if buy else 805) + 13, SPONSOR: -21})
    if create:
        cash.update({OWNER: -31, ATA: 31})
    pre = [0 if address == ATA and create else 2000 for address in names]
    def token_rows(wallet_quantity, vault_quantity):
        return [{'accountIndex': names.index(address), 'mint': MINT, 'owner': owner, 'programId': program,
                 'uiTokenAmount': {'amount': str(quantity), 'decimals': 6}}
                for address, owner, quantity in ((ATA, OWNER, wallet_quantity), (VAULT, CURVE, vault_quantity))
                if quantity is not None]
    return {'slot': 115, 'blockTime': 1700000115, 'version': 'legacy',
            'transaction': {'signatures': [SIGNATURE], 'message': {'instructions': outer, 'accountKeys': [
                {'pubkey': key, 'signer': key in (SPONSOR, OWNER)} for key in names]}},
            'meta': {'err': None, 'fee': 8, 'innerInstructions': groups, 'logMessages': [],
                     'preBalances': pre, 'postBalances': [n + cash[key] for key, n in zip(names, pre)],
                     'preTokenBalances': token_rows(None if create else 300, 1000),
                     'postTokenBalances': token_rows((0 if create else 300) + (201 if buy else -201),
                                                     1000 + (-201 if buy else 201))}}


@pytest.mark.parametrize('buy,create,expected', [(True, True, 855), (True, False, 855), (False, False, 805)])
def test_wallet_replay_reconciles_fill_separately_from_external_cash(buy, create, expected):
    tx = direct_tx(buy, create=create)
    # The fee is paid by a sponsor who also sends SOL to the trader.
    # The new-account buy separately debits the trader's rent.
    got = _observed(tx, SIGNATURE, MINT, OWNER, 6)
    assert got == dict(side='BUY' if buy else 'SELL', token_raw='201', quote_mint=WSOL,
                       quote_raw=str(expected), quote_decimals=9, unresolved=False)
    if not buy:
        assert prove_direct_trade(tx, OWNER, MINT, include_sells=False) is None


@pytest.mark.parametrize('fault', ['wrong_trader', 'unbound_token', 'invalid_fee_program_call', 'wrong_quote',
                                  'excess_buyback', 'extra_fee', 'ambiguous_groups', 'missing_cash',
                                  'unattributed_credit', 'unknown_event', 'competing_swap', 'wrong_ata_rent'])
def test_conflicting_evidence_does_not_assign_a_fill(fault):
    tx = direct_tx(True, create=True)
    msg, meta = tx['transaction']['message'], tx['meta']
    swap = msg['instructions'][1]
    group = meta['innerInstructions'][1]['instructions']
    if fault == 'wrong_trader':
        swap['accounts'][6] = SPONSOR
    elif fault == 'unbound_token':
        group[1]['parsed']['info']['destination'] = VAULT
    elif fault == 'invalid_fee_program_call':
        group[0]['data'] = _b58(bytes(57))
    elif fault == 'wrong_quote':
        group[-1]['data'] = _b58(event_bytes(True, quote=825))
    elif fault == 'excess_buyback':
        group[-1]['data'] = _b58(event_bytes(True, buyback=30))
    elif fault == 'extra_fee':
        group[2]['parsed']['info']['lamports'] += 2
    elif fault == 'ambiguous_groups':
        meta['innerInstructions'].append(deepcopy(meta['innerInstructions'][1]))
    elif fault == 'missing_cash':
        meta['postBalances'][0] += 1
    elif fault == 'unattributed_credit':
        msg['instructions'][-1]['parsed']['info']['destination'] = BUYBACK
    elif fault == 'unknown_event':
        group[-1]['data'] = _b58(event_bytes(True) + bytes(1))
    elif fault == 'competing_swap':
        msg['instructions'].append(deepcopy(swap))
    else:
        meta['innerInstructions'][0]['instructions'][0]['parsed']['info']['newAccount'] = VAULT
    assert prove_direct_trade(tx, OWNER, MINT, include_sells=True) is None
    assert _observed(tx, SIGNATURE, MINT, OWNER, 6)['quote_raw'] is None
