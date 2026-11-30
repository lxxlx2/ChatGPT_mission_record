from copy import deepcopy

import pytest

from mission_agent.frank.parser import WSOL
from mission_agent.meme.historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
from mission_agent.meme.history_classification import resolve_history_classification
from mission_agent.meme.holder_ranks import TOKEN_2022_PROGRAM, _b58, b58decode32, find_program_address
from mission_agent.meme.launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
from mission_agent.meme.pump_mayhem import MAYHEM_BUY, MAYHEM_PROGRAM, MAYHEM_SELL, MAYHEM_SOL_VAULT
from mission_agent.meme.pump_mayhem_history import (
    BUY, BUY_BRIDGE, CREATE_V2, MAYHEM_EVENT_AUTHORITY, MAYHEM_GLOBAL, MAYHEM_INIT,
    MAYHEM_MINT_ALLOCATION, PUMP_EVENT_AUTHORITY, PUMP_FEE, PUMP_GLOBAL, PUMP_MINT_AUTHORITY,
    PUMP_TRADE_EVENT, SELL, SELL_BRIDGE, SYSTEM,
)
from mission_agent.meme.wallet_pnl_evidence import wallet_movement
from mission_agent.signals.classifier import classify
from mission_agent.signals.multi_buy_proof import COMPUTE


def address(i):
    return _b58(bytes([i]) * 32)


MINT, PAYER = address(23), address(31)
OWNER = MAYHEM_SOL_VAULT
STATE = find_program_address([b'mayhem-state', b58decode32(MINT)], MAYHEM_PROGRAM)[0]
CURVE = pump_bonding_curve_address(MINT)[0]
CURVE_ATA, VAULT_ATA = [canonical_token_account(a, MINT, TOKEN_2022_PROGRAM) for a in (CURVE, OWNER)]
SIG = _b58(bytes([21]) * 64)


def _raw_instruction(program, stack, accounts, data):
    return {'programId': program, 'stackHeight': stack, 'accounts': accounts, 'data': _b58(data)}


def _parsed_instruction(program, stack, kind, **info):
    return {'programId': program, 'stackHeight': stack, 'parsed': {'type': kind, 'info': info}}


def _transaction(outer, children, keys, index, before, after, cash):
    account_keys = list(dict.fromkeys([PAYER, MINT, OWNER, CURVE, CURVE_ATA, VAULT_ATA, *keys]))
    token_accounts = ((CURVE_ATA, CURVE), (VAULT_ATA, OWNER))
    def token_rows(values):
        return [{'accountIndex': account_keys.index(account), 'mint': MINT, 'owner': holder,
                 'programId': TOKEN_2022_PROGRAM, 'uiTokenAmount': {'amount': str(quantity), 'decimals': 6}}
                for (account, holder), quantity in zip(token_accounts, values) if quantity is not None]
    return {
        'slot': 11, 'blockTime': 21, 'version': 'legacy',
        'transaction': {'signatures': [SIG], 'message': {'instructions': outer,
                        'accountKeys': [{'pubkey': a, 'signer': a in {PAYER, MINT} and (a != MINT or before == (None, None))}
                                        for a in account_keys]}},
        'meta': {'err': None, 'fee': 5, 'preBalances': [1000] * len(account_keys),
                 'postBalances': [1000 + cash.get(a, 0) - (5 if a == PAYER else 0) for a in account_keys],
                 'preTokenBalances': token_rows(before), 'postTokenBalances': token_rows(after),
                 'innerInstructions': [{'index': index, 'instructions': children}]},
    }


def _trade_event(buy, payment):
    name = b'buy' if buy else b'sell'
    tail = 270 + len(name)
    raw = bytearray(tail + 133)
    raw[:16], raw[16:48], raw[65:97] = PUMP_TRADE_EVENT, b58decode32(MINT), b58decode32(OWNER)
    raw[64], raw[266], raw[270:tail], raw[tail] = int(buy), len(name), name, 1
    for offset, value in ((48, payment), (56, 30), (tail + 69, payment)):
        raw[offset:offset+8] = value.to_bytes(8, 'little')
    return bytes(raw)


def _trade(buy):
    kind = BUY if buy else SELL
    protocol = [PUMP_GLOBAL, address(41), MINT, CURVE, CURVE_ATA, VAULT_ATA, OWNER, SYSTEM]
    protocol += ([TOKEN_2022_PROGRAM, address(42)] if buy else [address(42), TOKEN_2022_PROGRAM])
    protocol += [PUMP_EVENT_AUTHORITY, PUMP_PROGRAM]
    if buy:
        protocol += [address(43), address(44)]
    protocol += [address(45), PUMP_FEE, address(46), address(47)]
    event_accounts = iter((MAYHEM_EVENT_AUTHORITY, MAYHEM_PROGRAM))
    wrapper = [PAYER, MAYHEM_GLOBAL, STATE] + [protocol[i] if i is not None else next(event_accounts)
                                              for i in (BUY_BRIDGE if buy else SELL_BRIDGE)]
    args = kind + (30).to_bytes(8, 'little') + (150 if buy else 100).to_bytes(8, 'little')
    source, dest, authority = (CURVE_ATA, VAULT_ATA, CURVE) if buy else (VAULT_ATA, CURVE_ATA, OWNER)
    children = [
        _raw_instruction(PUMP_PROGRAM, 2, protocol, args + (b'\0' if buy else b'')),
        _raw_instruction(PUMP_FEE, 3, [address(45), PUMP_PROGRAM], bytes.fromhex('9aed8a5ca202a2bb') + bytes(49)),
        _parsed_instruction(TOKEN_2022_PROGRAM, 3, 'transferChecked', source=source, destination=dest, authority=authority,
                            mint=MINT, tokenAmount={'amount': '30', 'decimals': 6}),
    ]
    if buy:
        children.append(_parsed_instruction(SYSTEM, 3, 'transfer', source=OWNER, destination=CURVE, lamports=121))
    children += [_raw_instruction(PUMP_PROGRAM, 3, [PUMP_EVENT_AUTHORITY], _trade_event(buy, 121)),
                 _raw_instruction(MAYHEM_PROGRAM, 2, [MAYHEM_EVENT_AUTHORITY], b'mayhem-event')]
    outer = [_raw_instruction(COMPUTE, 1, [], b'\1'),
             _raw_instruction(MAYHEM_PROGRAM, 1, wrapper, kind + bytes(20))]
    delta = 1 if buy else -1
    return _transaction(outer, children, wrapper + protocol + [COMPUTE], 1, (100, 100),
                        (100 - 30 * delta, 100 + 30 * delta), {OWNER: -121 * delta, CURVE: 121 * delta})


