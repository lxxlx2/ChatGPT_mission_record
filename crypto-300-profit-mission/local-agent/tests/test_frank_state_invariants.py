import hashlib
import json
import sqlite3
from contextlib import closing

from test_frank_category_history import History
from test_frank_rebuild_buys import put, UNKNOWN, AS_OF, config
from mission_agent.signals.auto_buy_category import KeylessBuyCategory
from mission_agent.signals.store import Ledger
from mission_agent.signals.historical_usd_tick import capture_url


def test_stale_claims_are_not_coverage(tmp_path):
    from scripts.audit_frank_state_invariants import pending_coverage
    h = History(tmp_path)
    config(h.cfg)
    ledger = Ledger(h.db)
    for i in range(33):
        put(ledger, 7012+i, mint=UNKNOWN)
    KeylessBuyCategory(ledger.db)
    ledger.db.execute("insert into buy_category_keyless_pending(mint,trade_rowid,buy_slot,block_time,outcome,retry_at) "
                      "values (?,1,12,?,'ALREADY_CLASSIFIED',NULL)",(UNKNOWN,AS_OF-1))
    def check():
        return pending_coverage(h.page, h.db, tmp_path)
    assert check()['orphan_mints']==1 and check()['buys']==33
    h.worker().discover()
    assert check()['orphan_mints']==0 and check()['scheduled_buys']==33
    with closing(sqlite3.connect(tmp_path/'frank-category-history.sqlite')) as db, db:
        db.execute("update history_queue set active=0")
    assert check()['orphan_mints']==1
    ledger.db.close()


def test_read_only_rejects_rebound_and_invalid_market_windows(tmp_path):
    from scripts.audit_frank_state_invariants import market_health
    path=tmp_path/'frank-buy-usd-cache-v1'
    path.mkdir()
    def save(sec, url, body):
        data=url.encode()+b'\n'+hashlib.sha256(body).hexdigest().encode()+b'\n'+body
        (path/f'USDC-{sec}.capture').write_bytes(data)
    good=json.dumps({'error':[], 'result':{'count':0,'trades':[]}}).encode()
    save(52,capture_url('USDC',52),good)
    save(53,capture_url('USDC',52),good)
    save(54,capture_url('USDC',54),b'{}')
    (path/'nonsense.capture').write_bytes(b'corrupt')
    original={p:p.read_bytes() for p in path.iterdir()}
    counts=market_health(tmp_path)
    assert counts['invalid']==3 and counts['NO_TRADE_IN_SECOND']==1
    assert original=={p:p.read_bytes() for p in path.iterdir()}


def test_age_uses_real_detection_not_last_success_label(tmp_path):
    from scripts.audit_frank_state_invariants import gap_health
    db=tmp_path/'db'
    with closing(sqlite3.connect(db)) as c, c:
        c.executescript("""create table signature_detections(wallet,signature,slot,seen_at,state);
             create table scanner_receipts(wallet,signature,slot,chain_state);
             insert into signature_detections values('w','s',9,100,'RAW_PENDING');""")
    green={'status':'RUNNING','raw_pending':1,'oldest_gap_seconds':0}
    assert gap_health(db,green,281)['silent_stale']==1
    assert gap_health(db,dict(green,status='MODEL_BLOCKED',oldest_gap_seconds=181),281)['silent_stale']==0
