"""Independent reference windows on disposable ledgers. No production archive or network."""
import gzip
import hashlib
import json
import pytest

from mission_agent.frank.rpc import WALLET, RPCFailure
from mission_agent.signals.independent_recheck import IndependentRecheck, saved_reference
from mission_agent.signals.scanner import Scanner
from mission_agent.signals.store import Ledger
from test_frank_independent_recheck import PRIMARY, Source, create, cycle, local, row


@pytest.fixture
def archive(tmp_path):
    ledger = Ledger(tmp_path/'forward.sqlite')
    ledger.checkpoint(WALLET, row(2)['signature'], 2)
    root = tmp_path/'raw'
    Scanner(ledger, {WALLET: 'frank'}, root)
    try:
        yield ledger, root
    finally:
        ledger.db.close()


def capture(archive, item, change=None):
    ledger, root = archive
    sig = item['signature']
    tx = dict(slot=item['slot'], blockTime=item['blockTime'], transactionIndex=item['transactionIndex'],
              transaction=dict(signatures=[sig], message=dict(accountKeys=[dict(pubkey=WALLET)])),
              meta=dict(err=item['err']))
    if change:
        change(tx)
    raw = json.dumps(tx, sort_keys=True, separators=(',', ':')).encode()
    digest = hashlib.sha256(raw).hexdigest()
    path = root/(sig+'.json.gz')
    path.write_bytes(gzip.compress(raw))
    local(ledger.db, item)
    ledger.db.execute("""UPDATE signatures SET raw_hash=?,raw_reference=?,body=replace(body,?,?)
                         WHERE signature=?""", (digest, str(path), 'c'*64, digest, sig))
    return path


def job(archive, *pages, overlap=64, ceiling=50):
    ledger, root = archive
    return IndependentRecheck(ledger.db, WALLET, 2, PRIMARY, raw_root=root, overlap=overlap,
                              rpc=Source(*pages, ceiling=ceiling))


def test_public_crossing_page_must_not_drop_delayed_receipt_in_index_only_mode(archive):
    ledger, _ = archive
    for n in (2, 4):
        local(ledger.db, row(n))
    first = cycle(create(ledger, Source([row(4), row(2), row(1)])))
    assert first['status'] == 'MATCHED' and first['through_slot'] == 4
    late = cycle(create(ledger, Source([row(4), row(3), row(2), row(1)])), 11000)
    assert late['issues'] == {'missing_both': 1} and late['checked'] == 3
    assert late['status'] == 'DIFFERENCES' and late['raw_status'] == 'NOT_CHECKED'
    assert late['independent_raw_status'] == 'NOT_CHECKED'


def test_cross_page_late_same_slot_429_restart_repair_and_unsettled_head(archive):
    ledger, _ = archive
    two, low, high, late, head = row(2), row(3), row(5), row(4, 3), row(6, blockTime=11200)
    for item in (two, low, high):
        capture(archive, item)
    cursor = ledger.cursor(WALLET)
    first = cycle(job(archive, [high, low, two, row(1)]))
    assert first['status'] == 'MATCHED' and first['raw_verified'] == first['raw_checked'] == 3
    assert first['through_slot'] == 5 and first['from_slot'] == 2
    capture(archive, head)
    failed = cycle(job(archive, [head, high, late], RPCFailure(429)), 11200)
    assert failed['status'] == 'RETRY_PENDING' and failed['last_checked_at'] == first['last_checked_at']
    assert failed['through_slot'] == 5 and saved_reference(ledger.db, WALLET) == failed
    assert ledger.db.execute('SELECT count(*) FROM frank_reference').fetchone()[0] == 3
    resumed = job(archive, [head, high], [late], [low, two], [row(1)])
    assert resumed.tick(failed['next_retry_at']-1) == failed
    gap = cycle(resumed, failed['next_retry_at'])
    assert resumed.rpc.before == [None, high['signature'], late['signature'], two['signature']]
    assert gap['status'] == 'DIFFERENCES' and gap['issues'] == {'missing_both': 1}
    assert gap['through_slot'] == 5 and gap['checked'] == 5 and gap['new'] == 2
    assert gap['raw_verified'] == 4 and gap['raw_status'] == 'DIFFERENCES'
    assert ledger.db.execute('SELECT count(*) FROM frank_reference WHERE slot=3').fetchone()[0] == 2
    gone = cycle(job(archive, [head, high, low, two, row(1)]), 14000)
    assert gone['status'] == 'RETRY_PENDING' and gone['issues'] == gap['issues']
    assert gone['through_slot'] == 5 and gone['last_checked_at'] == gap['last_checked_at']
    capture(archive, late)
    outage = cycle(job(archive, RPCFailure(429)), 15000)
    assert outage['issues'] == gap['issues'] and outage['through_slot'] == 5
    repaired = cycle(job(archive, [head, high, late, low, two, row(1)]), 16000)
    assert repaired['status'] == repaired['raw_status'] == 'MATCHED'
    assert repaired['through_slot'] == 6 and repaired['raw_verified'] == 5 and repaired['new'] == 0
    assert repaired['independent_raw_status'] == 'NOT_CHECKED'
    assert ledger.cursor(WALLET) == cursor
    assert not any(ledger.db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('signals','outbox'))


