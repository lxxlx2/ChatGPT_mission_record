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

PUBLIC = urlsplit(RPC).hostname
INTERVAL = 600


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


class IndependentRecheck:
    """Only the scanner thread touches SQLite. Network failures are isolated from polling."""
    def __init__(self, db, wallet, start, primary, *, rpc=None):
        host = (urlsplit(primary).hostname or '').lower().rstrip('.')
        if not host or host in (PUBLIC, 'api.mainnet-beta.solana.com'):
            raise ValueError('DISTINCT_SOURCE_REQUIRED')
        if not _slot(start) or not start:
            raise ValueError('AUDITED_ANCHOR_REQUIRED')
        self.db, self.wallet, self.rpc = db, wallet, rpc or SolanaRPC(endpoint=RPC)
        self.worker = None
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

    def _compare(self, state, now, ceiling, rows):
        db, wallet, anchor = self.db, self.wallet, state['anchor']
        if ceiling < state['ceiling']:
            raise ValueError('SOURCE_BEHIND')
        # Reject a partial public list. Neither local table defines the expected set.
        local_only = set()
        for table in ('signatures','signature_detections'):
            local_only.update(sig for sig, in db.execute(
                f'SELECT signature FROM {table} WHERE wallet=? AND slot BETWEEN ? AND ?',
                (wallet,anchor,ceiling)) if sig not in rows)
        # Revisit unresolved receipts and detect later deletion of an already matched row.
        history = db.execute("""SELECT r.signature,r.slot,r.block_time,r.tx_index,r.tx_err,r.issue
             FROM frank_reference r LEFT JOIN signatures s USING(wallet,signature)
             LEFT JOIN signature_detections d USING(wallet,signature)
             WHERE r.wallet=? AND (r.slot>=? OR r.issue IS NOT NULL
               OR s.signature IS NULL OR d.signature IS NULL)""", (wallet,anchor))
        checks, unresolved = rows.copy(), {}
        for old in history:
            sig = old[0]
            if old[1] >= anchor and rows.get(sig) != old[1:5]:
                raise ValueError('PUBLIC_OVERLAP_CHANGED')
            checks[sig] = old[1:5]
            if local_only and old['issue']:
                unresolved[sig] = old['issue']
        issues = Counter()
        added = 0
        for sig, ref in checks.items():
            problem = unresolved.get(sig) or _issue(db, wallet, sig, ref)
            if problem:
                issues[problem] += 1
            inserted = db.execute("""INSERT INTO frank_reference VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(wallet,signature) DO NOTHING""",
                (wallet,sig,*ref,problem,problem,now)).rowcount
            if not inserted:
                changed = db.execute("""UPDATE frank_reference SET issue=?,first_issue=coalesce(first_issue,?)
                    WHERE wallet=? AND signature=? AND slot=? AND block_time=? AND tx_index=? AND tx_err=?""",
                    (problem,problem,wallet,sig,*ref)).rowcount
                if changed != 1:
                    raise ValueError('PUBLIC_IDENTITY_CHANGED')
            elif ref[0] > state['seed']:
                added += 1
        # Keep the newest unsettled slots in the following scan even if both tables are idle.
        head = max([anchor] + [slot for slot,at,_,_ in rows.values() if at <= now-SETTLE_SECONDS])
        if local_only:
            # Record independently observed gaps even while the source is missing
            # other local rows, but never certify the disputed interval.
            issues['local_only'] = len(local_only)
            return dict(status='RETRY_PENDING', issues=dict(issues), through_slot=anchor,
                        source=PUBLIC, reason='LOCAL_ONLY', next_retry_at=now+INTERVAL)
        return dict(status='DIFFERENCES' if issues else 'MATCHED', issues=dict(issues),
                    reference=len(rows), new=added, last_checked_at=now, finalized_slot=ceiling,
                    through_slot=head, source=PUBLIC, next_retry_at=now+INTERVAL)

    def _fetch(self, anchor, size):
        try:
            self.result = _window(self.rpc, self.wallet, anchor, size)
        except Exception as exc:
            # Transport messages can contain credentials. Never publish the message.
            self.result = type(exc).__name__

    def tick(self, now):
        now = int(now)
        state = self._state()
        summary = _summary(self.db, state)
        if now < state['due']:
            return summary
        if self.worker is None:
            count = self.db.execute('SELECT count(*) FROM signatures WHERE wallet=? AND slot>=?',
                                    (self.wallet,state['anchor'])).fetchone()[0]
            worker = threading.Thread(target=self._fetch,
                args=(state['anchor'],min(1000,max(4,count+3))), daemon=True)
            worker.start()
            self.worker = worker
        elif not self.worker.is_alive():
            return self._finish(state, summary, now)
        return dict(summary, status='CHECKING')

    def _finish(self, state, summary, now):
        result, self.worker = self.result, None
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
            summary.update(status='RETRY_PENDING', reason=reason, next_retry_at=retry)
            self.db.execute("""UPDATE frank_reference_state SET due=?,failures=failures+1,
                            summary=? WHERE wallet=?""", (retry,json.dumps(summary),self.wallet))
        return summary