def _resolve(tx, **options):
    original = classify(SIG, tx, OWNER)
    return original, resolve_history_classification(original, SIG, tx, OWNER, MINT, **options)


@pytest.mark.parametrize('buy', [True, False], ids=['buy', 'sell'])
def test_mayhem_swap_preserves_exact_target_quantity_and_sol_quote(buy):
    tx = _trade(buy)
    original, resolved = _resolve(tx)
    assert resolved['classification'] == 'ACTIVE_TRADE'
    assert resolved['history_resolution'] == (MAYHEM_BUY if buy else MAYHEM_SELL)
    trade = resolved['trade']
    assert trade['direction'] == ('BUY' if buy else 'SELL')
    assert trade['token_amount_raw'] == '30'
    move = wallet_movement(tx, SIG, 11, OWNER, MINT, 6, resolved, trade)
    assert move['side'] == trade['direction']
    assert move['quote'] == (WSOL, 9, 121)
    assert move['unresolved'] is False
    assert _resolve(tx, include_program_wallets=False)[1] == original
    assert classify(SIG, tx, OWNER) == original


@pytest.mark.parametrize('conflict', ['wrong_event_quote', 'wrong_native_cash', 'wrong_vault', 'wrong_stack',
                                     'unrelated_instruction', 'wrong_fee_scope'])
def test_mayhem_swap_requires_exact_cpi_and_balance_proof(conflict):
    tx = _trade(False)
    message, meta = tx['transaction']['message'], tx['meta']
    group = meta['innerInstructions'][0]['instructions']
    if conflict == 'wrong_event_quote':
        group[-2]['data'] = _b58(_trade_event(False, 120))
    elif conflict == 'wrong_native_cash':
        meta['postBalances'][2] -= 1
    elif conflict == 'wrong_vault':
        group[2]['parsed']['info']['source'] = CURVE_ATA
    elif conflict == 'wrong_stack':
        group[-2]['stackHeight'] = 2
    elif conflict == 'unrelated_instruction':
        message['instructions'].append(_parsed_instruction(SYSTEM, 1, 'transfer', source=OWNER,
                                                           destination=address(50), lamports=1))
    else:
        group[1]['data'] = _b58(bytes(57))
    original, resolved = _resolve(tx)
    assert 'history_resolution' not in resolved
    assert resolved == original


def test_mayhem_genesis_mint_adds_unpriced_inventory_without_a_buy():
    init_accounts = [PAYER, MAYHEM_GLOBAL, PUMP_MINT_AUTHORITY, OWNER, MINT, VAULT_ATA, STATE, SYSTEM,
                     TOKEN_2022_PROGRAM, ASSOCIATED_TOKEN_PROGRAM]
    create_accounts = [MINT, PUMP_MINT_AUTHORITY, CURVE, CURVE_ATA, PUMP_GLOBAL, PAYER, SYSTEM,
                       TOKEN_2022_PROGRAM, ASSOCIATED_TOKEN_PROGRAM, MAYHEM_PROGRAM, MAYHEM_GLOBAL,
                       OWNER, STATE, VAULT_ATA, PUMP_EVENT_AUTHORITY, PUMP_PROGRAM]
    tx = _transaction([_raw_instruction(PUMP_PROGRAM, 1, create_accounts, CREATE_V2 + bytes(45))],
                      [_raw_instruction(MAYHEM_PROGRAM, 2, init_accounts, MAYHEM_INIT),
                       _parsed_instruction(TOKEN_2022_PROGRAM, 2, 'mintTo', account=VAULT_ATA, mint=MINT,
                                           mintAuthority=PUMP_MINT_AUTHORITY, amount='800')],
                      create_accounts, 0, (None, None), (700, 800), {})
    _, resolved = _resolve(tx)
    assert resolved['classification'] == 'PASSIVE_TRANSFER'
    assert resolved['history_resolution'] == MAYHEM_MINT_ALLOCATION
    move = wallet_movement(tx, SIG, 11, OWNER, MINT, 6, resolved, {})
    assert move['balances'] == [{'account': VAULT_ATA, 'pre_raw': 0, 'post_raw': 800}]
    assert move['side'] is None and move['quote'] is None and move['unresolved'] is False

    mismatched = deepcopy(tx)
    mismatched['meta']['innerInstructions'][0]['instructions'][1]['parsed']['info']['amount'] = '801'
    original, unresolved = _resolve(mismatched)
    assert unresolved == original
