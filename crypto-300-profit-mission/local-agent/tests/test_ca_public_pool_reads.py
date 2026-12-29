"""Exercise the actual two-provider holder journal with offline wire responses."""
import base64
import json
from urllib.error import HTTPError

import pytest

from mission_agent.meme import holder_ranks, public_pool_reads
from mission_agent.meme.cluster import SolanaReadOnlyRPC
from mission_agent.meme.job_checkpoint import CheckpointError, CheckpointRPC, JobCheckpoint
from test_ca_secondary_checkpoint import Response
from test_ca_unlimited_free_jobs import JOB, UNLIMITED
from test_meme_holder_ranks import MINT, P, P22, key

PRIMARY = 'https://solana-mainnet.g.alchemy.com/v2/offline-fixture'
PUBLIC = public_pool_reads.OFFICIAL


def binary(raw, program=P):
    return {'owner': program, 'executable': False, 'space': len(raw),
            'data': [base64.b64encode(raw).decode(), 'base64']}


def mint_header(supply=900, decimals=6, slot=102, program=P):
    raw = bytearray(82)
    raw[36:44] = supply.to_bytes(8, 'little')
    raw[44:46] = bytes((decimals, 1))
    return {'context': {'slot': slot}, 'value': [binary(raw, program)]}


def row(address, owner, balance):
    raw = bytearray(165)
    raw[:32] = holder_ranks.b58decode32(MINT)
    raw[32:64] = owner.to_bytes(32, 'big')
    raw[64:72] = balance.to_bytes(8, 'little')
    raw[108] = 1
    return {'pubkey': key(address), 'account': binary(raw)}


def connect(root, wire, *, resume=False, budget=UNLIMITED, endpoints=(PRIMARY, PUBLIC)):
    if not resume:
        JobCheckpoint.create(root, {'job_id': JOB, 'mint': MINT, 'preset': 'standard', 'created_at': 99.},
                             'binding', budget, clock=lambda: 100.)
    cp = JobCheckpoint(root, JOB, clock=lambda: 100.)
    cp.begin('binding', budget)
    primary = SolanaReadOnlyRPC(endpoints[0], fallback_endpoints=[], open_url=wire,
                                min_interval=0, sleep=lambda _: None)
    rpc = public_pool_reads.enable(CheckpointRPC(cp, primary), endpoints)
    if hasattr(rpc, 'public_pool_rpc'):
        secondary = rpc.public_pool_rpc.rpc
        secondary.open_url = wire
        secondary.sleep = lambda _: None
    return rpc


class Wire:
    def __init__(self):
        self.calls = []
        self.header = mint_header()
        self.gpa = {'context': {'slot': 102}, 'value': [row(1, 80, 315), row(2, 81, 360), row(3, 80, 225)]}
        self.interrupt = False

    def __call__(self, request, timeout):
        body = json.loads(request.data)
        method, params = body['method'], body['params']
        self.calls.append((request.full_url, method))
        if request.full_url == PRIMARY:
            if method == 'getTokenHoldersAtSlot':
                # A plausible ranking but only part of the original supply.
                return Response({'slot': params['slot'], 'mint': MINT, 'sortBy': 'balance_desc',
                                 'holders': [{'holder': key(99), 'owner': key(83), 'balanceRaw': '700'}]})
            if method == 'getProgramAccounts':
                raise HTTPError(PRIMARY, 429, 'throttled', {}, None)
            assert method == 'getMultipleAccounts' and params[1]['encoding'] == 'jsonParsed'
            assert params[1]['minContextSlot'] == 102 and set(params[0]) == {key(80), key(81)}
            return Response({'context': {'slot': 102}, 'value': [None, None]})
        assert request.full_url == PUBLIC and params[1]['commitment'] == 'finalized'
        assert params[1]['minContextSlot'] in (100, 102)
        if method == 'getMultipleAccounts':
            assert params[0] == [MINT] and params[1]['encoding'] == 'base64'
            return Response(self.header)
        assert method == 'getProgramAccounts' and holder_ranks.valid_enumeration_query(params)
        assert params[1]['filters'][-1]['memcmp']['bytes'] == MINT
        if self.interrupt:
            raise HTTPError(PUBLIC, 429, 'throttled', {'Retry-After': '3'}, None)
        return Response(self.gpa)


def collect(client, slot=100, supply=1000):
    return holder_ranks.collect_mint_holder_ranks(
        MINT, P, supply, 6, slot, client, lambda owner, account: ('UNRESOLVED', 'fixture'))


def test_burn_after_overview_uses_same_slot_public_supply_and_replays_both_providers(tmp_path):
    wire = Wire()
    rpc = connect(tmp_path, wire)
    result = collect(rpc)
    assert wire.calls == [(PRIMARY, 'getTokenHoldersAtSlot'), (PRIMARY, 'getProgramAccounts'),
                          (PUBLIC, 'getMultipleAccounts'), (PUBLIC, 'getProgramAccounts'),
                          (PRIMARY, 'getMultipleAccounts')]
    assert result['provider'] == 'SOLANA_PUBLIC_MAINNET' and result['same_slot_mint'] is True
    assert result['snapshot_slot'] == result['supply_slot'] == 102
    assert result['total_raw'] == result['supply_raw'] == '900'
    assert result['status'] == 'COMPLETE_SNAPSHOT' and result['nonzero_owner_count'] == 2
    assert [(v['owner'], v['raw'], v['supply_pct']) for v in result['owners']] == [
        (key(80), '540', '60.0000'), (key(81), '360', '40.0000')]
    rpc.checkpoint.finish('ERROR')
    rpc.checkpoint.close()
    resumed = connect(tmp_path, lambda *a, **k: pytest.fail('no network during replay'), resume=True)
    assert collect(resumed) == result
    resumed.checkpoint.assert_can_publish()
    assert resumed.checkpoint.replayed == 5
    assert resumed.calls == 3 and resumed.public_pool_rpc.calls == 2
    resumed.checkpoint.close()


