import copy
from hashlib import sha256
import pytest
from mission_agent.frank.parser import WSOL
from mission_agent.meme.cluster import WalletClusterAnalyzer
from mission_agent.meme.historical_accounts import canonical_token_account
from mission_agent.meme.holder_ranks import LEGACY_TOKEN_PROGRAM, _b58, b58decode32, find_program_address
from mission_agent.meme.launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
from mission_agent.signals.classifier import classify

try:
    from mission_agent.meme.history_classification import resolve_history_classification
except ModuleNotFoundError as exc:
    if exc.name != 'mission_agent.meme.history_classification': raise
    # Also run these counterexamples against the fixed pre-change checkout.
    resolve_history_classification = lambda result, *args: result

TOKEN='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'
DEX='JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4'
OWNER='owner';TARGET='mint';OTHER='other'

def balance(index,owner,mint,raw):
    return {'accountIndex':index,'owner':owner,'mint':mint,'uiTokenAmount':{'amount':str(raw),'decimals':6}}

def passive():
    keys=['sender','source','destination',TOKEN,TARGET]
    before=[balance(1,'sender',TARGET,10),balance(2,OWNER,TARGET,20)]
    after=[balance(1,'sender',TARGET,5),balance(2,OWNER,TARGET,25)]
    ix={'programId':TOKEN,'parsed':{'type':'transferChecked','info':{'source':'source','destination':'destination','authority':'sender','mint':TARGET,'tokenAmount':{'amount':'5','decimals':6}}}}
    return {'slot':10,'blockTime':10,'version':0,'transaction':{'signatures':['s'],'message':{'accountKeys':[{'pubkey':k,'signer':k=='sender'} for k in keys],'instructions':[ix]}},'meta':{'err':None,'fee':1,'preBalances':[10]*len(keys),'postBalances':[10]*len(keys),'preTokenBalances':before,'postTokenBalances':after,'innerInstructions':[]}}

def pair():
    keys=[OWNER,'owned-a','owned-b','pool-a','pool-b',TOKEN,DEX]
    before=[balance(1,OWNER,TARGET,10),balance(2,OWNER,OTHER,20),balance(3,'pool',TARGET,100),balance(4,'pool',OTHER,100)]
    after=[balance(1,OWNER,TARGET,15),balance(2,OWNER,OTHER,13),balance(3,'pool',TARGET,95),balance(4,'pool',OTHER,107)]
    def transfer(src,dst,mint,n):return {'programId':TOKEN,'parsed':{'type':'transferChecked','info':{'source':src,'destination':dst,'authority':OWNER,'mint':mint,'tokenAmount':{'amount':str(n),'decimals':6}}}}
    return {'slot':10,'blockTime':10,'version':0,'transaction':{'signatures':['s'],'message':{'accountKeys':[{'pubkey':k,'signer':k==OWNER} for k in keys],'instructions':[{'programId':DEX,'parsed':{'type':'swap','info':{}}}]}},'meta':{'err':None,'fee':1,'preBalances':[10]*len(keys),'postBalances':[10]*len(keys),'preTokenBalances':before,'postTokenBalances':after,'innerInstructions':[{'index':0,'instructions':[transfer('pool-a','owned-a',TARGET,5),transfer('owned-b','pool-b',OTHER,7)]}]}}

def resolve(tx):return resolve_history_classification(classify('s',tx,OWNER),'s',tx,OWNER,TARGET)

def test_owner_absent_but_conserved_account_receipt_is_passive_not_a_buy():
    tx=passive();original=copy.deepcopy(tx);strict=classify('s',tx,OWNER)
    assert strict['classification_details']['chain_metadata_reason']=='WALLET_NOT_REFERENCED'
    result=resolve(tx)
    assert result['classification']=='PASSIVE_TRANSFER' and result['trade'] is None
    assert result['frank_is_signer'] is result['frank_is_authority'] is False
    assert result['classification_details']['native_balance']=='UNAVAILABLE'
    assert tx==original and classify('s',tx,OWNER)==strict

