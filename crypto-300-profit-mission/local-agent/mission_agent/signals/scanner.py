"""Finalized catch-up, independent of notification, Git transport and GPT."""
import gzip,json,time,hashlib,re,zlib
from pathlib import Path
from ..frank.rpc import RPCFailure, SolanaRPC
from ..frank.archive import publish
from ..hashing import digest
from .classifier import classify, event_trades
from .route_buy import route_buy
from .scan_health import poll_iso, safe_error

def _validated_transaction_bytes(tx, signature, slot):
    if not isinstance(tx,dict):
        raise ValueError('CHAIN_TRANSACTION_INVALID')
    if type(tx.get('slot')) is not int or tx['slot']!=slot:
        raise ValueError('CHAIN_SLOT_CONFLICT')
    transaction=tx.get('transaction')
    signed=transaction.get('signatures') if isinstance(transaction,dict) else None
    # Solana uses the first signature as the transaction ID.
    if not isinstance(signed,list) or not signed or signed[0]!=signature:
        raise ValueError('CHAIN_SIGNATURE_CONFLICT')
    try:
        return json.dumps(tx,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    except (ValueError,TypeError):
        raise ValueError('CHAIN_TRANSACTION_INVALID') from None

class WalletRPC(SolanaRPC):
    def __init__(self,wallet,**kwargs):super().__init__(**kwargs);self.wallet=wallet
    def signatures(self,before=None,limit=1000):
        opts={'commitment':'finalized','limit':limit}
        if before:opts['before']=before
        value=self.call('getSignaturesForAddress',[self.wallet,opts])
        if not isinstance(value,list):raise ValueError('INVALID_SIGNATURE_LIST')
        return value

    def finalized_clock(self):
        slot=self.call('getSlot',[{'commitment':'finalized'}]);at=self.call('getBlockTime',[slot])
        if type(slot) is not int or type(at) is not int:raise ValueError('FINALIZED_CLOCK_UNAVAILABLE')
        return {'slot':slot,'block_time':at}

def _chain_state(row):
    """A list item is never positive buy evidence. Only a finalized, well-formed
    transaction failure can rule out an unobserved swap before the raw arrives."""
    if row.get('confirmationStatus') != 'finalized' or 'err' not in row:
        return 'UNKNOWN'
    err = row['err']
    if err is None:
        return 'SUCCEEDED'
    if isinstance(err, str) and err in {
        'AccountInUse', 'AccountNotFound', 'InsufficientFundsForFee', 'BlockhashNotFound',
        'AlreadyProcessed', 'InvalidAccountForFee', 'InvalidAccountIndex', 'InvalidProgramForExecution',
    }:
        return 'FAILED'
    if isinstance(err, dict) and set(err) == {'InstructionError'}:
        pair = err['InstructionError']
        if isinstance(pair, list) and len(pair) == 2 and type(pair[0]) is int and 0 <= pair[0] <= 255:
            code = pair[1]
            if ((isinstance(code, str) and code in {
                    'GenericError','InvalidArgument','InvalidInstructionData','InvalidAccountData',
                    'AccountDataTooSmall','InsufficientFunds','IncorrectProgramId','MissingRequiredSignature',
                    'AccountAlreadyInitialized','UninitializedAccount','NotEnoughAccountKeys',
                    'ComputationalBudgetExceeded','ProgramFailedToComplete','InvalidSeeds',
                    })
                    or (isinstance(code, dict) and set(code) == {'Custom'}
                        and type(code['Custom']) is int and 0 <= code['Custom'] < 2**32)):
                return 'FAILED'
    return 'UNKNOWN'


def _record_attempt(db, wallet, row):
    identity = wallet, row['signature'], row['slot']
    db.execute("""
        INSERT INTO scanner_receipts(wallet,signature,slot,chain_state,attempts,last_attempt)
        VALUES(?,?,?,?,1,?)
        ON CONFLICT(wallet, signature) DO UPDATE SET
          attempts=attempts+1, last_attempt=excluded.last_attempt,
          chain_state=CASE WHEN scanner_receipts.slot!=excluded.slot THEN 'CONFLICT'
            WHEN excluded.chain_state='UNKNOWN' THEN chain_state
            WHEN chain_state IN ('UNKNOWN',excluded.chain_state) THEN excluded.chain_state
            ELSE 'CONFLICT' END
    """, (*identity, _chain_state(row), time.time()))
    return db.execute("SELECT chain_state FROM scanner_receipts WHERE wallet=? AND signature=?",
                      identity[:2]).fetchone()[0]


class _MissingRaw(ValueError):
    pass


class Scanner:
    def __init__(self,ledger,wallets,raw_root,rpcs=None,*,mode='SHADOW',guarded=False):
        self.ledger,self.wallets,self.raw_root=ledger,wallets,Path(raw_root)
        self.mode=mode
        self.guarded = guarded
        ledger.db.execute("""CREATE TABLE IF NOT EXISTS scanner_receipts(
            wallet TEXT, signature TEXT, slot INTEGER, chain_state TEXT NOT NULL,
            attempts INTEGER NOT NULL, last_attempt REAL NOT NULL, PRIMARY KEY(wallet,signature))""")
        self._late_review_counts = {}
        ledger.db.execute('CREATE TABLE IF NOT EXISTS signature_detections(wallet TEXT,signature TEXT,person_id TEXT,slot INTEGER,block_time INTEGER,seen_at REAL,state TEXT,PRIMARY KEY(wallet,signature))')
        if 'person_id' not in {r[1] for r in ledger.db.execute('PRAGMA table_info(signature_detections)')}:ledger.db.execute('ALTER TABLE signature_detections ADD COLUMN person_id TEXT')
        # Older scanners could commit the classification and cursor before marking
        # the detection durable. Repair only rows backed by their exact ledger identity.
        ledger.db.execute("""
            UPDATE signature_detections AS detected SET state='CLASSIFIED_DURABLE'
            WHERE detected.state='RAW_PENDING' AND EXISTS (
                SELECT 1 FROM signatures AS classified
                WHERE classified.wallet=detected.wallet AND classified.signature=detected.signature
                AND classified.slot=detected.slot
                AND (detected.person_id IS NULL OR classified.person_id=detected.person_id)
            )
        """)
        self.raw_root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.rpcs=rpcs or {w:WalletRPC(w) for w in wallets}
    def record_failure(self, wallet, error, *, late_raw_failures=0):
        db = self.ledger.db
        old = db.execute("SELECT body FROM health WHERE wallet=?", (wallet,)).fetchone()
        health = json.loads(old[0]) if old else {}
        # Earlier items in a failed batch may already have advanced the cursor.
        local = self.ledger.cursor(wallet)
        gaps = db.execute("SELECT count(*) FROM signature_detections WHERE wallet=? AND state='RAW_PENDING'",
                          (wallet,)).fetchone()[0]
        health.update(consecutive_errors=health.get("consecutive_errors", 0) + 1,
                      last_error=safe_error(error), status="RETRY_PENDING", last_failure_at=poll_iso(time.time()),
                      raw_pending=gaps, late_raw_failures=late_raw_failures,
                      last_local_signature=local['signature'] if local else None, lag_seconds=None)
        db.execute("INSERT OR REPLACE INTO health VALUES(?,?)", (wallet, json.dumps(health)))

    def _window(self, wallet, cursor, unresolved, *, before=None, page_size=None):
        """Read through the durable cursor's slot, never past the initial boundary."""
        db = self.ledger.db
        anchor, floor = cursor['signature'], cursor['slot']
        indexed = db.execute('SELECT slot FROM signatures WHERE wallet=? AND signature=?',
                             (wallet, anchor)).fetchone()
        if indexed and indexed[0] != floor:
            raise ValueError('CURSOR_SLOT_CONFLICT')
        boundary = anchor if not indexed else None
        if indexed and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scanner_start_fence'").fetchone():
            fence = db.execute('SELECT signature FROM scanner_start_fence WHERE wallet=? AND slot=?',
                               (wallet, floor)).fetchone()
            if fence:
                boundary = fence[0]
        pending, late = [], []
        head = last_slot = None
        seen, page_ends = {}, set()
        claims = {}
        found = False
        while True:
            options = {} if page_size is None else {'limit': page_size}
            page = self.rpcs[wallet].signatures(before=before, **options)
            if not isinstance(page, list):
                raise ValueError('INVALID_SIGNATURE_LIST')
            if head is None and page:
                head = page[0]
            for row in page:
                if not isinstance(row, dict):
                    raise ValueError('INVALID_SIGNATURE_ROW')
                sig, slot = row.get('signature'), row.get('slot')
                if (not isinstance(sig, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', sig)
                        or type(slot) is not int or slot < 0):
                    raise ValueError('INVALID_SIGNATURE_ROW')
                if sig in (anchor, boundary) and slot != floor:
                    raise ValueError('CURSOR_SLOT_CONFLICT')
                claim = _chain_state(row)
                if claim != 'UNKNOWN':
                    if claims.setdefault(sig, claim) != claim:
                        raise ValueError('SIGNATURE_STATUS_CONFLICT')
                if sig in seen:
                    if seen[sig] != slot:
                        raise ValueError('SIGNATURE_SLOT_CONFLICT')
                    continue
                if last_slot is not None and slot > last_slot:
                    raise ValueError('SIGNATURE_PAGE_ORDER_INVALID')
                seen[sig] = last_slot = slot
                if sig == anchor:
                    found = True
                if slot < floor or sig == boundary:
                    break
                if sig == anchor:
                    continue
                if sig in unresolved and unresolved[sig] != slot:
                    raise ValueError('DETECTION_IDENTITY_CONFLICT')
                if indexed and slot == floor:
                    # A provider may reorder the entire slot across polls.
                    prior = db.execute('SELECT slot FROM signatures WHERE wallet=? AND signature=?',
                                       (wallet, sig)).fetchone()
                    if prior:
                        if prior[0] != slot:
                            raise ValueError('SIGNATURE_SLOT_CONFLICT')
                        continue
                    # A partial ordinary batch was journaled newest first.
                    # A late row first observed *after* the cursor cannot be
                    # promoted by a subsequent reorder or process restart.
                    prior_batch = sig in unresolved and db.execute("""
                        SELECT 1 FROM signature_detections d
                        JOIN signature_detections c ON c.wallet=d.wallet
                        WHERE d.wallet=? AND d.signature=? AND c.signature=?
                          AND d.rowid < c.rowid AND c.state='CLASSIFIED_DURABLE'
                    """, (wallet, sig, anchor)).fetchone()
                    if found or not prior_batch:
                        late.append(row)
                        continue
                pending.append(row)
            else:
                # An upstream service may return a short page in the middle
                # of a slot. Finish on an older slot, the start fence, or EOF.
                if not page:
                    break
                before = page[-1]['signature']
                if before in page_ends:
                    raise ValueError('CURSOR_GAP_UNRESOLVED')
                page_ends.add(before)
                continue
            break
        if not found or (boundary and boundary not in seen):
            raise ValueError('CURSOR_GAP_UNRESOLVED')
        if not indexed and pending and pending[-1]['slot'] == floor:
            # Persist only when the first advance would erase a same-slot
            # external checkpoint. That signature is intentionally not indexed.
            db.execute('CREATE TABLE IF NOT EXISTS scanner_start_fence(wallet TEXT PRIMARY KEY,slot INTEGER,signature TEXT)')
            db.execute('INSERT OR IGNORE INTO scanner_start_fence VALUES(?,?,?)', (wallet, floor, anchor))
        return head, pending, late

    def _capture(self, wallet, row, *, late):
        sig = row['signature']
        state = _record_attempt(self.ledger.db, wallet, row)
        path = self.raw_root / (sig + '.json.gz')
        archived = path.exists()
        if archived:
            tx = json.loads(gzip.decompress(path.read_bytes()))
        else:
            try:
                tx = self.rpcs[wallet].transaction(sig)
            except RPCFailure as exc:
                # Provider-wide throttling is not a per-signature miss. Return
                # to the poll loop instead of hammering the remaining batch.
                if exc.code in (429, 'RETRY_AFTER_EXCEEDS_BOUND') or not self.guarded:
                    raise
                raise _MissingRaw('RAW_RPC_UNAVAILABLE') from exc
            if tx is None:
                raise _MissingRaw('RAW_UNAVAILABLE_CURSOR_NOT_ADVANCED')
        try:
            payload = _validated_transaction_bytes(tx, sig, row['slot'])
        except ValueError:
            # An unrelated raw response cannot corroborate a claimed failure.
            if state == 'FAILED':
                self.ledger.db.execute("UPDATE scanner_receipts SET chain_state='UNKNOWN' WHERE wallet=? AND signature=?",
                                       (wallet, sig))
            raise
        meta = tx.get('meta')
        if self.guarded:
            expected = self.ledger.db.execute(
                'SELECT block_time FROM signature_detections WHERE wallet=? AND signature=?', (wallet,sig)).fetchone()
            if (not isinstance(meta, dict) or 'err' not in meta
                    or (expected and expected[0] is not None and tx.get('blockTime') != expected[0])):
                raise _MissingRaw('RAW_METADATA_INCOMPLETE_OR_CONFLICT')
        if state == 'CONFLICT' or (state in ('FAILED', 'SUCCEEDED') and (
                not isinstance(meta, dict) or 'err' not in meta or (meta['err'] is None) != (state == 'SUCCEEDED'))):
            self.ledger.db.execute("UPDATE scanner_receipts SET chain_state='CONFLICT' WHERE wallet=? AND signature=?",
                                   (wallet, sig))
            raise ValueError('SIGNATURE_STATUS_CONFLICT')
        if not archived:
            publish(path, gzip.compress(payload, mtime=0))
        event = classify(sig, tx, wallet)
        if late and event_trades(event):
            # Keep the signed fact for read-only projections. Applying a late
            # leg to positions/model state in arrival order could trigger mail.
            original = {k: event.pop(k, None) for k in ('classification','classification_reason','trade','trade_legs')}
            event.update(classification='UNKNOWN_NEEDS_REVIEW', classification_reason='LATE_ACTIVE_TRADE_REVIEW',
                         trade=None, late_trade_evidence=original)
        elif self.wallets[wallet] == "frank" and event.get("classification") == "UNKNOWN_NEEDS_REVIEW":
            receipt = route_buy(tx, event)
            if receipt:
                event["research_buy"] = receipt
        return self.ledger.put(self.wallets[wallet], event, hashlib.sha256(payload).hexdigest(),
                               str(path), advance=not late, dry_run=True, mark_detection_durable=True)

    def cycle(self,wallet):
        db = self.ledger.db
        cursor = self.ledger.cursor(wallet)
        gap_error = None
        late_raw_failures = 0
        try:
            if not cursor:
                raise ValueError('EXPLICIT_DURABLE_CHECKPOINT_REQUIRED')
            unresolved = dict(db.execute("""
                SELECT signature,slot FROM signature_detections
                WHERE wallet=? AND state='RAW_PENDING' AND (person_id=? OR person_id IS NULL)
            """, (wallet, self.wallets[wallet])))
            head, pending, late = self._window(wallet, cursor, unresolved)
            for row in pending + late:
                db.execute('INSERT OR IGNORE INTO signature_detections(wallet,signature,person_id,slot,block_time,seen_at,state) VALUES(?,?,?,?,?,?,?)',(wallet,row['signature'],self.wallets[wallet],row['slot'],row.get('blockTime'),time.time(),'RAW_PENDING'))
                unresolved.pop(row['signature'], None)
            # A previously detected finalized signature can disappear from a
            # later list. Only retry that exact signature, never an older page.
            for sig, slot in unresolved.items():
                if (type(slot) is int and 0 <= slot <= head['slot'] and isinstance(sig, str)
                        and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', sig)):
                    late.append({'signature': sig, 'slot': slot})
            inserted = 0
            held = False
            for row in reversed(pending):
                try:
                    inserted += self._capture(wallet, row, late=False)
                except _MissingRaw as exc:
                    gap_error = safe_error(exc)
                    # Only the guarded model has independent progress and replay.
                    # Legacy consumers retain their strict contiguous cursor.
                    if not self.guarded:
                        raise
                    if not held:
                        from .model_recovery import hold_pending
                        hold_pending(db)
                        held = True
            for row in reversed(late):
                try:
                    inserted += self._capture(wallet, row, late=True)
                except (OSError, ValueError, RuntimeError, EOFError, zlib.error) as exc:
                    # Keep the exact failure distinct from signature-list discontinuity.
                    late_raw_failures += 1
                    if isinstance(exc, RPCFailure) and exc.code in (429, 'RETRY_AFTER_EXCEEDS_BOUND'):
                        raise
                    gap_error = safe_error(exc)
            gaps = db.execute("SELECT count(*) FROM signature_detections WHERE wallet=? AND state='RAW_PENDING'",
                              (wallet,)).fetchone()[0]
            if late or wallet not in self._late_review_counts:
                self._late_review_counts[wallet] = db.execute("""
                    SELECT count(*) FROM signatures WHERE wallet=? AND alert_reason='LATE_ACTIVE_TRADE_REVIEW'
                """, (wallet,)).fetchone()[0]
            local = self.ledger.cursor(wallet)
            health = {'last_successful_poll':poll_iso(time.time()), 'last_chain_signature':head['signature'],
                      'last_local_signature':local['signature'], 'raw_pending':gaps,
                      'late_trade_reviews':self._late_review_counts[wallet], 'late_raw_failures':late_raw_failures,
                      'lag_seconds':0 if not gaps and head['slot']==local['slot'] else None,
                      'consecutive_errors':0,'status':'RUNNING' if self.mode=='LIVE' else 'RUNNING_SHADOW_DELIVERY_DISABLED'}
            if gaps:
                health.update(status='RUNNING_WITH_GAPS', last_error=gap_error or 'RAW_PENDING')
        except Exception as exc:
            self.record_failure(wallet, exc, late_raw_failures=late_raw_failures)
            raise
        db.execute('INSERT OR REPLACE INTO health VALUES(?,?)',(wallet,json.dumps(health)))
        return {'new_signatures':inserted,**health}
