"""Delayed finalized-list reconciliation, independent of the live scan cursor."""
import re

from ..db.connection import transaction

# Batch activity after the provider has had time to finish indexing it.
SETTLE_SECONDS = 30 * 60


def initialize(db, wallet, cursor):
    db.execute("""CREATE TABLE IF NOT EXISTS scanner_rechecks(
        wallet TEXT PRIMARY KEY, signature TEXT NOT NULL, slot INTEGER NOT NULL,
        retry_at INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0,
        recovered INTEGER NOT NULL DEFAULT 0)""")
    db.execute("INSERT OR IGNORE INTO scanner_rechecks(wallet,signature,slot) VALUES(?,?,?)",
               (wallet, cursor['signature'], cursor['slot']))


def queue_missing(db, wallet, person, rows, now):
    """Use inside the caller's transaction. Never move the live cursor."""
    inserted = 0
    for row in rows:
        sig, slot, at = row['signature'], row['slot'], row['blockTime']
        if (not isinstance(sig, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',sig)
                or type(slot) is not int or slot < 0 or type(at) is not int or at <= 0
                or row.get('confirmationStatus') != 'finalized' or 'err' not in row):
            raise ValueError('RECHECK_INVALID_RECEIPT')
        found = db.execute("""SELECT person_id,slot,block_time FROM signatures WHERE wallet=? AND signature=?
                              UNION ALL SELECT person_id,slot,block_time FROM signature_detections
                              WHERE wallet=? AND signature=?""", (wallet,sig,wallet,sig)).fetchall()
        if any(tuple(r) != (person, slot, at) for r in found):
            raise ValueError('RECHECK_IDENTITY_CONFLICT')
        if not found:
            db.execute("""INSERT INTO signature_detections(wallet,signature,person_id,slot,block_time,seen_at,state)
                           VALUES(?,?,?,?,?,?,'RAW_PENDING')""",(wallet,sig,person,slot,at,now))
            inserted += 1
    return inserted


def check(scanner, wallet, now):
    db = scanner.ledger.db
    checkpoint = db.execute("SELECT * FROM scanner_rechecks WHERE wallet=?", (wallet,)).fetchone()
    start = checkpoint['slot']
    if checkpoint['retry_at'] > now:
        return dict(status='RETRY_PENDING', through_slot=start, next_retry_at=checkpoint['retry_at'])
    end = db.execute("""SELECT s.signature,s.slot FROM signatures s JOIN signature_detections d
                         USING(wallet,signature,slot) WHERE s.wallet=? AND s.slot>? AND d.seen_at<=?
                         ORDER BY s.slot DESC LIMIT 1""", (wallet,start,now-SETTLE_SECONDS)).fetchone()
    if not end:
        return dict(status='WAITING', through_slot=start)
    stop = end['slot']
    known = dict(db.execute("SELECT signature,slot FROM signatures WHERE wallet=? AND slot>? AND slot<=?",
                            (wallet,start,stop)))
    newer = db.execute("SELECT signature FROM signatures WHERE wallet=? AND slot>? ORDER BY slot LIMIT 1",
                       (wallet,stop)).fetchone()
    try:
        # Read through the entire boundary slot, including a short page or a
        # reshuffled tail. The lower checkpoint belongs to this scan only.
        _, pending, late = scanner._window(wallet, checkpoint, {},
            before=newer[0] if newer else None, page_size=min(1000,max(16,len(known)+3)))
        rows = [r for r in pending+late if r['slot'] <= stop]
        observed = {r['signature']:r['slot'] for r in rows}
        if any(observed.get(sig) != slot for sig,slot in known.items()):
            raise ValueError('RECHECK_WINDOW_INCOMPLETE')
        with transaction(db):
            added = queue_missing(db, wallet, scanner.wallets[wallet], rows, now)
            db.execute("""UPDATE scanner_rechecks SET signature=?,slot=?,retry_at=0,failures=0,
                          recovered=recovered+? WHERE wallet=?""",(end['signature'],stop,added,wallet))
        return dict(status='CHECKED', through_slot=stop, discovered=added)
    except (KeyError, ValueError, OSError, RuntimeError, TypeError):
        # A failed secondary read cannot invalidate the primary capture or
        # advance the check. Resume at the last proven boundary after backoff.
        retry = int(now) + min(3600, 120 * 2**min(checkpoint['failures'],5))
        db.execute("UPDATE scanner_rechecks SET retry_at=?,failures=failures+1 WHERE wallet=?", (retry,wallet))
        return dict(status='RETRY_PENDING', through_slot=start, next_retry_at=retry)