@pytest.mark.parametrize('change',['failed','wrong_owner','wrong_mint','amount','decimals','fake_program','authority','missing_vectors','owner_change','invalid_index'])
def test_absent_owner_shortcuts_cannot_hide_unproved_or_conflicting_activity(change):
    tx=passive();info=tx['transaction']['message']['instructions'][0]['parsed']['info']
    if change=='failed':tx['meta']['err']={'InstructionError':[0,'failed']}
    elif change=='wrong_owner':
        for row in tx['meta']['preTokenBalances']+tx['meta']['postTokenBalances']:row['owner']='stranger'
    elif change=='wrong_mint':info['mint']='different'
    elif change=='amount':info['tokenAmount']['amount']='6'
    elif change=='decimals':info['tokenAmount']['decimals']=9
    elif change=='fake_program':tx['transaction']['message']['instructions'][0]['programId']='untrusted'
    elif change=='authority':info['authority']=OWNER
    elif change=='missing_vectors':tx['meta']['preBalances']=[]
    elif change=='owner_change':tx['meta']['postTokenBalances'][1]['owner']='stranger'
    elif change=='invalid_index':tx['meta']['postTokenBalances'][1]['accountIndex']=True
    assert resolve(tx)['classification']=='UNKNOWN_NEEDS_REVIEW'

def test_selected_mint_two_token_exchange_keeps_unvalued_counterasset():
    tx=pair();strict=classify('s',tx,OWNER);assert strict['classification']=='UNKNOWN_NEEDS_REVIEW'
    result=resolve(tx);assert result['classification']=='ACTIVE_TRADE'
    assert result['trade']['mint']==TARGET and result['trade']['direction']=='BUY'
    assert result['trade']['quote_asset']==OTHER and result['trade']['amount_predicate']=='UNDETERMINED'
    assert classify('s',tx,OWNER)==strict

def test_external_counterasset_outflow_is_not_discarded_or_called_exact_cost():
    tx=pair();tx['transaction']['message']['instructions'].append({'programId':TOKEN,'parsed':{'type':'transferChecked','info':{
        'source':'owned-b','destination':'pool-b','authority':OWNER,'mint':OTHER,'tokenAmount':{'amount':'1','decimals':6}}}})
    tx['meta']['postTokenBalances'][1]['uiTokenAmount']['amount']='12'
    tx['meta']['postTokenBalances'][3]['uiTokenAmount']['amount']='108'
    result=resolve(tx);assert result['classification']=='ACTIVE_TRADE'
    assert result['trade']['quote_amount_raw']=='8' and result['trade']['amount_predicate']=='UNDETERMINED'

def test_unrelated_external_incoming_cannot_be_misrepresented_as_market_buy():
    tx=pair();tx['transaction']['message']['instructions'].append({'programId':TOKEN,'parsed':{'type':'transferChecked','info':{
        'source':'pool-a','destination':'owned-a','authority':OWNER,'mint':TARGET,'tokenAmount':{'amount':'1','decimals':6}}}})
    tx['meta']['postTokenBalances'][0]['uiTokenAmount']['amount']='16'
    tx['meta']['postTokenBalances'][2]['uiTokenAmount']['amount']='94'
    assert resolve(tx)['classification']=='UNKNOWN_NEEDS_REVIEW'

@pytest.mark.parametrize('change',['bad_flow','two_market_groups','both_positive','wrong_target'])
def test_two_asset_scope_does_not_promote_unbound_or_ambiguous_exchange(change):
    tx=pair()
    if change=='bad_flow':tx['meta']['innerInstructions'][0]['instructions'][0]['parsed']['info']['tokenAmount']['amount']='6'
    elif change=='two_market_groups':tx['transaction']['message']['instructions'].append({'programId':DEX,'parsed':{'type':'swap','info':{}}})
    elif change=='both_positive':tx['meta']['postTokenBalances'][1]['uiTokenAmount']['amount']='27'
    if change=='wrong_target':result=resolve_history_classification(classify('s',tx,OWNER),'s',tx,OWNER,'absent')
    else:result=resolve(tx)
    assert result['classification']=='UNKNOWN_NEEDS_REVIEW'


