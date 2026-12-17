#!/usr/bin/env python3
"""Preflight a frozen copy, with independent, hash-bound RPC pages. No network or writes."""
import argparse
from collections import Counter
from contextlib import closing
from functools import partial
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.mission_control.frank_category_index import HISTORY_NAME
from mission_agent.mission_control.frank_public_labels import audit_catalog
from mission_agent.mission_control.frank_public_markets import DIRECTORY, audit_markets
from mission_agent.mission_control.frank_usd_source import FrankUSDSource
from mission_agent.signals.historical_usd_tick import BRIDGES, slice_url, window_bounds
from scripts.audit_frank_increment import audit


def _connect(path):
    return closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True))


def _pages(page, scope, **kwargs):
    cursor, seen, rows = None, set(), []
    while True:
        part = page(days='all',scope=scope,cursor=cursor,**kwargs)
        if part['status']!='LOCAL_EVIDENCE_ONLY':
            raise ValueError('PROJECTION_UNAVAILABLE')
        rows.extend(part['rows'])
        cursor=part['next_cursor']
        if cursor is None:
            return rows
        if not cursor or cursor in seen:
            raise ValueError('INVALID_PAGINATION')
        seen.add(cursor)


def _facts(rows):
    return Counter(tuple(r.get(k) for k in ('mint','signature','slot','at','quantity','currency','paid','leg_index'))
                   for r in rows)


def pending_coverage(page, database, control):
    visible = _pages(page,'pending')
    data = _pages(page,'pending',history_projection=True)
    if _facts(visible)!=_facts(data):
        raise ValueError('PENDING_SCOPE_MISMATCH')
    excluded=set()
    for item in data:
        if item['_history_scope'] in ('MANUAL','CONFLICT'):
            excluded.add(item['mint'])
    with _connect(database) as db:
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        active=set()
        if 'buy_category_keyless_pending' in tables:
            active={r[0] for r in db.execute("""SELECT mint FROM buy_category_keyless_pending
                WHERE (typeof(retry_at)='integer' AND retry_at>=0) OR outcome IS NULL OR outcome='REQUEST_RESERVED'""")}
        elif 'buy_category_auto' in tables:
            active={r[0] for r in db.execute("""SELECT mint FROM buy_category_auto
                WHERE (typeof(retry_at)='integer' AND retry_at>=0) OR attempted_buy_slot IS NULL OR
                (retry_at IS NULL AND (attempted_buy_slot<last_buy_slot OR outcome='SOURCE_RECEIPT_UNUSABLE'))""")}
    history=set()
    if (control/HISTORY_NAME).exists():
        with _connect(control/HISTORY_NAME) as db:
            history={r[0] for r in db.execute("""SELECT mint FROM history_queue WHERE active=1
                     AND typeof(retry_at)='integer' AND retry_at>=0""")}
    mints=Counter(r['mint'] for r in visible)
    scheduled=(active|history)&(mints.keys()-excluded)
    return dict(buys=len(visible),mints=len(mints),exempt_mints=len(excluded),
                scheduled_mints=len(scheduled),scheduled_buys=sum(mints[k] for k in scheduled),
                live_mints=len(active&scheduled),historical_mints=len(history&scheduled),
                orphan_mints=len(mints.keys()-excluded-scheduled))


def market_health(control):
    source=FrankUSDSource(control)
    directory=control/'frank-buy-usd-cache-v1'
    if directory.is_symlink():
        raise ValueError('UNSAFE_MARKET_DIRECTORY')
    pairs={k for route in BRIDGES for k in route}
    counts=Counter(invalid=0)
    for path in directory.glob('*.capture'):
        counts['files']+=1
        try:
            match=re.fullmatch(r'(USDC|SOL|USDT)-(\d{1,10})(?:\.([A-Za-z_]+))?(?:\.(\d+)-(\d+))?\.capture',path.name)
            if not match or path.is_symlink() or not path.is_file():
                raise ValueError
            asset,second,venue,lo,hi=match.groups()
            key=(asset,int(second))
            if venue:
                if venue not in ('bitfinex','binance_us'):
                    venue=venue.replace('_','/')
                    if venue not in pairs:
                        raise ValueError
                if asset!='USDC':
                    raise ValueError
            bounds=(int(lo),int(hi)) if lo else None
            if (bounds and not 0<=bounds[0]<=bounds[1]<=window_bounds(venue)[1]
                    or source._capture_path(key,venue,bounds)!=path):
                raise ValueError
            url=slice_url(key,venue,bounds) if bounds else slice_url(key,venue,window_bounds(venue))
            row=source._read_window(key,url,venue,None,bounds)
            if not row or 'source_sha256' not in row:
                raise ValueError
            status='OBSERVED' if row['status']=='OBSERVED_SECOND_CONVERSION' else row['reason']
            counts[status]+=1
        except (OSError, KeyError, TypeError, OverflowError, ValueError, RecursionError):
            counts['invalid']+=1
    return dict(counts)