@pytest.mark.parametrize('damage', ['missing', 'truncated', 'hash', 'duplicate', 'symlink'])
def test_missing_or_damaged_archive_cannot_remain_green_or_clear_on_failure(archive, damage):
    path = capture(archive, row(2))
    page = [row(2), row(1)]
    assert cycle(job(archive, page))['raw_status'] == 'MATCHED'
    original = path.read_bytes()
    path.unlink()
    if damage == 'truncated':
        path.write_bytes(original[:-4])
    elif damage == 'hash':
        path.write_bytes(gzip.compress(b'{"extra":1,' + gzip.decompress(original)[1:]))
    elif damage == 'duplicate':
        path.write_bytes(gzip.compress(b'{"slot":2,' + gzip.decompress(original)[1:]))
    elif damage == 'symlink':
        other = path.with_suffix('.other')
        other.write_bytes(original)
        path.symlink_to(other)
    bad = cycle(job(archive, page), 11000)
    assert bad['status'] == bad['raw_status'] == 'DIFFERENCES'
    assert bad['raw_verified'] == 0 and bad['raw_checked'] == 1
    assert bad['issues'] == {'raw_missing' if damage == 'missing' else 'raw_invalid': 1}
    path.unlink(missing_ok=True)
    path.write_bytes(original)
    assert cycle(job(archive, RPCFailure(429)), 12000)['issues'] == bad['issues']
    repaired = cycle(job(archive, page), 13000)
    assert repaired['issues'] == {} and repaired['raw_status'] == 'MATCHED'


@pytest.mark.parametrize('change', [
    lambda tx: tx.update(transactionIndex=1),
    lambda tx: tx.update(transactionIndex=True),
    lambda tx: tx.update(blockTime=1),
    lambda tx: tx['meta'].update(err='AccountInUse'),
    lambda tx: tx['transaction'].update(signatures=[row(3)['signature']]),
    lambda tx: tx['transaction']['message'].update(accountKeys=[]),
])
def test_matching_ledger_digest_cannot_certify_a_different_body(archive, change):
    capture(archive, row(2), change)
    result = cycle(job(archive, [row(2), row(1)]))
    assert result['issues'] == {'raw_invalid': 1} and result['raw_verified'] == 0