@pytest.fixture
def pump_buy():
    keys = [_b58(bytes([i]) * 32) for i in range(1, 11)]
    owner, mint = keys[:2]
    curve, _ = pump_bonding_curve_address(mint)
    vault = canonical_token_account(curve, mint, TOKEN)
    user_token = canonical_token_account(owner, mint, TOKEN)
    system = '11111111111111111111111111111111'
    accounts = [keys[2], mint, WSOL, TOKEN, LEGACY_TOKEN_PROGRAM, curve, vault, keys[3],
                owner, user_token, keys[4], keys[5], keys[6], keys[7], system, keys[8], PUMP_PROGRAM]
    names = list(dict.fromkeys([owner, *accounts, keys[9]]))
    buy = {'programId': PUMP_PROGRAM, 'accounts': accounts,
           'data': pump_data('07051dc4f5176550', 50, 200)}
    receipt = {'programId': TOKEN, 'stackHeight': 2, 'parsed': {'type': 'transferChecked', 'info': {
        'source': vault, 'destination': user_token, 'authority': curve, 'mint': mint,
        'tokenAmount': {'amount': '50', 'decimals': 6}}}}
    payment = {'programId': system, 'stackHeight': 2, 'parsed': {'type': 'transfer', 'info': {
        'source': owner, 'destination': curve, 'lamports': 123}}}
    tip = {'programId': system, 'parsed': {'type': 'transfer', 'info': {
        'source': owner, 'destination': keys[9], 'lamports': 29}}}
    before = [{**balance(names.index(vault), curve, mint, 100), 'programId': TOKEN}]
    after = [{**balance(names.index(vault), curve, mint, 50), 'programId': TOKEN},
             {**balance(names.index(user_token), owner, mint, 50), 'programId': TOKEN}]
    pre_lamports = [1000] * len(names)
    pre_lamports[names.index(user_token)] = 0
    message = {'accountKeys': [{'pubkey': key, 'signer': key == owner} for key in names], 'instructions': [buy, tip]}
    tx = {'slot': 10, 'blockTime': 10, 'version': 0, 'transaction': {'signatures': ['s'], 'message': message},
          'meta': {'err': None, 'fee': 3, 'preBalances': pre_lamports, 'postBalances': [500] * len(names),
                   'preTokenBalances': before, 'postTokenBalances': after,
                   'innerInstructions': [{'index': 0, 'instructions': [receipt, payment]}]}}
    return tx, owner, mint


def pump_data(discriminator, first, second, tail=b''):
    return _b58(bytes.fromhex(discriminator) + first.to_bytes(8, 'little') + second.to_bytes(8, 'little') + tail)


def pump_sell_event(mint, owner, name, *, token_raw=50, gross=120, fee=10, creator_fee=4, buyback=1):
    tail = 270 + len(name)
    event = bytearray(tail + 133)
    event[:16] = bytes.fromhex('e445a52e51cb9a1dbddb7fd34ee661ee')
    event[16:48] = b58decode32(mint)
    event[65:97] = b58decode32(owner)
    event[266:270] = len(name).to_bytes(4, 'little')
    event[270:tail] = name
    for offset, value in ((48, gross), (56, token_raw), (177, fee), (225, creator_fee),
                          (tail+25, buyback), (tail+69, gross)):
        event[offset:offset+8] = value.to_bytes(8, 'little')
    return _b58(bytes(event))