def gap_health(database,health,now):
    with _connect(database) as db:
        n, oldest, risky=db.execute("""SELECT count(*),min(d.seen_at),
            min(CASE WHEN r.chain_state IS NOT 'FAILED' THEN d.seen_at END)
            FROM signature_detections d LEFT JOIN scanner_receipts r USING(wallet,signature,slot)
            WHERE d.state='RAW_PENDING'""").fetchone()
    age=max(0,int(now-oldest)) if oldest is not None else None
    overdue=risky is not None and now-risky>=180
    alarm=(health.get('status')=='MODEL_BLOCKED' and (health.get('oldest_gap_seconds') or 0)>=180)
    return dict(raw_pending=n,oldest_seconds=age,reported=health.get('raw_pending'),
                silent_stale=int(overdue and not alarm),pending_mismatch=n!=health.get('raw_pending'))


def _priced(rows):
    return Counter((r['signature'],r['mint'],r.get('leg_index'),field,r[field])
                   for r in rows for field in ('spent_usd','entry_price_usd',
                   'estimated_spent_usd','estimated_entry_price_usd') if r.get(field) is not None)


def run(args):
    db=args.production/'forward.sqlite'
    root=args.control
    now=int(time.time())
    page=partial(read_buys,db,args.qualifications,as_of=now,archive_root=args.production/'raw',
         legacy_archive_root=args.legacy,category_evidence_path=root/'frank-buy-category-evidence.json',
         category_index_path=root/'frank-buy-category-index.json',usd_evidence_path=root/'frank-buy-usd-evidence.json',
         usd_source=FrankUSDSource(root,enable_supplements=True,verify_supplements=True))
    p=pending_coverage(page,db,root)
    markets=market_health(root)
    additional=audit_markets(root/DIRECTORY)
    labels=audit_catalog(root/DIRECTORY)
    pending=_pages(page,'pending')
    buys=_pages(page,'verified')
    old,waiting=(json.loads((args.baseline/f'before-{s}.json').read_bytes()) for s in ('verified','pending'))
    changed=(_facts(old+waiting)-_facts(buys+pending) or _facts(old)-_facts(buys)
             or _priced(old)-_priced(buys))
    signatures=audit(args.previous_chain,args.chain,db,capture_sha256=args.capture_sha256)
    gaps=gap_health(db,json.loads((args.production/'health.json').read_bytes()),now)
    mail={}
    with _connect(db) as conn:
        for table in ('signals','outbox','email_content','gmail_delivery'):
            rows=conn.execute('SELECT * FROM '+table+' ORDER BY rowid').fetchall()
            mail[table]={'count':len(rows),'sha256':hashlib.sha256(repr(rows).encode()).hexdigest()}
    unchanged=mail==json.loads((args.baseline/'before-mail.json').read_bytes())
    healthy=not (p['orphan_mints'] or markets['invalid'] or additional['invalid'] or labels['invalid']
                 or gaps['silent_stale'] or gaps['pending_mismatch'] or changed)
    return dict(status='PASS' if healthy and signatures['status']=='PASS' and unchanged else 'FAIL',
                pending=p,quotes=markets,extra_quotes=additional,catalog=labels,signatures=signatures,gaps=gaps,
                counts=dict(verified=len(buys),estimated=sum(bool(r.get('estimated_spent_usd')) for r in buys),
                            previous_verified=len(old),previous_estimated=sum(bool(r.get('estimated_spent_usd')) for r in old)),
                unchanged_signals_and_mail=unchanged,baseline_preserved=not changed)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('production','control','qualifications','legacy','baseline','previous-chain','chain'):
        parser.add_argument('--'+name,type=Path,required=name!='legacy')
    parser.add_argument('--capture-sha256',required=True)
    args=parser.parse_args()
    try:
        result=run(args)
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error, RecursionError) as error:
        result=dict(status='FAIL',reason=type(error).__name__)
    print(json.dumps(result,sort_keys=True))
    return 0 if result['status']=='PASS' else 1


if __name__=='__main__':
    raise SystemExit(main())