def test_sparse_rotation_resumes_at_a_real_signature_and_finds_older_late_row(archive):
    ledger, _ = archive
    # The last row of a page is a fence. The slot after it need not exist.
    rows = [row(n, n*100) for n in range(9, 2, -1)] + [row(2), row(1)]
    for item in rows[:-1]:
        capture(archive, item)
    first = cycle(job(archive, rows, ceiling=910, overlap=2))
    assert first['through_slot'] == 900
    head = rows[:3]
    rotated = cycle(job(archive, head, rows[2:5], ceiling=920, overlap=2), 11000)
    assert rotated['status'] == 'MATCHED'
    assert (rotated['older_from_slot'], rotated['older_through_slot']) == (501, 799)
    retry = cycle(job(archive, head, RPCFailure(429), ceiling=930, overlap=2), 12000)
    assert retry['reason'] == 'RATE_LIMITED'
    assert retry['older_from_slot'] == rotated['older_from_slot']
    late = row(10, 450)
    resumed = job(archive, head, [rows[4], late, rows[5]], rows[6:], ceiling=930, overlap=2)
    gap = cycle(resumed, retry['next_retry_at'])
    assert resumed.rpc.before == [None, row(6)['signature'], row(4)['signature']]
    assert gap['status'] == 'DIFFERENCES' and gap['issues'] == {'missing_both': 1}
    assert gap['older_through_slot'] == 599 and gap['older_from_slot'] == 2
    assert gap['raw_status'] == 'DIFFERENCES'
    assert gap['new'] == 1 and gap['checked'] == len(rows)
    capture(archive, late)
    wrapped = job(archive, head, rows[2:5], ceiling=940, overlap=2)
    fixed = cycle(wrapped, 13000)
    assert wrapped.rpc.before == [None, row(8)['signature']]
    assert fixed['status'] == fixed['raw_status'] == 'MATCHED'
    assert fixed['raw_verified'] == fixed['raw_checked'] < fixed['checked']
    assert ledger.db.execute('SELECT first_issue FROM frank_reference WHERE slot=450').fetchone()[0] == 'missing_both'


def test_partial_boundary_is_a_receipt_but_does_not_certify_the_whole_slot(archive):
    # A new low-index row can also arrive in the previous rotating fence's slot.
    rows = [row(n, n*100) for n in range(9, 2, -1)] + [row(2), row(1)]
    for item in rows[:-1]:
        capture(archive, item)
    cycle(job(archive, rows, ceiling=910, overlap=2))
    lower = row(10, 550)
    partial = cycle(job(archive, rows[:3], [*rows[2:4], lower], ceiling=920, overlap=2), 11000)
    assert partial['issues'] == {'missing_both': 1} and partial['older_from_slot'] == 551
    capture(archive, lower)
    same_slot = row(11, 600, transactionIndex=5)
    older = job(archive, rows[:3], [same_slot, lower, rows[4]], rows[5:8], ceiling=930, overlap=2)
    gap = cycle(older, 12000)
    assert gap['status'] == 'DIFFERENCES' and gap['issues'] == {'missing_both': 1}
    assert gap['older_through_slot'] == 599
    assert gap['new'] == 1 and gap['raw_verified'] == gap['raw_checked']-1


def test_legacy_match_starts_raw_check_on_upgrade_without_bypassing_retry(archive):
    ledger, _ = archive
    capture(archive, row(2))
    page = [row(2), row(1)]
    old = cycle(create(ledger, Source(page)))
    for k in ('from_slot', 'older_from_slot', 'older_through_slot', 'raw_status',
              'raw_checked', 'raw_verified', 'independent_raw_status'):
        del old[k]
    ledger.db.execute('UPDATE frank_reference_state SET summary=?', (json.dumps(old),))
    pending = saved_reference(ledger.db, WALLET)
    assert pending['status'] == 'RETRY_PENDING' and pending['through_slot'] == 2
    assert create(ledger, Source(page)).tick(10001) == pending
    failed = cycle(job(archive, RPCFailure(429)), 10001)
    assert failed['reason'] == 'RATE_LIMITED' and failed['next_retry_at'] < old['next_retry_at']
    resumed = job(archive, page)
    assert resumed.tick(failed['next_retry_at']-1) == failed and resumed.worker is None
    recovered = cycle(resumed, failed['next_retry_at'])
    assert recovered['status'] == recovered['raw_status'] == 'MATCHED'
    assert job(archive, page).tick(recovered['next_retry_at']-1) == recovered