@pytest.fixture
def pump_sell(pump_buy):
    tx, owner, mint = pump_buy
    message, meta = tx['transaction']['message'], tx['meta']
    sell, tip = message['instructions']
    accounts = sell['accounts']
    curve, vault, account = (accounts[index] for index in (5, 6, 9))
    authority = find_program_address([b'__event_authority'], PUMP_PROGRAM)[0]
    names = [key['pubkey'] for key in message['accountKeys']]
    message['accountKeys'][names.index(accounts[15])]['pubkey'] = authority
    accounts[15] = authority
    sell['data'] = pump_data('1c92de7726c469d5', 50, 100)
    meta['innerInstructions'][0]['instructions'] = [
        {'programId': TOKEN, 'stackHeight': 2, 'parsed': {'type': 'transferChecked', 'info': {
            'source': account, 'destination': vault, 'authority': owner, 'mint': mint,
            'tokenAmount': {'amount': '50', 'decimals': 6}}}},
        {'programId': PUMP_PROGRAM, 'stackHeight': 2, 'accounts': [authority],
         'data': pump_sell_event(mint, owner, b'sell')},
    ]
    for key, vault_amount, owner_amount in [('preTokenBalances', 50, 50), ('postTokenBalances', 100, 0)]:
        meta[key] = [{**balance(names.index(vault), curve, mint, vault_amount), 'programId': TOKEN},
                     {**balance(names.index(account), owner, mint, owner_amount), 'programId': TOKEN}]
    meta['preBalances'] = [1000] * len(names)
    meta['postBalances'] = meta['preBalances'].copy()
    # The wallet's native delta is lower than proceeds due to the unrelated
    # top-level tip and the transaction fee. Neither belongs in sale proceeds.
    meta['postBalances'][names.index(owner)] += 106 - 29 - meta['fee']
    meta['postBalances'][names.index(curve)] -= 107
    meta['postBalances'][names.index(accounts[13])] += 1
    meta['postBalances'][names.index(tip['parsed']['info']['destination'])] += 29
    return tx, owner, mint


@pytest.mark.parametrize('event_name', [b'sell', b'sell_v3'])
def test_pump_sell_v3_proceeds_are_bound_to_the_sale_event(pump_sell, event_name):
    from mission_agent.meme.wallet_pnl_evidence import wallet_movement
    tx, owner, mint = pump_sell
    tx['meta']['innerInstructions'][0]['instructions'][1]['data'] = pump_sell_event(mint, owner, event_name)
    original = classify('s', tx, owner)
    assert original['classification'] == 'UNKNOWN_NEEDS_REVIEW'
    result = resolve_history_classification(original, 's', tx, owner, mint)
    assert result['history_resolution'] == 'PUMP_V3_BOUND_NATIVE_SELL'
    assert result['trade']['direction'] == 'SELL'
    assert result['trade']['token_amount_raw'] == '50'
    assert result['trade']['quote_amount_raw'] == '106'
    move = wallet_movement(tx, 's', tx['slot'], owner, mint, 6, result, result['trade'])
    assert move['side'] == 'SELL'
    assert move['quote'] == (WSOL, 9, 106)
    assert classify('s', tx, owner) == original
    assert resolve_history_classification(original, 's', tx, owner, mint, include_native_sells=False) == original


@pytest.mark.parametrize('conflict', ['event_authority', 'different_owner', 'different_mint', 'not_direct',
                                     'minimum', 'buyback_above_fee', 'event_quantity', 'vault_quantity', 'missing_event'])
def test_pump_sell_v3_rejects_unbound_or_inconsistent_sale_evidence(pump_sell, conflict):
    tx, owner, mint = pump_sell
    message, meta = tx['transaction']['message'], tx['meta']
    sale = message['instructions'][0]
    children = meta['innerInstructions'][0]['instructions']
    trade_event = children[1]
    if conflict == 'event_authority':
        trade_event['accounts'] = [owner]
    elif conflict == 'different_owner':
        trade_event['data'] = pump_sell_event(mint, sale['accounts'][6], b'sell')
    elif conflict == 'different_mint':
        trade_event['data'] = pump_sell_event(WSOL, owner, b'sell')
    elif conflict == 'not_direct':
        trade_event['stackHeight'] = 3
    elif conflict == 'minimum':
        sale['data'] = pump_data('1c92de7726c469d5', 50, 107)
    elif conflict == 'buyback_above_fee':
        trade_event['data'] = pump_sell_event(mint, owner, b'sell', buyback=11)
    elif conflict == 'event_quantity':
        trade_event['data'] = pump_sell_event(mint, owner, b'sell', token_raw=49)
    elif conflict == 'vault_quantity':
        meta['postTokenBalances'][0]['uiTokenAmount']['amount'] = '99'
    else:
        children.pop()
    original = classify('s', tx, owner)
    assert resolve_history_classification(original, 's', tx, owner, mint) == original


