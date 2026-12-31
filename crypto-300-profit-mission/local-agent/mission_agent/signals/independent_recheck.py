"""Frank's second finalized index. No model, detection, mail or live cursor writes."""
from collections import Counter
import json
import sqlite3
import threading
from urllib.parse import urlsplit

from ..db.connection import transaction
from ..frank.rpc import RPC, SolanaRPC
from .reconciliation import SHA256, _base58_size, _matches, _object, _slot
from .scanner_recheck import SETTLE_SECONDS
from .scan_health import REFERENCE_INTERVAL as INTERVAL

PUBLIC = urlsplit(RPC).hostname
# RPC retries can take just over 120 s. Bound inactivity, not page count.
IDLE_TIMEOUT = 180


def _window(rpc, wallet, floor, limit):
    """Cross the *whole* prior head slot even on short pages and sparse wallets."""
    ceiling = rpc.call('getSlot', [{'commitment': 'finalized'}])
    if not _slot(ceiling) or ceiling < floor:
        raise ValueError('SOURCE_BEHIND')
    opts = {'commitment': 'finalized', 'limit': limit}
    records, seen, positions = {}, set(), set()
    last = None
    while True:
        batch = rpc.call('getSignaturesForAddress', [wallet, opts.copy()])
        if not isinstance(batch, list) or not 0 < len(batch) <= limit:
            raise ValueError('INCOMPLETE_WINDOW')
        for item in batch:
            if not isinstance(item, dict):
                raise ValueError('INVALID_ROW')
            sig, slot, at, index, err = (item[k] for k in
                ('signature','slot','blockTime','transactionIndex','err'))
            if (not _base58_size(sig, 64) or not _slot(slot) or not _slot(index)
                    or not _slot(at) or at == 0 or item.get('confirmationStatus') != 'finalized'
                    or (err is not None and not (isinstance(err, (dict, str)) and err))):
                raise ValueError('INVALID_ROW')
            if (sig in seen or (slot, index) in positions or
                    (last and (slot > last[0] or (slot == last[0] and (at != last[1] or index >= last[2]))))):
                raise ValueError('CONFLICTING_PAGE')
            if slot < floor:
                if not any(r[0] == floor for r in records.values()):
                    raise ValueError('MISSING_ANCHOR')
                return ceiling, records
            seen.add(sig)
            positions.add((slot,index))
            last = slot, at, index
            if slot <= ceiling:
                records[sig] = slot, at, index, json.dumps(err, sort_keys=True, allow_nan=False)
        opts['before'] = batch[-1]['signature']


def _issue(db, wallet, sig, ref):
    ledger = db.execute('SELECT * FROM signatures WHERE wallet=? AND signature=?',
                        (wallet,sig)).fetchone()
    detection = db.execute('SELECT * FROM signature_detections WHERE wallet=? AND signature=?',
                           (wallet,sig)).fetchone()
    if not ledger and not detection:
        return 'missing_both'
    for name, item in (('ledger',ledger), ('detection',detection)):
        if not item:
            return 'missing_' + name
        if (item['person_id'],item['slot'],item['block_time']) != ('frank',*ref[:2]):
            return name + '_metadata'
    if detection['state'] != 'CLASSIFIED_DURABLE':
        return 'detection_not_durable'
    body = _object(ledger['body']) or {}
    ev = body.get('evidence')
    if (not isinstance(ev, dict) or body.get('person_id') != 'frank'
            or any(obj.get(k) != ledger[k] for obj in (body,ev)
                   for k in ('wallet','signature','slot','block_time'))
            or 'tx_err' not in ev or json.dumps(ev['tx_err'],sort_keys=True) != ref[3]
            or not _matches(SHA256, ledger['raw_hash']) or ev.get('raw_transaction_sha256') != ledger['raw_hash']):
        return 'ledger_evidence'
    return None


_WINDOW = ('last_checked_at', 'through_slot', 'finalized_slot')