def test_local_only_keeps_proven_window_but_does_not_starve_older_checks(archive):
    ledger, _ = archive
    rows = [row(n, n*100) for n in range(9, 2, -1)] + [row(2), row(1)]
    for item in rows[:-1]:
        capture(archive, item)
    first = cycle(job(archive, rows, ceiling=910, overlap=2))
    extra, late = row(11, 250), row(10, 450)
    capture(archive, extra)
    head = rows[:3]
    partial = cycle(job(archive, head, rows[2:5], ceiling=920, overlap=2), 11000)
    assert partial['reason'] == 'LOCAL_ONLY' and partial['issues'] == {'local_only': 1}
    retry = cycle(job(archive, head, RPCFailure(429), ceiling=930, overlap=2), 12000)
    assert retry['reason'] == 'RATE_LIMITED' and retry['issues'] == partial['issues']
    resumed = job(archive, head, [rows[4], late, rows[5]], rows[6:], ceiling=930, overlap=2)
    gap = cycle(resumed, retry['next_retry_at'])
    assert resumed.rpc.before == [None, row(6)['signature'], row(4)['signature']]
    assert gap['status'] == 'RETRY_PENDING' and gap['reason'] == 'LOCAL_ONLY'
    assert gap['issues'] == {'local_only': 1, 'missing_both': 1}
    for name in ('last_checked_at', 'through_slot', 'finalized_slot', 'older_from_slot'):
        assert gap[name] == first[name]
    capture(archive, late)
    wrapped = job(archive, head, rows[2:5], ceiling=940, overlap=2)
    assert cycle(wrapped, 13000)['issues'] == gap['issues']
    assert wrapped.rpc.before == [None, row(8)['signature']]
    again = job(archive, head, [rows[4], late, rows[5]], ceiling=950, overlap=2)
    assert cycle(again, 14000)['issues'] == gap['issues']
    repaired = job(archive, head, [rows[5], rows[6], extra], [row(2), row(1)], ceiling=960, overlap=2)
    result = cycle(repaired, 15000)
    assert result['status'] == result['raw_status'] == 'MATCHED' and not result['issues']


@pytest.mark.parametrize('damage', [
    {'raw_checked': 0}, {'raw_verified': True}, {'raw_verified': 0},
    {'raw_status': 'DIFFERENCES'}, {'independent_raw_status': 'MATCHED'},
    {'from_slot': 9}, {'older_from_slot': 3}, {'older_through_slot': 5},
])
def test_restart_rejects_unproven_archival_or_interval_claims(archive, damage):
    ledger, _ = archive
    capture(archive, row(2))
    page = [row(2), row(1)]
    first = cycle(job(archive, page))
    first.update(damage)
    ledger.db.execute('UPDATE frank_reference_state SET summary=?', (json.dumps(first),))
    resumed = job(archive, page)
    pending = resumed.tick(10001)
    assert pending == saved_reference(ledger.db, WALLET)
    assert pending['status'] == 'RETRY_PENDING' and pending['through_slot'] == 2
    assert pending.get('raw_status') != 'MATCHED' and not resumed.rpc.before
    recovered = cycle(resumed, pending['next_retry_at'])
    assert recovered['status'] == recovered['raw_status'] == 'MATCHED'


def test_checking_keeps_only_the_last_proven_windows_and_body_counts(archive):
    from mission_agent.signals.independent_recheck import reference_progress
    rows = [row(n) for n in range(8, 0, -1)]
    for item in rows[:-1]:
        capture(archive, item)
    cycle(job(archive, rows, overlap=2))
    previous = cycle(job(archive, rows[:3], rows[2:5], overlap=2), 11000)
    checking = reference_progress(previous, dict(status='CHECKING', check_started_at=12000,
                                                 raw_verified=999, older_from_slot=1))
    for k in ('last_checked_at', 'through_slot', 'finalized_slot', 'from_slot', 'older_from_slot',
              'older_through_slot', 'raw_status', 'raw_checked', 'raw_verified',
              'independent_raw_status', 'reference', 'checked', 'issues', 'next_retry_at'):
        assert checking[k] == previous[k]