def test_public_throttle_resumes_after_saved_mint_not_from_first_index_page(tmp_path):
    wire = Wire()
    wire.interrupt = True
    rpc = connect(tmp_path, wire)
    with pytest.raises(CheckpointError, match='CA_CHECKPOINT_SOURCE_INTERRUPTED'):
        collect(rpc)
    rpc.checkpoint.finish('ERROR')
    rpc.checkpoint.close()
    wire.calls.clear()
    wire.interrupt = False
    resumed = connect(tmp_path, wire, resume=True)
    assert collect(resumed)['status'] == 'COMPLETE_SNAPSHOT'
    assert wire.calls == [(PUBLIC, 'getProgramAccounts'), (PRIMARY, 'getMultipleAccounts')]
    resumed.checkpoint.assert_can_publish()
    assert resumed.checkpoint.replayed == 3
    resumed.checkpoint.close()


@pytest.mark.parametrize('header,slot,reason', [
    (mint_header(), 102, 'MINT_SUPPLY_SAME_SLOT_CONFLICT'),
    (mint_header(decimals=5), 100, 'MINT_SUPPLY_SAME_SLOT_CONFLICT'),
    (mint_header(slot=101), 100, 'SUPPLY_SUM_MISMATCH'),
    (mint_header(supply=899), 100, 'SUPPLY_SUM_MISMATCH'),
    (mint_header(program=P22), 100, 'SUPPLY_SUM_MISMATCH'),
    (None, 100, 'SUPPLY_SUM_MISMATCH'),
])
def test_inconsistent_header_or_sum_keeps_balances_but_never_percentages(tmp_path, header, slot, reason):
    wire = Wire()
    wire.header = header
    rpc = connect(tmp_path, wire)
    result = collect(rpc, slot)
    assert result['status'] == 'INCOMPLETE_EVIDENCE' and result['reason'] == reason
    assert [v['raw'] for v in result['owners']] == ['540', '360']
    assert all(v['supply_pct'] == 'UNRESOLVED' for v in result['owners'])
    assert result['metrics']['GLOBAL_OWNER_TOP10_PCT'] == 'UNRESOLVED'
    rpc.checkpoint.close()


def test_equal_total_without_same_slot_mint_is_not_proof_of_a_complete_snapshot(tmp_path):
    wire = Wire()
    wire.header = mint_header(slot=101)
    rpc = connect(tmp_path, wire)
    result = collect(rpc, supply=900)
    assert result['supply_raw'] == result['total_raw'] == '900'
    assert result['supply_slot'] == 100 and result['snapshot_slot'] == 102
    assert result['same_slot_mint'] is False
    assert result['status'] == 'INCOMPLETE_EVIDENCE' and result['reason'] == 'SNAPSHOT_SLOT_UNRECONCILED'
    assert all(v['supply_pct'] == 'UNRESOLVED' for v in result['owners'])
    rpc.checkpoint.close()


def test_public_page_cannot_be_combined_with_another_providers_cursor(tmp_path):
    wire = Wire()
    wire.gpa['pageKey'] = 'later'
    rpc = connect(tmp_path, wire)
    with pytest.raises(ValueError, match='PUBLIC_HOLDER_SOURCE_INVALID'):
        collect(rpc)
    assert wire.calls[-1] == (PUBLIC, 'getProgramAccounts')
    assert not hasattr(rpc, 'public_holder_read')
    rpc.checkpoint.close()


@pytest.mark.parametrize('endpoints,budget', [
    ((PRIMARY,), UNLIMITED),
    (('https://fixture.invalid', PUBLIC), UNLIMITED),
    ((PRIMARY, PUBLIC), {'max_wire_attempts': 12, 'max_elapsed_seconds': 30}),
])
def test_unconfigured_provider_or_finite_job_does_not_enable_public_channel(tmp_path, endpoints, budget):
    rpc = connect(tmp_path, lambda *a, **k: pytest.fail('no reads'), endpoints=endpoints, budget=budget)
    assert not getattr(rpc, 'public_pool_rpc', None)
    assert not getattr(rpc.rpc, 'public_pool_reads', False)
    rpc.checkpoint.close()


def test_ca_opt_in_enables_official_fallback_without_adding_other_consumers(tmp_path, monkeypatch):
    monkeypatch.setenv('SOLANA_RPC_PUBLIC_FALLBACK', '0')
    monkeypatch.setenv('SOLANA_CA_PUBLIC_POOL_FALLBACK', '1')
    rpc = connect(tmp_path, lambda *a, **k: pytest.fail('no reads'), endpoints=(PRIMARY,))
    assert list(rpc.public_pool_rpc.rpc.endpoints) == [PUBLIC]
    assert list(rpc.rpc.endpoints) == [PRIMARY]
    rpc.checkpoint.close()
