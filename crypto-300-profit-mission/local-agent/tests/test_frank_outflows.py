"""Real finalized transaction slices and mutations of the instruction/account bindings.

Addresses, signatures, times and slots replaced. Program and mint constants
needed for interpretation retained. Personal memos, opaque bytes, free-form
logs and display amounts removed. The two numbered cases are frozen manual
packet rows. Only the owner change, SPL legs and fee/rent arithmetic are scored.
"""
import json
from pathlib import Path

import pytest

from mission_agent.db.repository import Repository
from mission_agent.frank import parser
from mission_agent.frank.candidate import build
from mission_agent.frank.rpc import LEGACY_EVIDENCE_RPC
from mission_agent.frank.store import FrankStore
from mission_agent.hashing import digest
from mission_agent.signals.classifier import classify, event_trades
from mission_agent.signals.scanner import Scanner
from mission_agent.signals.store import Ledger

WALLET = '9bmSmHXNb7yhn5q8cbnTj2bb1uo3GhDSDJ8W5dfCSo7z'


def sample(name):
    data = json.loads((Path(__file__).parent / 'fixtures/frank_outflows.json').read_bytes())[name]
    return data['transaction']['signatures'][0], data


@pytest.mark.parametrize('name,amounts', [
    ('manual5', [54440080000]), ('manual7', [78280870000]),
    ('deposit', [27656660000]), ('authority', [153674307326]),
    ('memo', [1200000000]), ('rent', [1992000000]),
    ('split', [999764264, 235736]), ('native', []),
])
def test_original_one_way_flow(name, amounts):
    sig, tx = sample(name)
    event = classify(sig, tx, WALLET)
    assert event['classification'] == 'PASSIVE_TRANSFER'
    assert not event_trades(event)
    e = event['evidence']
    assert e['mechanical_classification'] == 'TRANSFER_OUT_LIKE'
    assert all(build(e, d) is None for d in e['token_balance_deltas'])
    assert [int(x['raw_amount']) for x in e['wallet_token_transfer_flows']] == amounts
    if name == 'native':
        assert e['fee_adjusted_SOL_delta_lamports'] == '-2000000'
    if name in ('manual5', 'manual7'):
        assert e['wallet_is_signer'] and not e['wallet_is_fee_payer']
        assert e['wallet_token_transfer_flows'][0]['scope'] == 'inner'


@pytest.mark.parametrize('name', ['self', 'burn', 'claim'])
def test_other_real_movements_are_not_outflows(name):
    sig, tx = sample(name)
    assert parser.normalize(sig, tx, WALLET)['mechanical_classification'] == 'UNKNOWN'


