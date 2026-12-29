"""Same transaction across a provider change, legacy stores and frozen replays."""
import gzip
import json

import pytest

from mission_agent.db.repository import Repository
from mission_agent.frank import parser, rpc
from mission_agent.frank.candidate import build
from mission_agent.frank.store import FrankStore
from mission_agent.hashing import digest, seal
from mission_agent.signals.classifier import classify
from scripts.frank_manual_gate import verify
from test_frank_fm import tx
from test_frank_manual_gate import packet


def signed(evidence, **changes):
    body = {k: v for k, v in evidence.items() if k != 'evidence_sha256'}
    body.update(changes)
    return dict(body, evidence_sha256=digest(body))


def legacy(evidence):
    return signed(evidence, source_rpc='https://api.mainnet.solana.com')


def test_new_evidence_and_candidates_have_no_provider(monkeypatch):
    raw = tx()
    before = parser.normalize('s', raw)
    monkeypatch.setattr(rpc, 'RPC', 'https://rotated.invalid/?token=private')
    monkeypatch.setattr(parser, 'RPC', rpc.RPC, raising=False)
    after = parser.normalize('s', raw)
    assert before == after == classify('s', raw, rpc.WALLET)['evidence']
    assert 'source_rpc' not in after and signed(after) == after
    assert 'source_rpc' not in build(after, after['token_balance_deltas'][0])
    assert after['raw_transaction_sha256'] != parser.normalize('s', dict(raw, extra=1))['raw_transaction_sha256']


@pytest.mark.parametrize('old_first', [True, False])
def test_replay_keeps_exact_evidence_candidate_and_cursor(tmp_path, old_first):
    new = parser.normalize('s', tx())
    old = legacy(new)
    first, second = (old, new) if old_first else (new, old)
    def candidate(e):
        return build(e, e['token_balance_deltas'][0])
    def frozen(repo):
        return [repo.db.execute('select * from ' + table).fetchone() for table in (
            'frank_transactions', 'candidates', 'frank_observations', 'outbox', 'deliveries')]
    obs = {'detected_at': '1', 'normalized_at': '2'}
    repo = Repository(tmp_path/'db')
    assert FrankStore(repo).put(first, True, candidates=[candidate(first)], observation=obs) == 'INSERTED'
    before = frozen(repo)
    repo.close()
    repo = Repository(tmp_path/'db')
    store = FrankStore(repo)
    other = candidate(second)
    assert store.put(second, True, candidates=[other]) == 'DUPLICATE'
    assert frozen(repo) == before and store.evidence() == [first]
    assert store.cursor()['signature'] == 's' and repo.counts()['deliveries'] == 1
    with pytest.raises(ValueError, match='hash mismatch'):
        store.put(second, candidates=[dict(other, token_delta='2')])
    changed = {k: v for k,v in other.items() if k != 'payload_sha256'}
    with pytest.raises(ValueError, match='FM_EVENT_ID_CONFLICT'):
        store.put(second, candidates=[seal(dict(changed, token_delta='2'))])
    with pytest.raises(ValueError, match='BINDING'):
        store.put(second, candidates=[seal(dict(changed, active_evidence={'evidence_sha256': '1'*64}))])
    assert frozen(repo) == before
    repo.close()


def test_tampering_or_distinct_payload_is_never_a_duplicate(tmp_path):
    e = parser.normalize('s', tx())
    old = legacy(e)
    repo = Repository(tmp_path/'db')
    store = FrankStore(repo)
    store.put(old)
    with pytest.raises(ValueError, match='HASH_MISMATCH'):
        store.put(dict(old, source_rpc='changed'))
    for changes in ({'parser_version':'frank-v7'}, {'wallet_is_signer': 1},
                    {'fee': 7}, {'raw_transaction_sha256':'0'*64}, {'extra': 1},
                    {'source_rpc':'https://unrecognized.invalid'}):
        with pytest.raises(ValueError, match='CONTENT_CONFLICT'):
            store.put(signed(e, **changes))
    repo.db.execute("update frank_transactions set evidence_json=?", (json.dumps(dict(old, fee=0)),))
    with pytest.raises(ValueError, match='HASH_MISMATCH'):
        store.put(e)
    repo.db.execute("update frank_transactions set evidence_json=?,evidence_sha=?", (json.dumps(old), e['evidence_sha256']))
    with pytest.raises(ValueError, match='HASH_MISMATCH'):
        store.put(e)
    repo.close()


def test_fixed_gate_preserves_original_manifest_and_review_digests(packet):
    _, _, processed = packet
    saved = []
    for path in sorted((processed/'normalized500').glob('*.json.gz')):
        old = legacy(json.loads(gzip.decompress(path.read_bytes())))
        saved.append(old)
        path.write_bytes(gzip.compress(json.dumps(old).encode()))
    summary = processed/'process500-summary.json'
    summary.write_text(json.dumps(dict(json.loads(summary.read_bytes()), evidence_hash=digest(saved))))
    result = verify(*packet)
    assert result['FRANK_500_VALIDATED']
    assert result['processed_evidence_hash'] == digest(saved)
    assert result['reviews'][0]['evidence_sha256'] == saved[0]['evidence_sha256']
    path = processed/'normalized500'/'unit-fixture-000.json.gz'
    path.write_bytes(gzip.compress(json.dumps(dict(saved[0], source_rpc='edited')).encode()))
    with pytest.raises(ValueError, match='REPLAY_PARSER_DRIFT'):
        verify(*packet)


@pytest.mark.parametrize('legacy_first', [False, True])
def test_provider_label_must_match_original_candidate(tmp_path, legacy_first):
    evidence = parser.normalize('s', tx())
    if legacy_first:
        evidence = legacy(evidence)
    candidate = build(evidence, evidence['token_balance_deltas'][0])
    body = {k: v for k, v in candidate.items() if k != 'payload_sha256'}
    if legacy_first:
        del body['source_rpc']
    else:
        body['source_rpc'] = rpc.LEGACY_EVIDENCE_RPC
    repo = Repository(tmp_path/'db')
    store = FrankStore(repo)
    for wrong in (body, dict(body, active_evidence=None)):
        with pytest.raises(ValueError, match='BINDING'):
            store.put(evidence, True, candidates=[seal(wrong)])
        assert store.evidence() == [] and store.cursor() is None
    assert store.put(evidence, True, candidates=[candidate]) == 'INSERTED'
    repo.close()