def _open_issues(db, wallet):
    return dict(db.execute("""SELECT issue, count(*) FROM frank_reference
        WHERE wallet=? AND issue IS NOT NULL GROUP BY issue""", (wallet,)))


def _completed(summary):
    issues = summary.get('issues')
    return (isinstance(issues, dict) and all(_slot(n) and n > 0 for n in issues.values())
            and summary.get('status') == ('DIFFERENCES' if issues else 'MATCHED')
            and all(_slot(summary.get(k)) and summary[k] > 0 for k in _WINDOW)
            and summary['through_slot'] <= summary['finalized_slot'])


def _summary(db, state):
    # Only the transactional columns schedule attempts and define the overlap.
    summary = _object(state['summary']) or {}
    # A corrupt timestamp or slot in the optional summary must not hold every
    # later comparison behind an impossible high-water mark after a restart.
    for field, limit in (('last_checked_at', state['due']), ('finalized_slot', state['ceiling'])):
        if not _slot(summary.get(field)) or summary[field] > limit:
            summary.pop(field, None)
    issues = _open_issues(db, state['wallet'])
    complete = (_completed(summary) and summary['issues'] == issues
                and summary['through_slot'] == state['anchor']
                and summary['finalized_slot'] == state['ceiling'])
    if not complete:
        if summary.get('status') == 'RETRY_PENDING':
            # A local-only dispute has no corresponding public receipt.
            pending = summary.get('issues')
            if isinstance(pending, dict) and _slot(pending.get('local_only')) and pending['local_only']:
                issues['local_only'] = pending['local_only']
            for key in _WINDOW:
                if not _slot(summary.get(key)):
                    summary.pop(key, None)
        else:
            summary = dict(status='RETRY_PENDING', reason='NO_VALID_SUMMARY')
        summary['issues'] = issues
    summary.update(source=PUBLIC, through_slot=state['anchor'], next_retry_at=state['due'])
    return summary


def saved_reference(db, wallet):
    """Read the last committed observation even when the worker cannot start."""
    state = db.execute('SELECT * FROM frank_reference_state WHERE wallet=?', (wallet,)).fetchone()
    return _summary(db, state) if state else {}


def reference_progress(previous, current):
    """Only a completed comparison covering the previous window supersedes it."""
    if current.get('status') in ('MATCHED', 'DIFFERENCES'):
        repeated = (current['status'] == previous.get('status')
                    and current.get('issues') == previous.get('issues'))
        if (_completed(current)
                and all(current[k] >= previous.get(k, 0) for k in _WINDOW)
                and (current['last_checked_at'] > previous.get('last_checked_at', 0) or repeated)):
            return current
        raise ValueError('INVALID_REFERENCE')
    result = dict(current)
    if current.get('status') == 'CHECKING' and previous.get('reason'):
        result.setdefault('reason', previous['reason'])
    for key in _WINDOW:
        if key in previous:
            result[key] = previous[key]
    if previous.get('issues'):
        issues = dict(result.get('issues') or {})
        for key, count in previous['issues'].items():
            issues[key] = max(count, issues.get(key, 0))
        result['issues'] = issues
    return result


class _Download(threading.Thread):
    """A late transport response can only populate its own discarded result."""
    def __init__(self, rpc, wallet, anchor, size, now):
        super().__init__(daemon=True)
        self.rpc, self.args = rpc, (wallet, anchor, size)
        self.started = self.poll_time = self.last_progress = now
        self.cancelled = threading.Event()
        self.result = 'SOURCE_UNAVAILABLE'

    def call(self, method, params):
        if self.cancelled.is_set():
            raise TimeoutError
        reply = self.rpc.call(method, params)
        # Stamp progress against the most recent Scanner poll. Discovering
        # a completed request hours later must not give it a fresh timestamp.
        self.last_progress = self.poll_time
        return reply

    def run(self):
        try:
            self.result = _window(self, *self.args)
        except Exception as exc:
            # Transport messages can contain credentials. Never publish the message.
            self.result = type(exc).__name__


