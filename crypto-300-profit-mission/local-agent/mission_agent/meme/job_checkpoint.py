"""Private, foreground-only CA job recovery; this is not the RPC TTL cache.

Replay immutable logical reads to reconstruct the same analyzer, then continue
the missing suffix. Reserve each wire attempt durably before transport. A crash
can overcount an uncertain attempt, never create a fresh job budget. GET only
reads metadata; an explicit POST is required to resume.
"""
from __future__ import annotations

from contextlib import closing
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time

from .cluster import RPCError, RPCJobBudgetExceeded
from .public_pool_reads import OPENING_READS, opening_retry, paired_opening_failure
from .holder_ranks import INDEXED_HOLDER_METHOD, valid_enumeration_query, valid_indexed_holder_query

MAX_BYTES = 128 * 1024 * 1024
MAX_ENTRIES = 10000
NONRECOVERABLE = {
    'CA_CHECKPOINT_READ_SEQUENCE_CHANGED', 'CA_CHECKPOINT_READ_CHAIN_INVALID',
    'CA_CHECKPOINT_READ_INVALID', 'CA_CHECKPOINT_REPLAY_INCOMPLETE',
    'CA_CHECKPOINT_PAYLOAD_INVALID', 'CA_CHECKPOINT_SIZE_LIMIT',
    'CA_CHECKPOINT_ERROR_TYPE_UNSUPPORTED',
}


_TRANSIENT = {
    'HTTP_403', 'HTTP_408', 'HTTP_429', 'HTTP_500', 'HTTP_502', 'HTTP_503', 'HTTP_504',
    'RPC_RATE_LIMITED', 'RPC_-32005', 'TimeoutError', 'URLError', 'OSError',
}


def _interrupted_index(entries, index, fallback):
    """Only pair adjacent failed first pages for the same mint and slot."""
    if index <= 0 or not valid_enumeration_query(fallback):
        return False
    previous = entries[index - 1]
    request = previous['request']
    if (previous['outcome'] != 'ERROR' or request['channel'] != 'rpc'
            or request['operation'] != INDEXED_HOLDER_METHOD
            or previous['response']['code'] not in _TRANSIENT):
        return False
    params = request['args'][0]
    cfg = fallback[1]
    return (valid_indexed_holder_query(params) and 'pageKey' not in params
            and params['mint'] == cfg['filters'][-1]['memcmp']['bytes']
            and cfg.get('minContextSlot', params['slot']) == params['slot'])


class CheckpointError(RPCJobBudgetExceeded):
    """Fixed non-sensitive code; fail closed through analyzer budget handlers."""

    CODES = {
        'CA_CHECKPOINT_ALREADY_DONE', 'CA_CHECKPOINT_ALREADY_RUNNING', 'CA_CHECKPOINT_BUDGET_INVALID',
        'CA_CHECKPOINT_CLOCK_REGRESSION', 'CA_CHECKPOINT_ERROR_TYPE_UNSUPPORTED',
        'CA_CHECKPOINT_IDENTITY_INVALID', 'CA_CHECKPOINT_ID_INVALID', 'CA_CHECKPOINT_METADATA_INVALID',
        'CA_CHECKPOINT_PATH_UNSAFE', 'CA_CHECKPOINT_PAYLOAD_INVALID', 'CA_CHECKPOINT_PERMISSIONS_UNSAFE',
        'CA_CHECKPOINT_READ_CHAIN_INVALID', 'CA_CHECKPOINT_READ_INVALID', 'CA_CHECKPOINT_READ_SEQUENCE_CHANGED',
        'CA_CHECKPOINT_REPLAY_INCOMPLETE', 'CA_CHECKPOINT_SIZE_LIMIT', 'CA_CHECKPOINT_SOURCE_OR_CONFIG_CHANGED',
        'CA_CHECKPOINT_STORAGE_UNAVAILABLE', 'CA_CHECKPOINT_TIME_BUDGET_EXHAUSTED',
        'CA_CHECKPOINT_WIRE_BUDGET_EXHAUSTED', 'CA_CHECKPOINT_UNAVAILABLE',
        'CA_CHECKPOINT_READ_ONLY', 'CA_CHECKPOINT_HOLDER_PAGE_INTERRUPTED',
        'CA_CHECKPOINT_SOURCE_INTERRUPTED', 'CA_BASE_REPORT_CHANGED',
    }

    def __init__(self, code):
        super().__init__(code if isinstance(code, str) and code in self.CODES else 'CA_CHECKPOINT_UNAVAILABLE')


def canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (ValueError, TypeError, OverflowError) as exc:
        raise CheckpointError('CA_CHECKPOINT_PAYLOAD_INVALID') from exc


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _validate_limits(wire, seconds):
    """None explicitly removes that aggregate quota; finite legacy limits remain strict."""
    if wire is not None and (type(wire) is not int or wire <= 0):
        raise CheckpointError('CA_CHECKPOINT_BUDGET_INVALID')
    if seconds is not None and (isinstance(seconds, bool) or not isinstance(seconds, (int, float))
                                or not math.isfinite(seconds) or seconds <= 0):
        raise CheckpointError('CA_CHECKPOINT_BUDGET_INVALID')


