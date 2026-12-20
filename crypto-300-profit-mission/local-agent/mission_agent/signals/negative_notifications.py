"""Read-only check for an independently established no-notification window.

The caller validates the policy and derives expected_signals from raw inputs.
Without a parent signal, an outbox or mail row has no signature. Report those
rows once for the snapshot instead of guessing which transaction caused them.
"""
from collections import Counter, defaultdict

from ..hashing import digest


_REQUIRED = {
    'signatures': 'wallet signature person_id alert_state body',
    'signals': 'signal_id person_id signal_type stage content_hash body',
    'outbox': 'signal_id channel',
    'email_content': 'signal_id',
    'gmail_delivery': 'signal_id message_type delivery_mode',
    'v1_evaluations': 'signature person_id body',
}
_OPTIONAL = {
    'v1_superseded_evaluations': 'signature person_id body',
    'v1_recovered_stages': 'trigger_signature',
}
_TOTALS = ('signal_count','local_count','gmail_count','content_count','delivery_count')
_MULTIPLE = 'FRANK_MULTIPLE_SIGNAL'


def _schema(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    missing = []
    for table, columns in {**_REQUIRED, **_OPTIONAL}.items():
        if table in _OPTIONAL and table not in tables:
            continue
        if not set(columns.split()).issubset(r[1] for r in db.execute(f'PRAGMA table_info({table})')):
            missing.append(table)
    return tables, missing


def _report(rows, issues, incomplete=False):
    counts = {name: 0 for name in ('MATCH','UNKNOWN','CONFLICT', *_TOTALS)}
    for row in rows.values():
        counts[row['status']] += 1
        for key in _TOTALS:
            counts[key] += row[key]
    if counts['CONFLICT'] or (issues and not incomplete):
        status = 'GAPS'
    elif incomplete or counts['UNKNOWN'] or not rows:
        status = 'PARTIAL'
    else:
        status = 'MATCHED_WITHIN_SUPPLIED_WINDOW'
    return dict(status=status, rows=list(rows.values()), counts=counts, issues=dict(issues))


def audit_notifications(db, reference):
    """Compare all negative expectations. No Gmail client or mail content is read."""
    from .reconciliation import _base58_size, _object, _matches, SHA256, SIGNAL_TYPES

    rows = {tx['signature']: dict(signature=tx['signature'], status='MATCH',
                                 reasons=[], **dict.fromkeys(_TOTALS,0))
            for tx in reference['transactions']}
    issues = Counter()
    tables, missing = _schema(db)
    for table in missing:
        issues['MISSING_SCHEMA_' + table.upper()] += 1
    if (len(rows) != len(reference['transactions']) or not rows
            or any(tx.get('expected_signals') != [] for tx in reference['transactions'])):
        issues['EXPLICIT_NEGATIVE_WINDOW_REQUIRED'] += 1
    if issues:
        for row in rows.values():
            row.update(status='UNKNOWN', reasons=['NOTIFICATION_AUDIT_INCOMPLETE'])
        return _report(rows, issues, incomplete=True)

    def conflict(sig, reason, count=None):
        row = rows[sig]
        row['status'] = 'CONFLICT'
        if reason not in row['reasons']:
            row['reasons'].append(reason)
        if count:
            row[count] += 1

    person = reference['person_id']
    claims = defaultdict(set)
    for sig in rows:
        entries = db.execute('SELECT person_id,alert_state,body FROM signatures '
                             'WHERE wallet=? AND signature=? LIMIT 2', (reference['wallet'],sig)).fetchall()
        if not entries:
            rows[sig].update(status='UNKNOWN', reasons=['NO_LEDGER_RECORD'])
            continue
        if len(entries) != 1 or entries[0]['person_id'] != person:
            conflict(sig,'LEDGER_OWNER_CONFLICT')
        for entry in entries:
            body = _object(entry['body']) or {}
            ids = body.get('signal_ids')
            if body.get('v1_evaluation') or body.get('v1_leg_evaluations'):
                conflict(sig, 'UNEXPECTED_EMBEDDED_EVALUATION')
            if entry['alert_state'] != 'NO':
                conflict(sig,'LEDGER_ALERT_STATE')
            if not isinstance(ids, list):
                rows[sig]['reasons'].append('LEDGER_LINKS_UNAVAILABLE')
                if rows[sig]['status']=='MATCH':
                    rows[sig]['status']='UNKNOWN'
            elif ids:
                conflict(sig,'LEDGER_SIGNAL_LINK')
                for sid in ids:
                    if _matches(SHA256,sid):
                        claims[sid].add(sig)

    def triggers(body):
        return {value for key in ('triggering_signature','latest_trade_signature')
                if _base58_size(value := body.get(key),64)}

    parents = {}
    for entry in db.execute('SELECT signal_id,person_id,signal_type,stage,content_hash,body FROM signals'):
        sid = entry['signal_id']
        body = _object(entry['body'],canonical=True) or {}
        keys = triggers(body)
        linked = rows.keys() & keys
        # A passive receipt cannot be the latest buy. That reference alone
        # does not make it the trigger of another signature's notification.
        latest_buy = body.get('latest_buy_signature')
        if _base58_size(latest_buy, 64) and latest_buy in rows:
            conflict(latest_buy, 'FALSE_LATEST_BUY')
        if not keys:
            issues['UNBOUND_SIGNAL'] += 1
        if sid in parents:
            issues['DUPLICATE_SIGNAL_ID'] += 1
        parents[sid] = entry['signal_type']
        if len(keys) != 1 or not _matches(SHA256,sid) or (
                entry['person_id'] != body.get('person_id') or body.get('signal_id') != sid
                or body.get('signal_type') != entry['signal_type']
                or SIGNAL_TYPES.get(entry['signal_type']) != entry['stage']
                or body.get('stage') != entry['stage'] or digest(body) != entry['content_hash']):
            issues['INVALID_SIGNAL_BINDING'] += 1
        for sig in linked:
            conflict(sig,'UNEXPECTED_SIGNAL','signal_count')
            claims[sid].add(sig)

    # A blocked stage may have been replaced with an eligible emission under
    # the same id. Never attach the later emission's mail to that prior event.
    for table in ('v1_evaluations','v1_superseded_evaluations'):
        if table not in tables:
            continue
        for entry in db.execute(f'SELECT signature,person_id,body FROM {table}'):
            sig = entry['signature']
            body = _object(entry['body'])
            if body is None:
                if sig in rows:
                    conflict(sig,'UNREADABLE_EVALUATION')
                continue
            if body.get('kind')=='BUY_DELIVERY_BLOCKED':
                archived = body.get('signal')
                nested = _object(archived.get('body')) if isinstance(archived,dict) else None
                affected = triggers(nested or {}) | {sig}
                for trigger in rows.keys() & affected:
                    conflict(trigger,'ARCHIVED_BLOCKED_SIGNAL','signal_count')
                if not any(_base58_size(key,64) for key in affected):
                    issues['UNBOUND_BLOCKED_SIGNAL'] += 1
            elif sig in rows:
                # Both a trade and the hourly check are owned by an active
                # signature, even if neither stage reaches its threshold.
                conflict(sig, 'EVALUATION_SIGNAL_LINK' if body.get('signal_ids') else 'UNEXPECTED_EVALUATION')
    if 'v1_recovered_stages' in tables:
        for sig, in db.execute('SELECT trigger_signature FROM v1_recovered_stages'):
            if sig in rows:
                conflict(sig,'RECOVERED_STAGE')

    channels = set()
    for sid, channel in db.execute('SELECT signal_id,channel FROM outbox'):
        if sid not in parents:
            issues['ORPHAN_OUTBOX'] += 1
        if channel not in ('local','gmail') or (channel=='gmail' and parents.get(sid) != _MULTIPLE):
            issues['INVALID_CHANNEL'] += 1
        if (sid,channel) in channels:
            issues['DUPLICATE_OUTBOX'] += 1
        channels.add((sid,channel))
        for sig in claims.get(sid,()):
            field = {'local':'local_count','gmail':'gmail_count'}.get(channel)
            conflict(sig,'UNEXPECTED_OUTBOX',field)

    for table, field in (('email_content','content_count'), ('gmail_delivery','delivery_count')):
        seen = set()
        columns = 'signal_id,message_type,delivery_mode' if table=='gmail_delivery' else 'signal_id'
        for entry in db.execute(f'SELECT {columns} FROM {table}'):
            sid = entry['signal_id']
            if (table=='gmail_delivery' and entry['message_type']=='TEST_GMAIL_DELIVERY'
                    and entry['delivery_mode']=='TEST' and isinstance(sid,str) and sid.startswith('test-')):
                continue
            if sid in seen:
                issues['DUPLICATE_' + table.upper()] += 1
            seen.add(sid)
            if parents.get(sid) != _MULTIPLE or (sid,'gmail') not in channels:
                issues['ORPHAN_' + table.upper()] += 1
            for sig in claims.get(sid,()):
                conflict(sig,'UNEXPECTED_' + table.upper(),field)
    return _report(rows,issues)