@pytest.mark.parametrize('damage', [
    'unauthorized', 'nonsigner', 'credit', 'unbound', 'identity', 'decimals', 'mint',
    'duplicate', 'no_destination', 'wrong_program', 'unexplained_sol', 'owner', 'swap',
    'bad_parent', 'missing_authority', 'dex', 'unsigned_amount', 'rent', 'authority_kind',
    'wrong_leg', 'fee', 'native_destination', 'failure',
])
def test_incomplete_or_conflicting_outflow(damage):
    name = {'rent': 'rent', 'authority_kind': 'authority', 'wrong_leg': 'split',
            'native_destination': 'native'}.get(damage, 'manual5')
    sig, tx = sample(name)
    msg, meta = tx['transaction']['message'], tx['meta']
    keys, outer = msg['accountKeys'], msg['instructions']
    if name == 'manual5':
        leg = meta['innerInstructions'][0]['instructions'][0]
        info = leg['parsed']['info']
        account = next(i for i, x in enumerate(keys) if x['pubkey'] == info['destination'])
        row = next(x for x in meta['postTokenBalances'] if x['accountIndex'] == account)
    if damage == 'unauthorized':
        info['authority'] = keys[0]['pubkey']
    elif damage == 'nonsigner':
        next(x for x in keys if x['pubkey'] == WALLET)['signer'] = False
    elif damage == 'credit':
        row['uiTokenAmount']['amount'] = '1'
    elif damage == 'unbound':
        outer[-1]['accounts'].remove(info['destination'])
    elif damage == 'identity':
        sig = 'different'
    elif damage == 'decimals':
        info['tokenAmount']['decimals'] += 1
    elif damage == 'mint':
        info['mint'] = WALLET
    elif damage == 'duplicate':
        meta['postTokenBalances'].append(row)
    elif damage == 'no_destination':
        meta['postTokenBalances'].remove(row)
    elif damage == 'wrong_program':
        leg['programId'] = outer[-1]['programId']
    elif damage == 'unexplained_sol':
        meta['postBalances'][1] += 1
    elif damage == 'owner':
        for phase in ['preTokenBalances', 'postTokenBalances']:
            next(x for x in meta[phase] if x['accountIndex'] == account)['owner'] = WALLET
    elif damage == 'swap':
        meta['logMessages'].append('Program log: Instruction: Swap')
    elif damage == 'bad_parent':
        meta['innerInstructions'][0]['index'] = 0
    elif damage == 'missing_authority':
        del info['authority']
    elif damage == 'dex':
        outer[-1]['programId'] = sorted(parser.DEX_PROGRAMS)[0]
    elif damage == 'unsigned_amount':
        info['tokenAmount']['amount'] = 54440080000
    elif damage == 'rent':
        meta['innerInstructions'][0]['instructions'][1]['parsed']['info']['lamports'] += 1
    elif damage == 'authority_kind':
        outer[2]['parsed']['info']['authorityType'] = 'accountOwner'
    elif damage == 'wrong_leg':
        outer[-1]['parsed']['info']['tokenAmount']['amount'] = '1'
    elif damage == 'fee':
        meta['fee'] += 1
    elif damage == 'native_destination':
        outer[-1]['parsed']['info']['destination'] = WALLET
    elif damage == 'failure':
        meta['err'] = {'InstructionError': [2, 'InvalidArgument']}
    e = parser.normalize(sig, tx, WALLET)
    assert e['mechanical_classification'] == ('FAILED' if damage == 'failure' else 'UNKNOWN')
    assert 'outflow_replay' not in e


@pytest.mark.parametrize('name,damage', [
    ('manual5', 'amount'), ('manual5', 'cpi_mint'), ('manual5', 'signature'),
    ('manual5', 'parent'), ('manual5', 'Stake'), ('manual5', 'AddLiquidity'),
    ('authority', 'authority_program'), ('authority', 'new_authority'),
    ('deposit', 'mint'), ('deposit', 'token_amount'), ('native', 'self_wrap'),
])
def test_conflicting_or_nonpayment_evidence(name, damage):
    sig, tx = sample(name)
    msg, meta = tx['transaction']['message'], tx['meta']
    outer, keys = msg['instructions'], msg['accountKeys']
    if name in ('manual5', 'deposit'):
        info = meta['innerInstructions'][0]['instructions'][0]['parsed']['info']
    if damage == 'amount':
        info['amount'] = '1'
    elif damage == 'cpi_mint':
        outer[-1]['accounts'].remove(info['mint'])
    elif damage == 'signature':
        tx['transaction']['signatures'].pop()
    elif damage == 'parent':
        outer[-1]['programId'] = None
    elif damage in ('Stake', 'AddLiquidity'):
        meta['logMessages'].append('Program log: Instruction: ' + damage)
    elif damage == 'authority_program':
        program = 'TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'
        outer[2]['programId'] = program
        keys.append({'pubkey': program, 'signer': False, 'writable': False})
        for phase in ('preBalances', 'postBalances'):
            meta[phase].append(1)
    elif damage == 'new_authority':
        del outer[2]['parsed']['info']['newAuthority']
    elif damage == 'mint':
        info['mint'] = parser.WSOL
    elif damage == 'token_amount':
        info['tokenAmount'] = {'amount': info['amount'], 'decimals': 9}
    elif damage == 'self_wrap':
        dst = outer[-1]['parsed']['info']['destination']
        idx = next(i for i, k in enumerate(keys) if k['pubkey'] == dst)
        for phase in ('pre', 'post'):
            meta[phase + 'Balances'][idx] += 1488440
            meta[phase + 'TokenBalances'] = [dict(
                accountIndex=idx, owner=WALLET, mint=parser.WSOL,
                programId='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA',
                uiTokenAmount={'amount': '0', 'decimals': 9})]
    assert parser.normalize(sig, tx, WALLET)['mechanical_classification'] == 'UNKNOWN'


