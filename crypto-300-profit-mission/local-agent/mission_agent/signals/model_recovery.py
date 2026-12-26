"""V1 prefix fencing and isolated reconstruction. No RPC, gate or delivery access."""
from collections import defaultdict
from contextlib import closing, nullcontext
from graphlib import CycleError, TopologicalSorter
from itertools import groupby
from pathlib import Path
import gzip
import hashlib
import zlib
import json
import sqlite3
from types import SimpleNamespace

from ..db.connection import transaction
from ..hashing import digest
from .classifier import classify, event_trades, transaction_market_trades
from .engine import Engine, _CATEGORY_WAIT
from .policy import POLICY_SHA256


class _Unresolved(ValueError):
    pass


def _clock(db):
    row = db.execute("SELECT value FROM v1_meta WHERE key='last_time'").fetchone()
    return int(row[0]) if row else None


def _pending(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'signature_detections' not in tables:
        return []
    failed = ""
    if 'scanner_receipts' in tables:
        failed = """AND NOT EXISTS (SELECT 1 FROM scanner_receipts r
                    WHERE r.wallet=d.wallet AND r.signature=d.signature
                    AND r.slot=d.slot AND r.chain_state='FAILED')"""
    return db.execute("SELECT d.* FROM signature_detections d WHERE d.state='RAW_PENDING' " + failed).fetchall()


def hold_pending(db):
    """Fence an interrupted scanner batch before any retry can clear its gap.

    Called on a raw miss and on entry to a new wallet batch. Also works
    before Engine initialization and inside the scanner's own transaction.
    """
    with nullcontext() if db.in_transaction else transaction(db):
        gaps = _pending(db)
        if not gaps:
            return 0
        db.execute("""CREATE TABLE IF NOT EXISTS v1_held(
            wallet TEXT,signature TEXT,PRIMARY KEY(wallet,signature))""")
        db.executemany("INSERT OR IGNORE INTO v1_held VALUES(?,?)", map(_identity,gaps))
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='v1_seen' AND type='table'").fetchone():
            db.execute("""INSERT OR IGNORE INTO v1_held
                SELECT s.wallet,s.signature FROM signatures s LEFT JOIN v1_seen v USING(wallet,signature)
                WHERE v.signature IS NULL""")
        return len(gaps)


def _identity(row):
    return row['wallet'], row['signature']


def _verified_raw(row):
    # A quarantined trade becomes a model input only if the archived
    # transaction still matches the immutable ledger identity.
    try:
        raw = json.loads(gzip.decompress(Path(row["raw_reference"]).read_bytes()))
        payload = json.dumps(raw,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    except (OSError, ValueError, TypeError, EOFError, zlib.error):
        raise _Unresolved('RECOVERY_RAW_UNAVAILABLE') from None
    if (hashlib.sha256(payload).hexdigest() != row['raw_hash']
            or raw.get("transaction",{}).get("signatures",[])[:1] != [row['signature']]
            or raw.get("slot") != row["slot"] or raw.get("blockTime") != row["block_time"]):
        raise _Unresolved('RECOVERY_RAW_CONFLICT')
    return raw


def _target_account(row,trade):
    raw = _verified_raw(row)
    accounts = raw['transaction']['message']['accountKeys']
    indices = {balance.get('accountIndex') for field in ('preTokenBalances','postTokenBalances')
               for balance in raw['meta'].get(field,[]) if balance.get('owner')==row['wallet']
               and balance.get('mint')==trade['mint']}
    if len(indices)==1:
        i = indices.pop()
        if type(i) is int and 0<=i<len(accounts):
            address = accounts[i].get('pubkey') if isinstance(accounts[i],dict) else accounts[i]
            if address:
                return address
    raise _Unresolved('SAME_SLOT_ACCOUNT_UNKNOWN')


def _unpack(row, scope=None):
    event = json.loads(row['body'])
    if event.get('classification_reason') == 'LATE_ACTIVE_TRADE_REVIEW':
        original = event.get('late_trade_evidence') or {}
        if original.get('classification') != 'ACTIVE_TRADE':
            raise _Unresolved('LATE_EVIDENCE_INCOMPLETE')
        event.update({k: original.get(k) for k in ('classification','classification_reason','trade','trade_legs')})
        if scope is None or any((row['person_id'],t['mint']) in scope for t in event_trades(event)):
            proof = classify(row['signature'],_verified_raw(row),row['wallet'])
            if proof['classification']!='ACTIVE_TRADE' or event_trades(event)!=event_trades(proof):
                raise _Unresolved('RECOVERY_TRADE_CONFLICT')
    trades = transaction_market_trades(event) if event.get('classification') == 'ACTIVE_TRADE' else []
    if scope is not None:
        trades = [t for t in trades if (row['person_id'], t['mint']) in scope]
    if trades:
        if any(event.get(k) != row[k] for k in ('wallet', 'signature', 'slot', 'block_time')):
            raise _Unresolved('TRADE_IDENTITY_MISMATCH')
        if not all(type(row[k]) is int and row[k] > 0 for k in ('slot','block_time')):
            raise _Unresolved('TRADE_TIME_UNKNOWN')
    return row, trades


def _keys(items):
    return {(row['person_id'], t['mint']) for row, trades in items for t in trades}


def _ordered(items):
    """Only dependent trades need a proven order. Never use signature as trade order."""
    previous = 0
    for _, group in groupby(sorted(items, key=lambda x: x[0]['slot']), key=lambda x: x[0]['slot']):
        block = list(group)
        times = {row['block_time'] for row, trades in block if trades}
        if len(times) > 1 or (times and min(times) < previous):
            raise _Unresolved('TRADE_CLOCK_CONFLICT')
        if times:
            previous = min(times)
        dependencies = TopologicalSorter()
        by_mint = defaultdict(list)
        for i, (row, trades) in enumerate(block):
            dependencies.add(i)
            for trade in trades:
                by_mint[row['person_id'],trade['mint']].append((i,trade))
        for group in by_mint.values():
            # An instruction sequence already orders swaps inside one
            # signature. Only *different* signatures need balance ordering.
            if len({i for i, _ in group}) < 2:
                continue
            if len({block[i][0]['wallet'] for i,_ in group}) != 1:
                raise _Unresolved('SAME_SLOT_WALLET_ORDER_UNKNOWN')
            # Referenced balances are not full wallet balances. An exact chain
            # for the same target token account can order this slot only.
            if len({_target_account(block[i][0],trade) for i,trade in group}) != 1:
                raise _Unresolved('SAME_SLOT_ACCOUNT_UNKNOWN')
            edges = {}
            for i, trade in group:
                before, after = trade.get('referenced_pre_raw'), trade.get('referenced_post_raw')
                if (not str(before).isdigit() or not str(after).isdigit() or before in edges
                        or int(after)-int(before) != int(trade['token_amount_raw']) * (1 if trade['direction']=='BUY' else -1)):
                    raise _Unresolved('SAME_SLOT_ORDER_UNKNOWN')
                edges[before] = after,i
            start = set(edges) - {after for after,_ in edges.values()}
            if len(start) != 1:
                raise _Unresolved('SAME_SLOT_ORDER_UNKNOWN')
            cursor, prior = start.pop(), None
            while cursor in edges:
                cursor, current = edges.pop(cursor)
                if prior is not None and prior != current:
                    dependencies.add(current,prior)
                prior = current
            if edges:
                raise _Unresolved('SAME_SLOT_ORDER_UNKNOWN')
        try:
            yield from (block[i] for i in dependencies.static_order())
        except CycleError:
            raise _Unresolved('SAME_SLOT_ORDER_CONFLICT') from None


class _Replay(Engine):
    """Evaluate the same rules, recording consumed stages but no notification."""
    def _emit(self, s, at, stage, active_signature=None):
        sid = digest(dict(policy_id=self.policy['policy_id'], policy_hash=POLICY_SHA256,
                          person_id=s['person_id'], mint=s['mint'], episode_id=s['episode_id'],
                          signal_type=stage['signal_type'], stage=stage['stage']))
        flag = 'accumulation_emitted' if stage['signal_type']=='FRANK_ACCUMULATION_SIGNAL' else 'multiple_emitted'
        s[flag] = True
        self.db.execute('INSERT OR IGNORE INTO v1_recovered_stages VALUES(?,?)',
                        (sid,s['events'][-1]['signature']))


def _replay(engine, items, horizon, shadow):
    db = engine.db
    shadow.row_factory = sqlite3.Row
    for table in ('signatures', 'signals', 'outbox'):
        shadow.execute(db.execute("SELECT sql FROM sqlite_master WHERE name=?", (table,)).fetchone()[0])
    replay = _Replay(SimpleNamespace(db=shadow), engine.policy)
    last = _clock(db)
    # Copy the trusted prefix directly. Only rewind person/Mint pairs whose
    # new events predate the current model clock (including the same slot).
    rewind = _keys([(r,t) for r,t in items if last is not None and r['block_time'] <= last])
    history = []
    incoming = {_identity(r) for r,_ in items}
    for person in {p for p,_ in rewind}:
        for row in db.execute("""SELECT s.* FROM signatures s JOIN v1_seen v USING(wallet,signature)
                WHERE s.person_id=? AND (json_extract(s.body,'$.classification')='ACTIVE_TRADE'
                OR json_extract(s.body,'$.classification_reason')='LATE_ACTIVE_TRADE_REVIEW')""", (person,)):
            if _identity(row) not in incoming:
                entry = _unpack(row,rewind)
                if entry[1]:
                    history.append(entry)
    available = defaultdict(set)
    for row,trades in history+items:
        for trade in trades:
            available[row['person_id'],trade['mint']].add(row['signature'])
    for key in rewind:
        state = engine._state(*key)
        required = {ev['signature'] for ev in state['events']} if state else set()
        required.update(r[0] for r in db.execute(
            'SELECT signature FROM v1_evaluations WHERE person_id=? AND mint=?',key))
        if not required <= available[key]:
            raise _Unresolved('RECOVERY_PREFIX_INCOMPLETE')
    ordered = list(_ordered(history + items))

    def apply(row, trades):
        # Only the private shadow sees restored legs. Never overwrite the
        # original classification, raw hash, receipt or signal links.
        event = json.loads(row['body'])
        event.update(classification='ACTIVE_TRADE',trade=None,trade_legs=trades)
        replay.process({**dict(row),'body':json.dumps(event)})

    for row, trades in ordered:
        if last is not None and row['block_time'] <= last:
            apply(row,trades)
    if last is not None:
        replay.tick(last)
    for state in db.execute("SELECT * FROM v1_states"):
        if (state['person_id'],state['mint']) not in rewind:
            shadow.execute("INSERT INTO v1_states VALUES(?,?,?)",tuple(state))
    for row, trades in ordered:
        if last is None or row['block_time'] > last:
            apply(row,trades)
    if horizon is not None:
        replay.tick(horizon)

    # One outer IMMEDIATE transaction protects the read version and the switch.
    for key in rewind:
        args = ' WHERE person_id=? AND mint=?'
        db.execute('INSERT INTO v1_superseded_evaluations SELECT * FROM v1_evaluations'+args,key)
        db.execute('DELETE FROM v1_evaluations'+args,key)
        db.execute('DELETE FROM v1_episodes'+args,key)
        db.execute('DELETE FROM v1_states'+args,key)
        db.execute("""INSERT OR REPLACE INTO v1_recovered_stages
            SELECT signal_id,json_extract(body,'$.triggering_signature') FROM signals
            WHERE person_id=? AND mint=? AND json_extract(body,'$.delivery_scope_reason')=?""", (*key,_CATEGORY_WAIT))
    for table, width in [('v1_states',3), ('v1_episodes',3), ('v1_evaluations',7), ('v1_recovered_stages',2)]:
        verb = 'REPLACE' if table=='v1_states' else 'IGNORE'
        db.executemany(f"INSERT OR {verb} INTO {table} VALUES("+','.join('?'*width)+')',
                       shadow.execute('SELECT * FROM '+table))
    if _clock(shadow) is not None:
        db.execute("INSERT OR REPLACE INTO v1_meta VALUES('last_time',?)",(str(_clock(shadow)),))


def _prepare(engine, until):
    db = engine.db
    with transaction(db):
        gaps = _pending(db)
        pending = len(gaps)
        last = _clock(db)
        limit = until
        if gaps:
            if any(type(r[k]) is not int or r[k] <= 0 for r in gaps for k in ('block_time','slot')):
                limit = None
            else:
                limit = min([r['block_time'] - 1 for r in gaps] + ([until] if until is not None else []))
        rows = db.execute("""SELECT s.* FROM signatures s LEFT JOIN v1_seen v USING(wallet,signature)
            WHERE v.signature IS NULL ORDER BY s.slot,s.signature""").fetchall()
        # Compatibility: earlier versions marked a late active signature
        # seen without ever applying its quarantined legs to the model.
        late = db.execute("""SELECT s.* FROM signatures s JOIN v1_seen v USING(wallet,signature)
            LEFT JOIN v1_recovered_late l USING(wallet,signature)
            WHERE l.signature IS NULL AND s.alert_reason='LATE_ACTIVE_TRADE_REVIEW'""").fetchall()
        if pending:
            db.executemany("INSERT OR IGNORE INTO v1_held VALUES(?,?)", map(_identity,gaps+rows+late))
        if pending and (limit is None or (last is not None and last > limit)):
            return [], dict(status='RAW_PENDING',processed=0,raw_pending=pending,recovered=0,safe_until=limit)
        boundary = min((r['slot'] for r in gaps),default=None)
        def eligible(r):
            if pending and (r['block_time'] is None or r['slot'] is None or r['slot'] >= boundary):
                return False
            return limit is None or r['block_time'] is None or r['block_time'] <= limit
        ready = [r for r in rows+late if eligible(r)]
        held = {tuple(r) for r in db.execute('SELECT wallet,signature FROM v1_held')}
        archived = [r for r in ready if json.loads(r['body']).get('classification_reason')=='LATE_ACTIVE_TRADE_REVIEW']
        historical = held | set(map(_identity,archived))
        entries = [_unpack(r) for r in ready]
        # A pre-upgrade missing raw can also arrive as an ordinary durable
        # trade. Do not append it after an already processed later trade.
        for r,trades in entries:
            if not trades or last is None or r['block_time'] > last or _identity(r) in historical:
                continue
            if db.execute("""SELECT 1 FROM signatures s JOIN v1_seen v USING(wallet,signature)
                       WHERE s.person_id=? AND s.slot>=? AND json_extract(s.body,'$.classification')='ACTIVE_TRADE'
                       LIMIT 1""",(r['person_id'],r['slot'])).fetchone():
                historical.add(_identity(r))
        through = max((r['slot'] for r in ready if _identity(r) in historical), default=None)
        recover = [r for r in ready if pending or _identity(r) in historical or
                   (through is not None and r['slot'] is not None and r['slot']<=through)]
        recovered = set(map(_identity,recover))
        model = [(r,t) for r,t in entries if t]
        replay = [(r,t) for r,t in model if _identity(r) in recovered]
        live = [(r,t) for r,t in model if _identity(r) not in recovered]
        ordered = [r for r,_ in _ordered(live)]
        passive = [r for r,t in entries if not t and _identity(r) not in recovered]
        if pending or recovered:
            # A first live buy may itself tick the model. Consume prior
            # deferred timers, including one exactly at that buy's time.
            horizon = min((r['block_time'] for r,_ in live),default=limit)
            if replay or (horizon is not None and (last is None or horizon > last)):
                with closing(sqlite3.connect(':memory:', isolation_level=None)) as shadow:
                    _replay(engine, replay, horizon, shadow)
            db.executemany('INSERT OR IGNORE INTO v1_seen VALUES(?,?)',recovered)
            db.executemany('INSERT OR IGNORE INTO v1_recovered_late VALUES(?,?)',map(_identity,archived))
            db.executemany('DELETE FROM v1_held WHERE wallet=? AND signature=?',recovered)
        if not pending:
            db.execute('DELETE FROM v1_held WHERE NOT EXISTS (SELECT 1 FROM signatures s '
                       'WHERE s.wallet=v1_held.wallet AND s.signature=v1_held.signature)')
        return ordered+passive,dict(status='RAW_PENDING' if pending else 'CURRENT', processed=len(recovered),
                                   raw_pending=pending,recovered=len(replay),safe_until=limit)


def drain_guarded(engine, *, until):
    try:
        live, status = _prepare(engine,until)
    except _Unresolved as exc:
        return dict(status='RECOVERY_REQUIRED',processed=0,raw_pending=len(_pending(engine.db)),
                    recovered=0,safe_until=None,reason=str(exc))
    for row in live:
        engine.process(row)
    status['processed'] += len(live)
    if status['status']=='CURRENT':
        if until is not None:
            engine.tick(until)
        if engine.keyless_categories and not status['recovered']:
            with transaction(engine.db):
                engine._resolve_category_waits()
        status['safe_until'] = _clock(engine.db)
    return status