@pytest.mark.parametrize('discriminator, first, second', [('07051dc4f5176550', 50, 200), ('e1f7501ed5b38488', 123, 45)])
def test_pump_v3_direct_ca_payment_excludes_top_level_tip(pump_buy, discriminator, first, second):
    tx, owner, mint = pump_buy
    tx['transaction']['message']['instructions'][0]['data'] = pump_data(discriminator, first, second)
    strict = classify('s', tx, owner)
    assert strict['classification'] == 'UNKNOWN_NEEDS_REVIEW'
    result = resolve_history_classification(strict, 's', tx, owner, mint)
    assert result['history_resolution'] == 'PUMP_V3_BOUND_NATIVE_BUY'
    assert result['trade']['token_amount_raw'] == '50'
    assert result['trade']['quote_amount_raw'] == '123'
    assert result['trade']['instruction_evidence']['payment_inner_index'] == 1
    analyzer = WalletClusterAnalyzer(mint, rpc=None, query_scope='wallet', focus_owner=owner, wallet_base={'mint': mint})
    acquisition = {'signature': 's', 'slot': 10, 'block_time': 10}
    analyzer._record_acquisition_funding(owner, tx, result, acquisition)
    funding = analyzer._wallet_acquisition_funding(owner, acquisition)
    assert funding['status'] == 'ACQUISITION_TRANSACTION_VERIFIED'
    assert [row['amount_raw'] for row in funding['evidence']] == ['123']
    assert [row['amount_basis'] for row in funding['evidence']] == ['INSTRUCTION_BOUND_PAYMENT']
    assert classify('s', tx, owner) == strict


@pytest.mark.parametrize('change', ['sell', 'wrong_curve', 'unsigned', 'wrong_payment_target', 'nested_payment',
                                   'duplicate_payment', 'different_outer_group', 'divergent_token_balance',
                                   'failed', 'unexpected_data_size', 'conflicting_instruction_budget'])
def test_pump_v3_requires_successful_same_instruction_payment_and_token_conservation(pump_buy, change):
    tx, owner, mint = pump_buy
    message = tx['transaction']['message']
    buy = message['instructions'][0]
    group = tx['meta']['innerInstructions'][0]['instructions']
    if change == 'sell':
        buy['data'] = pump_data('1c92de7726c469d5', 50, 200)
    elif change == 'wrong_curve':
        buy['accounts'][5] = buy['accounts'][7]
    elif change == 'unsigned':
        message['accountKeys'][0]['signer'] = False
    elif change == 'wrong_payment_target':
        group[1]['parsed']['info']['destination'] = buy['accounts'][7]
    elif change == 'nested_payment':
        group[1]['stackHeight'] = 3
    elif change == 'duplicate_payment':
        group.append(copy.deepcopy(group[1]))
    elif change == 'different_outer_group':
        tx['meta']['innerInstructions'].append({'index': 1, 'instructions': [group.pop()]})
    elif change == 'divergent_token_balance':
        tx['meta']['postTokenBalances'][0]['uiTokenAmount']['amount'] = '51'
    elif change == 'failed':
        tx['meta']['err'] = {'InstructionError': [0, 'failed']}
    elif change == 'unexpected_data_size':
        buy['data'] = _b58(bytes.fromhex('07051dc4f5176550'))
    elif change == 'conflicting_instruction_budget':
        buy['data'] = pump_data('07051dc4f5176550', 50, 100)
    strict = classify('s', tx, owner)
    assert resolve_history_classification(strict, 's', tx, owner, mint) == strict