def source_fingerprint():
    root = Path(__file__).resolve().parents[1]
    files = sorted(root.rglob('*.py'))
    return digest(canonical([(str(p.relative_to(root)), hashlib.sha256(p.read_bytes()).hexdigest()) for p in files]))


class _ReadLog:
    """Keep immutable evidence on SQLite instead of retaining every payload in RAM."""
    def __init__(self, db, count):self.db,self.count=db,count
    def __len__(self):return self.count
    def __getitem__(self,index):
        if index<0:index+=self.count
        if not 0<=index<self.count:raise IndexError(index)
        row=self.db.execute('SELECT body,sha FROM reads WHERE seq=?',(index,)).fetchone()
        if row is None or digest(row[0])!=row[1]:raise CheckpointError('CA_CHECKPOINT_READ_CHAIN_INVALID')
        return json.loads(row[0])
    def __iter__(self):
        for index in range(self.count):yield self[index]
    def append(self,entry):self.count+=1
    def pop(self):
        entry=self[-1];self.count-=1;return entry
    def __eq__(self,other):
        return isinstance(other,list) and len(other)==self.count and all(a==b for a,b in zip(self,other))


class JobCheckpoint:
    @staticmethod
    def _path(root, job_id):
        if not isinstance(job_id, str) or re.fullmatch(r'[0-9a-f]{32}', job_id) is None:
            raise CheckpointError('CA_CHECKPOINT_ID_INVALID')
        path = root / (job_id + '.sqlite')
        if root.is_symlink() or path.is_symlink():
            raise CheckpointError('CA_CHECKPOINT_PATH_UNSAFE')
        if not path.is_file():
            raise FileNotFoundError('CA_CHECKPOINT_NOT_FOUND')
        if root.stat().st_mode & 0o077 or path.stat().st_mode & 0o077:
            raise CheckpointError('CA_CHECKPOINT_PERMISSIONS_UNSAFE')
        return path

    @staticmethod
    def _metadata(db, job_id):
        row = db.execute('SELECT body,sha FROM metadata WHERE id=1').fetchone()
        if not row or not isinstance(row[0], str) or digest(row[0]) != row[1]:
            raise CheckpointError('CA_CHECKPOINT_METADATA_INVALID')
        meta = json.loads(row[0])
        if not isinstance(meta, dict) or meta.get('version') != 1 or meta.get('job_id') != job_id:
            raise CheckpointError('CA_CHECKPOINT_IDENTITY_INVALID')
        return meta

    @classmethod
    def read_identity(cls, root, job_id):
        """Discovery only. A resume must still verify the entire read chain."""
        path = cls._path(Path(root), job_id)
        with closing(sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True)) as db:
            return cls._metadata(db, job_id)

    def __init__(self, root, job_id, *, readonly=False, clock=time.time):
        self.root, self.job_id, self.clock = Path(root), job_id, clock
        self.path = self._path(self.root, job_id)
        self.readonly, self.lock_fd, self.replayed, self.index = readonly, None, 0, 0
        self.fault = None
        try:
            self.db = sqlite3.connect(self.path.absolute().as_uri() + '?mode=ro', uri=True) if readonly else sqlite3.connect(self.path)
            self.db.execute('BEGIN')
            self.meta = self._metadata(self.db, job_id)
            # This dated prior is optional, never a source of current balances.
            # Keep it outside the frequently rewritten wire accounting row.
            self.opening_prior = None
            if 'opening_prior_sha256' in self.meta:
                row = self.db.execute('SELECT body FROM opening_prior WHERE id=1').fetchone()
                if not row or digest(row[0]) != self.meta['opening_prior_sha256']:
                    raise CheckpointError('CA_CHECKPOINT_METADATA_INVALID')
                self.opening_prior = json.loads(row[0])
            for key in ('wire_used', 'bytes_used', 'entry_count'):
                if type(self.meta.get(key)) is not int or self.meta[key] < 0:
                    raise CheckpointError('CA_CHECKPOINT_METADATA_INVALID')
            if 'wire_limit' not in self.meta or 'seconds_limit' not in self.meta:
                raise CheckpointError('CA_CHECKPOINT_BUDGET_INVALID')
            wire = self.meta['wire_limit']
            seconds = self.meta.get('seconds_limit')
            _validate_limits(wire, seconds)
            if wire is not None and self.meta['wire_used'] > wire:
                raise CheckpointError('CA_CHECKPOINT_BUDGET_INVALID')
            started, deadline = self.meta.get('started_at'), self.meta.get('deadline_at')
            if started is None:
                if deadline is not None or self.meta['wire_used']:
                    raise CheckpointError('CA_CHECKPOINT_BUDGET_INVALID')
            else:
                if isinstance(started, bool) or not isinstance(started, (int, float)) or not math.isfinite(started):
                    raise CheckpointError('CA_CHECKPOINT_BUDGET_INVALID')
                if seconds is None:
                    if deadline is not None:raise CheckpointError('CA_CHECKPOINT_BUDGET_INVALID')
                elif (isinstance(deadline, bool) or not isinstance(deadline, (int, float))
                      or not math.isfinite(deadline) or deadline != started + seconds):
                    raise CheckpointError('CA_CHECKPOINT_BUDGET_INVALID')
            self.unmetered = wire is None and seconds is None
            if not self.unmetered and (self.meta['bytes_used'] > MAX_BYTES or self.meta['entry_count'] > MAX_ENTRIES):
                raise CheckpointError('CA_CHECKPOINT_SIZE_LIMIT')
            head = '';count=0
            for seq, body, sha in self.db.execute('SELECT seq,body,sha FROM reads ORDER BY seq'):
                entry = json.loads(body)
                if seq != count or digest(body) != sha or entry.get('previous_sha') != head:
                    raise CheckpointError('CA_CHECKPOINT_READ_CHAIN_INVALID')
                count+=1
                head = sha
            if count != self.meta['entry_count'] or head != self.meta['head']:
                raise CheckpointError('CA_CHECKPOINT_READ_CHAIN_INVALID')
            self.entries = _ReadLog(self.db,count)
            self.db.commit()
        except BaseException:
            if hasattr(self, 'db'): self.db.close()
            raise

    @classmethod
    def create(cls, root, job, binding, budget, *, clock=time.time, opening_prior=None):
        _validate_limits(budget['max_wire_attempts'], budget['max_elapsed_seconds'])
        root = Path(root)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if root.is_symlink() or root.stat().st_mode & 0o077:
            raise CheckpointError('CA_CHECKPOINT_PATH_UNSAFE')
        job_id = job['job_id']
        if re.fullmatch(r'[0-9a-f]{32}', job_id) is None:
            raise CheckpointError('CA_CHECKPOINT_ID_INVALID')
        path = root / (job_id + '.sqlite')
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        now = clock()
        meta = {'version': 1, 'job_id': job_id, 'mint': job['mint'], 'preset': job['preset'],
                'created_at': job['created_at'], 'binding': binding, 'started_at': None, 'deadline_at': None,
                'wire_limit': budget['max_wire_attempts'], 'seconds_limit': budget['max_elapsed_seconds'],
                'wire_used': 0, 'cache_hits': 0, 'endpoint_calls': {}, 'endpoint_failures': {},
                'endpoint_last_at': {}, 'endpoint_cooldown_until': {},
                'bytes_used': 0, 'entry_count': 0, 'head': '', 'last_saved_at': now,
                'last_source_read_at': None, 'resume_count': 0, 'status': 'QUEUED'}
        for key in ('query_scope', 'focus_owner', 'base_job_id', 'base_report_sha256', 'wallet_pnl_version', 'opening_pool'):
            if key in job:
                meta[key] = job[key]
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE metadata(id INTEGER PRIMARY KEY,body TEXT NOT NULL,sha TEXT NOT NULL)')
            db.execute('CREATE TABLE reads(seq INTEGER PRIMARY KEY,body TEXT NOT NULL,sha TEXT NOT NULL)')
            db.execute('CREATE TABLE source_errors(id INTEGER PRIMARY KEY,body TEXT NOT NULL,sha TEXT NOT NULL)')
            if job.get('base_job_id') and (job.get('query_scope') == 'full' or job.get('opening_pool')):
                prior = canonical(opening_prior)  # null also freezes absence
                meta['opening_prior_sha256'] = digest(prior)
                db.execute('CREATE TABLE opening_prior(id INTEGER PRIMARY KEY,body TEXT NOT NULL)')
                db.execute('INSERT INTO opening_prior VALUES(1,?)', (prior,))
            body = canonical(meta)
            db.execute('INSERT INTO metadata VALUES(1,?,?)', (body, digest(body)))

    def close(self):
        try:self.db.close()
        finally:
            if self.lock_fd is not None:
                fcntl.flock(self.lock_fd, fcntl.LOCK_UN)
                os.close(self.lock_fd)
                self.lock_fd = None

    def _save_meta(self):
        body = canonical(self.meta)
        self.db.execute('UPDATE metadata SET body=?,sha=? WHERE id=1', (body, digest(body)))

    def check_binding(self, binding, budget=None):
        if (self.meta['binding'] != binding or (budget is not None and
            (self.meta['wire_limit'] != budget['max_wire_attempts'] or self.meta['seconds_limit'] != budget['max_elapsed_seconds']))):
            raise CheckpointError('CA_CHECKPOINT_SOURCE_OR_CONFIG_CHANGED')

    def _check_time(self):
        now = self.clock()
        if not math.isfinite(now) or now < self.meta['last_saved_at']:
            raise CheckpointError('CA_CHECKPOINT_CLOCK_REGRESSION')
        if self.meta['deadline_at'] is not None and now >= self.meta['deadline_at']:
            raise CheckpointError('CA_CHECKPOINT_TIME_BUDGET_EXHAUSTED')
        if self.fault:
            raise CheckpointError(self.fault)
        if self.meta.get('blocked_reason'):
            raise CheckpointError(self.meta['blocked_reason'])
        return now

    def begin(self, binding, budget=None):
        if self.readonly:raise CheckpointError('CA_CHECKPOINT_READ_ONLY')
        self.check_binding(binding, budget)
        lock = self.root / (self.job_id + '.lock')
        self.lock_fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.lock_fd); self.lock_fd = None
            raise CheckpointError('CA_CHECKPOINT_ALREADY_RUNNING')
        # Re-read after taking the lease. A second process may have completed
        # between our initial metadata read and this exclusive acquisition.
        fresh = JobCheckpoint(self.root, self.job_id, clock=self.clock)
        self.db.close()
        self.db, self.meta, self.entries = fresh.db, fresh.meta, fresh.entries
        self.check_binding(binding, budget)
        now = self._check_time()
        if self.meta['status'] == 'DONE':
            raise CheckpointError('CA_CHECKPOINT_ALREADY_DONE')
        with self.db:
            if self.meta['started_at'] is None:
                self.meta['started_at'] = now
                seconds = self.meta['seconds_limit']
                self.meta['deadline_at'] = None if seconds is None else now + seconds
            else:
                self.meta['resume_count'] += 1
                # Keep the successful prefix, source_errors and all wire reservations.
                # The terminal holder read may have exhausted two alternative routes.
                if 'retry_request' not in self.meta and self.entries and self.entries[-1]['outcome'] == 'ERROR':
                    last = self.entries.pop()
                    request = last['request']
                    if (request['channel'] == 'rpc' and request['operation'] == 'getProgramAccounts'
                            and _interrupted_index(self.entries, len(self.entries), request['args'][0])):
                        # Prefer the exact historical slot. When the fallback is
                        # unsupported, remember that receipt across interruptions.
                        if last['response']['code'] not in _TRANSIENT:
                            self.meta['unavailable_holder_fallback'] = {
                                'request': request, 'code': last['response']['code']}
                        last = self.entries.pop()
                    elif paired_opening_failure(self, request):
                        # Both attempts failed. Keep both error receipts but
                        # retry the exact logical read on the primary first.
                        last = self.entries.pop()
                    if last['request']['channel'] == 'rpc':
                        # Keep the exact cursor and parameters bound until the
                        # retry is journalled, even across another interruption.
                        self.meta['retry_request'] = last['request']
                    self.db.execute('DELETE FROM reads WHERE seq>=?', (len(self.entries),))
                    self.meta.update(entry_count=len(self.entries), head=last['previous_sha'])
            self.meta.update(status='RUNNING', last_saved_at=now)
            self._save_meta()

    def transport_budget(self):
        now = self._check_time()
        wire, deadline = self.meta['wire_limit'], self.meta['deadline_at']
        return {'max_wire_attempts': None if wire is None else max(1, wire - self.meta['wire_used']),
                'max_elapsed_seconds': None if deadline is None else deadline - now}

    def before_wire(self, endpoint_index):
        now = self._check_time()
        if self.meta['wire_limit'] is not None and self.meta['wire_used'] >= self.meta['wire_limit']:
            raise CheckpointError('CA_CHECKPOINT_WIRE_BUDGET_EXHAUSTED')
        with self.db:
            self.meta['wire_used'] += 1
            key = str(endpoint_index)
            counts = self.meta['endpoint_calls']
            counts[key] = counts.get(key, 0) + 1
            self.meta['endpoint_last_at'][key] = now
            self.meta['last_saved_at'] = now
            self._save_meta()

    def _append(self, request, outcome, response, started_at, transport_evidence=None):
        now = self._check_time()
        entry = {'request': request, 'outcome': outcome, 'response': response,
                 'started_at': started_at, 'finished_at': now, 'previous_sha': self.meta['head']}
        if transport_evidence is not None:
            entry['transport_evidence'] = transport_evidence()
        body = canonical(entry)
        size = len(body.encode()) * (2 if outcome == 'ERROR' else 1)
        if not self.unmetered and (self.meta['bytes_used'] + size > MAX_BYTES or len(self.entries) >= MAX_ENTRIES):
            raise CheckpointError('CA_CHECKPOINT_SIZE_LIMIT')
        if self.unmetered and shutil.disk_usage(self.root).free < size*3+1024*1024:
            raise CheckpointError('CA_CHECKPOINT_STORAGE_UNAVAILABLE')
        with self.db:
            self.db.execute('INSERT INTO reads VALUES(?,?,?)', (len(self.entries), body, digest(body)))
            if outcome == 'ERROR':
                self.db.execute('INSERT INTO source_errors(body,sha) VALUES(?,?)', (body, digest(body)))
            self.meta.pop('retry_request', None)
            self.meta.update(head=digest(body), entry_count=len(self.entries)+1,
                             bytes_used=self.meta['bytes_used']+size, last_saved_at=now,
                             last_source_read_at=now)
            self._save_meta()
        self.entries.append(json.loads(body))
        self.index += 1

    def invoke(self, channel, operation, args, kwargs, function, *, transport_evidence=None, restore_evidence=None):
        source_error = None
        try:
            self._check_time()
            request = json.loads(canonical({'channel': channel, 'operation': operation, 'args': args, 'kwargs': kwargs}))
            if self.index < len(self.entries):
                entry = self.entries[self.index]
                if entry['request'] != request:
                    raise CheckpointError('CA_CHECKPOINT_READ_SEQUENCE_CHANGED')
                self.index += 1; self.replayed += 1
                if restore_evidence is not None:
                    restore_evidence(entry.get('transport_evidence'))
                if entry['outcome'] == 'ERROR':
                    classes = {'RPCError': RPCError, 'TimeoutError': TimeoutError, 'ValueError': ValueError,
                               'RuntimeError': RuntimeError, 'OSError': OSError}
                    kind = classes.get(entry['response']['type'])
                    if kind is None:
                        raise CheckpointError('CA_CHECKPOINT_ERROR_TYPE_UNSUPPORTED')
                    source_error = kind(entry['response']['code'])
                    raise source_error
                if entry['outcome'] != 'OK':
                    raise CheckpointError('CA_CHECKPOINT_READ_INVALID')
                return json.loads(canonical(entry['response']))
            if 'retry_request' in self.meta and self.meta['retry_request'] != request:
                raise CheckpointError('CA_CHECKPOINT_READ_SEQUENCE_CHANGED')
            started = self.clock()
            try:
                result = function()
            except CheckpointError:
                raise
            except RPCJobBudgetExceeded:
                raise
            except Exception as exc:
                reason = str(exc)
                safe = reason if reason in _TRANSIENT or re.fullmatch(r'(?:HTTP_[0-9]{3}|RPC_-?[0-9]+|RPC_RATE_LIMITED|RPC_ENVELOPE_INVALID|RPC_POOL_RESPONSE_LIMIT|RPC_HOLDER_RANK_RESPONSE_LIMIT)', reason) else 'RECORDED_SOURCE_ERROR'
                self._append(request, 'ERROR', {'type': type(exc).__name__, 'code': safe}, started, transport_evidence)
                source_error = exc
                raise
            self._append(request, 'OK', result, started, transport_evidence)
            return json.loads(canonical(result))
        except CheckpointError as exc:
            self.fault = str(exc)
            raise
        except (sqlite3.Error, OSError) as exc:
            # TimeoutError/OSError from a recorded source read is not evidence
            # of failed checkpoint storage. Append/replay I/O still fails closed.
            if exc is source_error:
                raise
            self.fault = 'CA_CHECKPOINT_STORAGE_UNAVAILABLE'
            raise CheckpointError(self.fault) from exc

    def finish(self, status):
        with self.db:
            if status == 'ERROR' and self.fault in NONRECOVERABLE:
                self.meta['blocked_reason'] = self.fault
            self.meta.update(status=status, last_saved_at=max(self.clock(), self.meta['last_saved_at']))
            self._save_meta()

    def assert_can_publish(self):
        self._check_time()
        if self.index != len(self.entries) or 'retry_request' in self.meta:
            self.fault = 'CA_CHECKPOINT_REPLAY_INCOMPLETE'
            raise CheckpointError(self.fault)

    def public_job(self):
        wire = self.meta['wire_limit']
        available = self.meta['status'] != 'DONE' and (wire is None or self.meta['wire_used'] < wire)
        try: self._check_time()
        except CheckpointError: available = False
        lock = self.root / (self.job_id + '.lock')
        if lock.exists():
            fd = os.open(lock, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    available = False
            finally: os.close(fd)
        return {'job_id': self.job_id, 'mint': self.meta['mint'], 'preset': self.meta['preset'],
                'checkpoint_version': 1,
                'status': 'PAUSED', 'created_at': self.meta['created_at'],
                'started_at': self.meta['started_at'], 'finished_at': None, 'error': None,
                'progress': {'stage': 'PAUSED', 'source': 'SAVED_CA_CHECKPOINT'},
                'resume_available': available, 'restored_from_checkpoint': True,
                'remaining_wire_attempts': None if wire is None else wire-self.meta['wire_used'],
                'resume_deadline_at': self.meta['deadline_at']}

    def provenance(self):
        return {'version': 1, 'mode': 'RESUMED_HISTORICAL_JOB' if self.meta['resume_count'] else 'ORIGINAL_JOB',
                'source_epoch_started_at': self.meta['started_at'],
                'last_source_read_at': self.meta['last_source_read_at'],
                'resume_count': self.meta['resume_count'], 'replayed_logical_reads': self.replayed,
                'reserved_wire_attempts': self.meta['wire_used'],
                'aggregate_wire_limit': self.meta['wire_limit'],
                'aggregate_seconds_limit': self.meta['seconds_limit'],
                'secondary_reserved_wire_attempts': self.meta.get('secondary_rpc',{}).get('wire_used',0),
                'evidence_storage': 'SQLITE_LAZY_READ_LOG',
                'evidence_entry_limit': None if self.unmetered else MAX_ENTRIES,
                'evidence_bytes_limit': None if self.unmetered else MAX_BYTES,
                'reserved_attempts_include_uncertain_crash_outcomes': True,
                'original_deadline_at': self.meta['deadline_at'], 'rpc_cache_ttls_unchanged': True,
                'does_not_prove_current_balances_or_complete_history': True}


class CheckpointRPC:
    def __init__(self, checkpoint, rpc):
        self.checkpoint, self.rpc = checkpoint, rpc
        self.base_cache_hits = checkpoint.meta['cache_hits']
        self.base_failures = dict(checkpoint.meta['endpoint_failures'])
        self.base_batch_stats = dict(checkpoint.meta.get('transaction_batch_transport',{}))
        now, monotonic = checkpoint.clock(), rpc._monotonic()
        for key, value in checkpoint.meta['endpoint_last_at'].items():
            rpc._last_by_endpoint[rpc.endpoints[int(key)]] = monotonic - max(0, now-value)
        for key, value in checkpoint.meta['endpoint_cooldown_until'].items():
            rpc._cooldown_until[rpc.endpoints[int(key)]] = monotonic + max(0, value-now)
        rpc.before_wire = lambda endpoint: checkpoint.before_wire(rpc.endpoints.index(endpoint))
        rpc.transport_updated = self._store_transport

    def _store_transport(self):
        now, monotonic = self.checkpoint._check_time(), self.rpc._monotonic()
        with self.checkpoint.db:
            self.checkpoint.meta['cache_hits'] = self.base_cache_hits + self.rpc.cache_hits
            for endpoint, value in self.rpc.endpoint_failures.items():
                key = str(self.rpc.endpoints.index(endpoint))
                self.checkpoint.meta['endpoint_failures'][key] = self.base_failures.get(key, 0) + value
            for endpoint, value in self.rpc._last_by_endpoint.items():
                self.checkpoint.meta['endpoint_last_at'][str(self.rpc.endpoints.index(endpoint))] = now-max(0, monotonic-value)
            for endpoint, value in self.rpc._cooldown_until.items():
                self.checkpoint.meta['endpoint_cooldown_until'][str(self.rpc.endpoints.index(endpoint))] = now+max(0, value-monotonic)
            self.checkpoint.meta['last_saved_at'] = now
            stats=getattr(self.rpc,'transaction_batch_stats',{})
            if any(stats.values()) or self.base_batch_stats:
                self.checkpoint.meta['transaction_batch_transport']={k:self.base_batch_stats.get(k,0)+v for k,v in stats.items()}
            self.checkpoint._save_meta()

    def __getattr__(self, name):
        return getattr(self.rpc, name)

    def _next_request(self):
        index = self.checkpoint.index
        if index < len(self.checkpoint.entries):
            return self.checkpoint.entries[index]['request']
        return getattr(self.checkpoint, 'meta', {}).get('retry_request')

    @property
    def supports_indexed_holder_snapshot(self):
        if getattr(self.rpc,'supports_indexed_holder_snapshot',False) is not True:
            return False
        # An old checkpoint's next holder read stays on its saved route.
        request = self._next_request()
        return request is None or request['operation'] == INDEXED_HOLDER_METHOD

    @property
    def calls(self): return self.checkpoint.meta['wire_used']

    @property
    def endpoint_calls(self):
        return {self.rpc.endpoints[int(k)]: v for k, v in self.checkpoint.meta['endpoint_calls'].items()}

    @property
    def cache_hits(self): return self.checkpoint.meta['cache_hits']

    @property
    def endpoint_failures(self):
        return {self.rpc.endpoints[int(k)]: v for k, v in self.checkpoint.meta['endpoint_failures'].items()}

    def call(self, method, params, *, ttl=0):
        def read():
            try:
                return self.rpc.call(method, params, ttl=ttl)
            finally:
                self._store_transport()
        # Retain errors already followed by other reads in an older journal.
        # Only a failed new read can become the retry point for this run.
        fresh = self.checkpoint.index == len(self.checkpoint.entries)
        fallback = method == 'getProgramAccounts' and valid_enumeration_query(params)
        try:
            if fallback:
                saved = self.checkpoint.meta.get('unavailable_holder_fallback')
                if saved and saved['request'] == {
                        'channel': 'rpc', 'operation': method, 'args': [params], 'kwargs': {'ttl': ttl}}:
                    # The receipt remains in source_errors. No second wire read
                    # or duplicate charge for an already unsupported fallback.
                    if fresh and _interrupted_index(self.checkpoint.entries, self.checkpoint.index, params):
                        self.checkpoint.fault = 'CA_CHECKPOINT_SOURCE_INTERRUPTED'
                        raise CheckpointError(self.checkpoint.fault)
                    raise RPCError(saved['code'])
            return self.checkpoint.invoke('rpc', method, [params], {'ttl': ttl}, read)
        except RPCJobBudgetExceeded:
            raise
        except RPCError as exc:
            if method in OPENING_READS and str(exc) in {"HTTP_429", "RPC_RATE_LIMITED"}:
                recovered = opening_retry(self, method, params, ttl)
                if recovered is not None:
                    return recovered
            if method == "getProgramAccounts" and str(exc) in {"HTTP_429", "RPC_RATE_LIMITED", "RPC_HOLDER_RANK_RESPONSE_LIMIT"}:
                from .public_pool_reads import public_scan
                public_result = public_scan(self, params)
                if public_result is not None:
                    return public_result
            options = params[1] if isinstance(params, list) and len(params) == 2 else None
            continuation = isinstance(options, dict) and (
                (method == 'getProgramAccounts' and 'pageKey' in options)
                or (method == 'getSignaturesForAddress' and 'before' in options))
            # History and wallet balance reads are required for a complete
            # timeline. Keep nonessential failures (e.g. supply) independent.
            history = method in {'getTokenAccountsByOwner', 'getSignaturesForAddress', 'getTransaction'}
            transient = str(exc) in _TRANSIENT
            # The index gets a chance to fall back before pausing. Pool
            # discovery also uses GPA but is not a holder enumeration.
            interrupted = fresh and fallback and (transient or _interrupted_index(
                self.checkpoint.entries, self.checkpoint.index - 1, params))
            if fresh and (continuation or str(exc) == 'HTTP_401' or (history and transient) or interrupted):
                # invoke() has already committed the terminal source error.
                # A best-effort analyzer must not turn this into a DONE report.
                self.checkpoint.fault = 'CA_CHECKPOINT_SOURCE_INTERRUPTED'
                raise CheckpointError(self.checkpoint.fault) from exc
            raise

    def last_read_finished_at(self):
        return self.checkpoint.entries[self.checkpoint.index - 1]['finished_at']

    @property
    def transaction_batch_stats(self):
        return dict(self.checkpoint.meta.get('transaction_batch_transport',{}))

    def can_read_optional(self, method, params, *, ttl):
        """Keep a newly added read from replacing the next entry in an older journal."""
        request = self._next_request()
        return request is None or request == {
            'channel': 'rpc', 'operation': method, 'args': [params], 'kwargs': {'ttl': ttl}}

    def replays_request(self, method, params, *, ttl):
        expected = {'channel': 'rpc', 'operation': method, 'args': [params], 'kwargs': {'ttl': ttl}}
        return self._next_request() == expected

    def replays_transaction(self,signature,*,ttl):
        from .transaction_batch import OPTIONS
        return self.replays_request('getTransaction', [signature, OPTIONS], ttl=ttl)

    def prefetch_transactions(self,signatures,*,ttl):
        # A plan can include signatures beyond an early cutoff. During replay,
        # only actual calls consume the saved sequence; plan the next page once
        # the prefix is exhausted.
        if self._next_request() is not None:
            return
        self.rpc.prefetch_transactions(signatures,ttl=ttl)

    def assert_can_publish(self):
        self.rpc.assert_can_publish()
        self.checkpoint.assert_can_publish()


class CheckpointSecondaryRPC:
    """Capture the independent provider without mixing its counters with primary.

    Raw results and safe transport state are part of the same read hash chain.
    Replay restores per-read diagnostics without sending another source request.
    """
    def __init__(self, checkpoint, rpc):
        self.checkpoint, self.rpc = checkpoint, rpc
        default = {'wire_used': 0, 'cache_hits': 0, 'endpoint_calls': {},
                   'endpoint_failures': {}, 'endpoint_last_at': {},
                   'endpoint_cooldown_until': {}, 'last_source_error': None}
        self.state = checkpoint.meta.setdefault('secondary_rpc', default)
        self._validate(self.state)
        self.base_cache_hits = self.state['cache_hits']
        self.base_failures = dict(self.state['endpoint_failures'])
        self.replay_state = None
        now, mono = checkpoint.clock(), rpc._monotonic()
        for key, value in self.state['endpoint_last_at'].items():
            rpc._last_by_endpoint[rpc.endpoints[int(key)]] = mono-max(0, now-value)
        for key, value in self.state['endpoint_cooldown_until'].items():
            rpc._cooldown_until[rpc.endpoints[int(key)]] = mono+max(0, value-now)
        rpc.before_wire = self._before_wire
        rpc.transport_updated = self._store_transport

    def _validate(self, state):
        if not isinstance(state, dict):raise CheckpointError('CA_CHECKPOINT_METADATA_INVALID')
        for key in ('wire_used', 'cache_hits'):
            if type(state.get(key)) is not int or state[key]<0:raise CheckpointError('CA_CHECKPOINT_METADATA_INVALID')
        for field in ('endpoint_calls','endpoint_failures','endpoint_last_at','endpoint_cooldown_until'):
            values=state.get(field)
            if not isinstance(values,dict):raise CheckpointError('CA_CHECKPOINT_METADATA_INVALID')
            for key,value in values.items():
                if (not isinstance(key,str) or not key.isdigit() or int(key)>=len(self.rpc.endpoints)
                    or isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0):
                    raise CheckpointError('CA_CHECKPOINT_METADATA_INVALID')
        code=state.get('last_source_error')
        if code is not None and not self._safe_code(code):raise CheckpointError('CA_CHECKPOINT_METADATA_INVALID')

    @staticmethod
    def _safe_code(code):
        return isinstance(code,str) and bool(re.fullmatch(
            r'(?:HTTP_[0-9]{3}|RPC_-?[0-9]+|RPC_RATE_LIMITED|RPC_ENVELOPE_INVALID|RPC_POOL_RESPONSE_LIMIT|RPC_HOLDER_RANK_RESPONSE_LIMIT|RPC_ERROR|TimeoutError|URLError|OSError|ValueError|JSONDecodeError)',code))

    def _before_wire(self, endpoint):
        now=self.checkpoint._check_time()
        with self.checkpoint.db:
            key=str(self.rpc.endpoints.index(endpoint))
            self.state['wire_used']+=1
            self.state['endpoint_calls'][key]=self.state['endpoint_calls'].get(key,0)+1
            self.state['endpoint_last_at'][key]=now
            self.checkpoint.meta['last_saved_at']=now
            self.checkpoint._save_meta()

    def _store_transport(self):
        now,mono=self.checkpoint._check_time(),self.rpc._monotonic()
        with self.checkpoint.db:
            self.state['cache_hits']=self.base_cache_hits+self.rpc.cache_hits
            for endpoint,value in self.rpc.endpoint_failures.items():
                key=str(self.rpc.endpoints.index(endpoint))
                self.state['endpoint_failures'][key]=self.base_failures.get(key,0)+value
            for endpoint,value in self.rpc._last_by_endpoint.items():
                self.state['endpoint_last_at'][str(self.rpc.endpoints.index(endpoint))]=now-max(0,mono-value)
            for endpoint,value in self.rpc._cooldown_until.items():
                self.state['endpoint_cooldown_until'][str(self.rpc.endpoints.index(endpoint))]=now+max(0,value-mono)
            code=self.rpc.last_wire_error_code
            self.state['last_source_error']=code if self._safe_code(code) else None
            self.checkpoint.meta['last_saved_at']=now
            self.checkpoint._save_meta()

    def _restore(self, state):
        self._validate(state)
        self.replay_state=json.loads(canonical(state))
        self.rpc.last_wire_error_code=state['last_source_error']

    def __getattr__(self, name):return getattr(self.rpc,name)

    @property
    def calls(self):return (self.replay_state or self.state)['wire_used']

    @property
    def cache_hits(self):return (self.replay_state or self.state)['cache_hits']

    def call(self, method, params, *, ttl=0, validate=None):
        def read():
            self.replay_state=None
            try:
                result = self.rpc.call(method, params, ttl=ttl)
                if validate is not None:
                    validate(result)
                return result
            finally:self._store_transport()
        return self.checkpoint.invoke('secondary_rpc',method,[params],{'ttl':ttl},read,
                                      transport_evidence=lambda:json.loads(canonical(self.state)),
                                      restore_evidence=self._restore)


class CheckpointClient:
    def __init__(self, checkpoint, client, channel):
        self.checkpoint, self.client, self.channel = checkpoint, client, channel

    def _call(self, method, *args):
        # An older journal already recorded the same request before routing was
        # mint-bound. Consume its original arguments when replaying that entry.
        saved_args=args
        if method in {"collect","collect_origin"} and self.checkpoint.index < len(self.checkpoint.entries):
            request=self.checkpoint.entries[self.checkpoint.index]["request"]
            hints=args[-1]
            if isinstance(hints,dict) and "verified_pump_mint" in hints:
                previous={k:v for k,v in hints.items() if k!="verified_pump_mint"}
                legacy=[*args[:-1],previous]
                if request=={"channel":self.channel,"operation":method,"args":legacy,"kwargs":{}}:
                    saved_args=legacy
        return self.checkpoint.invoke(self.channel, method, saved_args, {}, lambda: getattr(self.client, method)(*args))

    def token_snapshot(self, mint): return self._call('token_snapshot', mint)
    def pool_snapshot(self, mint, pool, quote): return self._call('pool_snapshot', mint, pool, quote)
    def collect(self, mint, market): return self._call('collect', mint, market)

    @property
    def collect_origin(self):
        # Keep optional capability checks valid for older narrative clients.
        if not callable(getattr(self.client, 'collect_origin', None)):
            raise AttributeError('collect_origin')
        return lambda mint, metadata, market: self._call('collect_origin', mint, metadata, market)