def seal(e, **changes):
    data = {k: v for k, v in e.items() if k != 'evidence_sha256'}
    data.update(changes)
    return dict(data, evidence_sha256=digest(data))


@pytest.mark.parametrize('old_first', [True, False])
@pytest.mark.parametrize('name', ['manual5', 'native'])
def test_only_the_precise_v8_unknown_is_replay_compatible(tmp_path, old_first, name):
    sig, tx = sample(name)
    new = parser.normalize(sig, tx, WALLET)
    legacy = seal({k: v for k, v in new.items() if k != 'outflow_replay'},
                  mechanical_classification='UNKNOWN', source_rpc=LEGACY_EVIDENCE_RPC)
    assert parser.matches_replay(legacy, new)
    assert not parser.matches_replay(legacy, seal(new, outflow_replay={}))
    assert not parser.matches_replay(legacy, seal(new, raw_transaction_sha256='0'*64))
    assert not parser.matches_replay(legacy, seal(new, mechanical_classification='ACTIVE_SWAP_LIKE'))
    assert not parser.matches_replay(legacy, seal(new, wallet_is_signer=False))
    assert not parser.matches_replay(seal(legacy, parser_version='frank-v7'), new)
    first, second = (legacy, new) if old_first else (new, legacy)
    repo = Repository(tmp_path/'db')
    store = FrankStore(repo)
    try:
        assert store.put(first, advance=True) == 'INSERTED'
        assert store.put(second, advance=True) == 'DUPLICATE'
        assert store.evidence() == [first] and store.cursor()['signature'] == sig
        with pytest.raises(ValueError, match='CONFLICT'):
            store.put(seal(second, fee=0))
    finally:
        repo.close()


def test_scanner_ingests_signed_transfers_without_triggering_trades_or_alerts(tmp_path):
    import gzip
    raw = tmp_path/'raw'
    raw.mkdir()
    db = Ledger(tmp_path/'ledger.sqlite')
    try:
        class Saved:
            def signatures(self, before=None):
                return [] if before else list(reversed(window))

        window = [dict(signature='start', slot=1)]
        db.checkpoint(WALLET, 'start', 1)
        scanner = Scanner(db, {WALLET:'frank'}, raw, {WALLET:Saved()}, guarded=True)
        cases = sorted((sample(n) for n in ('manual5', 'memo', 'deposit', 'rent', 'native')),
                       key=lambda item: item[1]['slot'])
        for sig, tx in cases:
            (raw/(sig+'.json.gz')).write_bytes(gzip.compress(json.dumps(tx).encode()))
            window.append(dict(signature=sig, slot=tx['slot'], blockTime=tx['blockTime'],
                               err=None, confirmationStatus='finalized'))
        assert scanner.cycle(WALLET)['new_signatures'] == len(cases)
        assert scanner.cycle(WALLET)['new_signatures'] == 0
        assert db.db.execute("SELECT count(*) FROM signature_detections WHERE state='CLASSIFIED_DURABLE'").fetchone()[0] == len(cases)
        records = [json.loads(x[0]) for x in db.db.execute('SELECT body FROM signatures')]
        assert len(records) == len(cases)
        for event in records:
            assert event['classification_reason'] == 'VERIFIED_WALLET_OUTFLOW'
            assert not event.get('research_buy') and not event_trades(event)
        assert not db.db.execute("SELECT name FROM sqlite_master WHERE name IN ('email_content','gmail_delivery')").fetchall()
        for table in ('trades','signals','outbox','positions'):
            assert db.db.execute('select count(*) from '+table).fetchone()[0] == 0
    finally:
        db.db.close()