@pytest.fixture
def shared_pump_buy(pump_buy):
    tx, owner, mint = pump_buy
    message, meta = tx['transaction']['message'], tx['meta']
    buyer = _b58(b'\x29' * 32)
    destination = canonical_token_account(buyer, mint, TOKEN)
    accumulator = find_program_address([b'user_volume_accumulator', b58decode32(buyer)], PUMP_PROGRAM)[0]
    receiver_index = len(message['accountKeys']) + 1
    for key in (buyer, destination, accumulator):
        message['accountKeys'].append({'pubkey': key, 'signer': key == buyer})
    meta['preBalances'].extend([1000, 0, 0])
    meta['postBalances'].extend([500, 500, 17])
    meta['postTokenBalances'][0]['uiTokenAmount']['amount'] = '30'
    meta['postTokenBalances'].append({**balance(receiver_index, buyer, mint, 20), 'programId': TOKEN})
    second = copy.deepcopy(message['instructions'][0])
    second['data'] = pump_data('07051dc4f5176550', 20, 100, b'\x00')
    second['accounts'][8:10] = [buyer, destination]
    second['accounts'][11] = accumulator
    message['instructions'].insert(1, second)
    token, payment = copy.deepcopy(meta['innerInstructions'][0]['instructions'])
    token['parsed']['info'].update(destination=destination, tokenAmount={'amount': '20', 'decimals': 6})
    payment['parsed']['info'].update(source=buyer, lamports=61)
    rent = {'programId': second['accounts'][14], 'stackHeight': 2, 'parsed': {'type': 'createAccount', 'info': {
        'source': buyer, 'newAccount': accumulator, 'owner': PUMP_PROGRAM, 'lamports': 17}}}
    meta['innerInstructions'].append({'index': 1, 'instructions': [rent, token, payment]})
    return tx, owner, buyer, mint


def test_pump_multi_buyer_only_reports_the_selected_leg(shared_pump_buy):
    tx, owner, buyer, mint = shared_pump_buy
    for wallet, amount, outer, inner in ((owner, '123', 0, 1), (buyer, '61', 1, 2)):
        strict = classify('s', tx, wallet)
        resolved = resolve_history_classification(strict, 's', tx, wallet, mint)
        assert resolved['history_resolution'] == 'PUMP_V3_BOUND_NATIVE_BUY'
        assert resolved['trade']['quote_amount_raw'] == amount
        assert resolved['trade']['instruction_evidence']['outer_index'] == outer
        assert resolved['trade']['instruction_evidence']['payment_inner_index'] == inner


@pytest.mark.parametrize('conflict', ('vault_delta', 'other_receipt_owner', 'other_payment_source', 'accumulator', 'trailer'))
def test_pump_multi_buyer_rejects_conflicting_other_legs(shared_pump_buy, conflict):
    tx, owner, buyer, mint = shared_pump_buy
    message, meta = tx['transaction']['message'], tx['meta']
    rent, _, payment = meta['innerInstructions'][1]['instructions']
    if conflict == 'vault_delta':
        meta['postTokenBalances'][0]['uiTokenAmount']['amount'] = '31'
    elif conflict == 'other_receipt_owner':
        meta['postTokenBalances'][-1]['owner'] = owner
    elif conflict == 'other_payment_source':
        payment['parsed']['info']['source'] = owner
    elif conflict == 'accumulator':
        rent['parsed']['info']['newAccount'] = buyer
    elif conflict == 'trailer':
        message['instructions'][1]['data'] = pump_data('07051dc4f5176550', 20, 100, b'\x01')
    strict = classify('s', tx, owner)
    assert resolve_history_classification(strict, 's', tx, owner, mint) == strict