def distinct_from_public(endpoint):
    """Reject both aliases of the public mainnet endpoint."""
    url = urlsplit(endpoint)
    host = (url.hostname or '').lower().rstrip('.')
    return bool(url.scheme == 'https' and host and host not in (PUBLIC, 'api.mainnet-beta.solana.com'))


class IndependentRecheck:
    """Only the scanner thread touches SQLite. Network failures are isolated from polling."""
    def __init__(self, db, wallet, start, primary, *, rpc=None):
        if not distinct_from_public(primary):
            raise ValueError('DISTINCT_SOURCE_REQUIRED')
        if not _slot(start) or not start:
            raise ValueError('AUDITED_ANCHOR_REQUIRED')
        self.db, self.wallet, self.rpc = db, wallet, rpc
        self.worker = self.retired = None
        with transaction(db):
            db.execute("""CREATE TABLE IF NOT EXISTS frank_reference_state(
                wallet TEXT PRIMARY KEY, seed INTEGER, anchor INTEGER, ceiling INTEGER,
                due INTEGER, failures INTEGER, summary TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS frank_reference(
                wallet TEXT, signature TEXT, slot INTEGER, block_time INTEGER, tx_index INTEGER,
                tx_err TEXT, issue TEXT, first_issue TEXT, seen INTEGER, PRIMARY KEY(wallet,signature),
                UNIQUE(wallet,slot,tx_index))""")
            db.execute("""INSERT OR IGNORE INTO frank_reference_state
                       VALUES(?,?,?,?,0,0,'{}')""", (wallet,start,start,start))
            if self._state()['seed'] != start:
                raise ValueError('AUDIT_SEED_CHANGED')

    def _state(self):
        return self.db.execute('SELECT * FROM frank_reference_state WHERE wallet=?',
                               (self.wallet,)).fetchone()

    def _review(self, state, now, ceiling, rows):
        """Compare the full durable set locally even when the public window is tiny."""
        db, wallet = self.db, self.wallet
        checks = dict(rows or {})
        prior = {}
        for old in db.execute("""SELECT signature,slot,block_time,tx_index,tx_err,issue
                                 FROM frank_reference WHERE wallet=?""", (wallet,)):
            sig, ref = old[0], old[1:5]
            if rows is not None:
                if ref[0] >= state['anchor'] and rows.get(sig) != ref:
                    raise ValueError('PUBLIC_OVERLAP_CHANGED')
                if sig in rows and rows[sig] != ref:
                    raise ValueError('PUBLIC_IDENTITY_CHANGED')
            checks[sig] = ref
            prior[sig] = old['issue']
        local_only = set()
        if rows is not None:
            for table in ('signatures','signature_detections'):
                local_only.update(sig for sig, in db.execute(
                    f'SELECT signature FROM {table} WHERE wallet=? AND slot BETWEEN ? AND ?',
                    (wallet,state['seed'],ceiling)) if sig not in checks)
        issues = Counter()
        added = 0
        for sig, ref in checks.items():
            # A disputed window can expose new local damage but cannot certify repairs.
            problem = _issue(db, wallet, sig, ref)
            if rows is None or local_only:
                problem = prior.get(sig) or problem
            if problem:
                issues[problem] += 1
            if sig not in prior:
                db.execute('INSERT INTO frank_reference VALUES(?,?,?,?,?,?,?,?,?)',
                           (wallet,sig,*ref,problem,problem,now))
                added += ref[0] > state['seed']
            elif prior[sig] != problem:
                db.execute("""UPDATE frank_reference SET issue=?,first_issue=coalesce(first_issue,?)
                              WHERE wallet=? AND signature=?""", (problem,problem,wallet,sig))
        if local_only:
            issues['local_only'] = len(local_only)
        return dict(issues), added, len(checks)

    def _compare(self, state, now, ceiling, rows):
        anchor = state['anchor']
        if ceiling < state['ceiling']:
            raise ValueError('SOURCE_BEHIND')
        issues, added, checked = self._review(state, now, ceiling, rows)
        # Keep the newest unsettled slots in the following scan even if both tables are idle.
        head = max([anchor] + [slot for slot,at,_,_ in rows.values() if at <= now-SETTLE_SECONDS])
        if issues.get('local_only'):
            return dict(status='RETRY_PENDING', issues=issues, through_slot=anchor,
                        checked=checked, source=PUBLIC, reason='LOCAL_ONLY', next_retry_at=now+INTERVAL)
        return dict(status='DIFFERENCES' if issues else 'MATCHED', issues=issues,
                    reference=len(rows), checked=checked, new=added, last_checked_at=now, finalized_slot=ceiling,
                    through_slot=head, source=PUBLIC, next_retry_at=now+INTERVAL)

    def tick(self, now):
        now = int(now)
        state = self._state()
        summary = _summary(self.db, state)
        if now < state['due']:
            return summary
        if self.worker is None:
            count = self.db.execute('SELECT count(*) FROM signatures WHERE wallet=? AND slot>=?',
                                    (self.wallet,state['anchor'])).fetchone()[0]
            worker = _Download(self.rpc or SolanaRPC(endpoint=RPC), self.wallet, state['anchor'],
                               min(1000,max(4,count+3)), now)
            worker.start()
            self.worker = worker
        else:
            worker = self.worker
            if now - worker.last_progress >= IDLE_TIMEOUT or worker.cancelled.is_set():
                worker.cancelled.set()
                if worker.is_alive():
                    # Permit a replacement while one timed-out socket drains,
                    # without accumulating an unbounded number of blocked threads.
                    if self.retired and self.retired.is_alive():
                        return dict(summary, status='RETRY_PENDING', reason='REFERENCE_TIMEOUT',
                                    check_started_at=worker.started)
                    self.retired = worker
                return self._finish(state, summary, now, 'REFERENCE_TIMEOUT')
            worker.poll_time = now
            if not worker.is_alive():
                return self._finish(state, summary, now, worker.result)
        return dict(summary, status='CHECKING', check_started_at=worker.started)

    def _finish(self, state, summary, now, result):
        self.worker = None
        try:
            if isinstance(result, str):
                raise ValueError(result)
            with transaction(self.db):
                candidate = reference_progress(summary, self._compare(state, now, *result))
                if candidate['status'] != 'RETRY_PENDING' and (
                        not _completed(candidate) or candidate['issues'] != _open_issues(self.db, self.wallet)
                        or candidate['finalized_slot'] != result[0] or candidate['last_checked_at'] != now):
                    raise ValueError('INVALID_REFERENCE')
                self.db.execute("""UPDATE frank_reference_state SET anchor=?,ceiling=?,due=?,
                    failures=0,summary=? WHERE wallet=?""",
                    (candidate['through_slot'],result[0],candidate['next_retry_at'],json.dumps(candidate),self.wallet))
            return candidate
        except (TypeError, ValueError, sqlite3.IntegrityError) as exc:
            reason = str(exc) if str(exc).replace('_','').isalpha() else 'INVALID_REFERENCE'
            retry = now + min(3600,120 * 2**min(5,state['failures']))
            with transaction(self.db):
                issues, _, checked = self._review(state, now, state['ceiling'], None)
                pending = dict(status='RETRY_PENDING', reason=reason, next_retry_at=retry,
                               issues=issues, checked=checked, source=PUBLIC)
                summary = reference_progress(summary, pending)
                self.db.execute("""UPDATE frank_reference_state SET due=?,failures=failures+1,
                                summary=? WHERE wallet=?""", (retry,json.dumps(summary),self.wallet))
        return summary