@pytest.fixture
def seeded_pump_buy(pump_buy):
    tx, owner, mint = pump_buy
    message, meta = tx['transaction']['message'], tx['meta']
    buy = message['instructions'][0]
    seed = 'receive-token'
    derived = _b58(sha256(b58decode32(owner) + seed.encode() + b58decode32(TOKEN)).digest())
    destination_index = next(i for i, key in enumerate(message['accountKeys']) if key['pubkey'] == buy['accounts'][9])
    message['accountKeys'][destination_index]['pubkey'] = derived
    buy['accounts'][9] = derived
    buy['data'] = pump_data('e1f7501ed5b38488', 123, 45)
    meta['innerInstructions'][0]['instructions'][0]['parsed']['info']['destination'] = derived
    meta['innerInstructions'][0]['index'] = 2
    meta['postBalances'][destination_index] = 500
    creation = {'programId': buy['accounts'][14], 'parsed': {'type': 'createAccountWithSeed', 'info': {
        'source': owner, 'base': owner, 'newAccount': derived, 'owner': TOKEN,
        'lamports': 500, 'seed': seed, 'space': 165,
    }}}
    initialization = {'programId': TOKEN, 'parsed': {'type': 'initializeAccount3', 'info': {
        'account': derived, 'mint': mint, 'owner': owner,
    }}}
    message['instructions'][:0] = [creation, initialization]
    return tx, owner, mint, destination_index


@pytest.mark.parametrize('existing', [False, True])
def test_pump_v3_recognizes_payment_into_a_proven_nonassociated_account(seeded_pump_buy, existing):
    tx, owner, mint, destination_index = seeded_pump_buy
    if existing:
        del tx['transaction']['message']['instructions'][:2]
        tx['meta']['innerInstructions'][0]['index'] = 0
        tx['meta']['preBalances'][destination_index] = 500
        tx['meta']['preTokenBalances'].append({**balance(destination_index, owner, mint, 9), 'programId': TOKEN})
        tx['meta']['postTokenBalances'][-1]['uiTokenAmount']['amount'] = '59'
    strict = classify('s', tx, owner)
    assert strict['classification'] == 'UNKNOWN_NEEDS_REVIEW'
    result = resolve_history_classification(strict, 's', tx, owner, mint)
    assert result['history_resolution'] == 'PUMP_V3_BOUND_NATIVE_BUY'
    assert result['trade']['token_amount_raw'] == '50'
    assert result['trade']['quote_amount_raw'] == '123'


@pytest.mark.parametrize('change', ['seed', 'base', 'added_lamports', 'other_mint', 'wrong_program',
                                   'initialization_after_buy', 'new_account_without_setup', 'authority_change'])
def test_pump_v3_does_not_use_unproved_nonassociated_accounts(seeded_pump_buy, change):
    tx, owner, mint, destination_index = seeded_pump_buy
    instructions = tx['transaction']['message']['instructions']
    creation, initialization, buy = instructions[:3]
    if change == 'seed':
        creation['parsed']['info']['seed'] = 'different-seed'
    elif change == 'base':
        creation['parsed']['info']['base'] = buy['accounts'][7]
    elif change == 'added_lamports':
        tx['meta']['postBalances'][destination_index] += 1
    elif change == 'other_mint':
        initialization['parsed']['info']['mint'] = WSOL
    elif change == 'wrong_program':
        initialization['programId'] = LEGACY_TOKEN_PROGRAM
    elif change == 'initialization_after_buy':
        instructions[1:3] = [buy, initialization]
        tx['meta']['innerInstructions'][0]['index'] = 1
    elif change == 'new_account_without_setup':
        del instructions[:2]
        tx['meta']['innerInstructions'][0]['index'] = 0
    elif change == 'authority_change':
        instructions.append({'programId': TOKEN, 'parsed': {'type': 'setAuthority', 'info': {
            'account': buy['accounts'][9], 'authority': owner, 'newAuthority': buy['accounts'][7],
        }}})
    strict = classify('s', tx, owner)
    assert resolve_history_classification(strict, 's', tx, owner, mint) == strict
