"""Bounded read-only miner discovery. Third-party data is advisory, never a
signing authority. Only reviewed operator endpoint/account pairs can enter
the existing SDK's independent pre-signing verification path.
"""
import json, re, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError
import liquidity

CATALOG=json.loads(Path(__file__).with_name('miner_catalog.json').read_text())
GATEWAY='https://gateway.testnet.flop.network/v1/models'
FEEDS={
 'tracking':'https://flop.trackingport.com/api/miners',
 'tensor':'https://flop.tensormesh.app/api/miners',
 'live':'https://live.138-201-203-184.sslip.io/live',
 'live_api':'https://live.138-201-203-184.sslip.io/api/miners',
 'mint':'https://flop.mintfleet.app/api/miners',
 'mesh':'https://flopmesh.com/api/miners',
 'surf':'https://flop.surf.computer/api/miners',
}
SS58=re.compile(r'[1-9A-HJ-NP-Za-km-z]{42,55}')
MAX_BYTES=4*1024*1024
DIRECT_REVIEW_TTL=72*3600

def direct_terms(item,now):
    """Explicit operator opt-in to force, time-bounded; never from feeds."""
    t=timestamp(item.get('reviewed_at'))
    return item.get('direct_force') is True and t is not None and 0<=now-t<DIRECT_REVIEW_TTL
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def fetch_json(url):
    if url not in {GATEWAY,*FEEDS.values()}:raise ValueError('UNREVIEWED_SOURCE')
    # Only public anonymous GET to fixed HTTPS sources; no proxy credentials.
    opener=build_opener(ProxyHandler({}),NoRedirect())
    with opener.open(Request(url,headers={'Accept':'application/json','User-Agent':'FLOP-testnet-agent-readonly/1'}),timeout=8) as r:
        body=r.read(MAX_BYTES+1)
    if len(body)>MAX_BYTES:raise ValueError('OVERSIZED_SOURCE')
    return json.loads(body)

def amount(v):
    if type(v) not in (int,float,str):return None
    try:
        x=Decimal(str(v))
        if not x.is_finite() or x<=0 or x>1000000:return None
        raw=x*liquidity.UNIT
        return int(raw) if raw==raw.to_integral_value() else None
    except (InvalidOperation,ValueError,OverflowError):return None

def addr(row):
    values={row[k] for k in ('miner','miner_address','minerAddress','address','ss58','account','accountId','account_id') if isinstance(row.get(k),str) and SS58.fullmatch(row[k])}
    return next(iter(values)) if len(values)==1 else None

def timestamp(v):
    try:
        if isinstance(v,str):
            if re.fullmatch(r'[0-9]{10,13}',v):return timestamp(int(v))
            d=datetime.fromisoformat(v.replace('Z','+00:00'))
            return d.timestamp() if d.tzinfo is not None else None
        if type(v) in (int,float):
            t=v/1000 if v>10**12 else v
            if 0<t<253402300800:return t
    except (ValueError,OverflowError,OSError):pass
    return None

def expires(v,now):
    t=timestamp(v)
    # The published quote expiration is authoritative. A local one-hour
    # maximum remaining lifetime has no documented protocol basis.
    return t is not None and now<t

def quote_active(q,now):
    if not expires(q.get('expires_at'),now):return False
    if 'effective_at' in q:
        effective=timestamp(q['effective_at'])
        if effective is None or effective>now:return False
    return q.get('source') not in ('devnet-nominal','nominal')

def quotes(doc,now):
    """Return None on unrecognized schema, empty set on verified empty supply."""
    if not isinstance(doc,dict) or not isinstance(doc.get('data'),list):return None
    # Explicit empty official catalog is valid, not an unknown schema.
    # Do not promote an incomplete/paginated or contradictory result.
    if doc.get('object')=='list' and doc['data']==[] and type(doc.get('total_count')) is int and doc['total_count']==0 and isinstance(doc.get('links'),dict) and 'next' in doc['links'] and doc['links']['next'] is None:
        return set()
    found=set();recognized=False;quote_count=0;address_count=0
    for row in doc['data'][:200]:
        if not isinstance(row,dict) or not isinstance(row.get('id'),str):continue
        x=row.get('x-flop')
        if not isinstance(x,dict) or not isinstance(x.get('price_sources'),list):continue
        recognized=True
        for q in x['price_sources'][:5000]:
            quote_count+=1
            if not isinstance(q,dict):continue
            a=addr(q)
            if a:address_count+=1
            if a and quote_active(q,now):
                found.add((a,row['id'].lower()))
    # Distinguish a truly empty listing from an unsupported address schema.
    return found if recognized and (not quote_count or address_count) else None

def model_identities(doc):
    """Advisory identity from the same official catalog; conflicts stay unknown."""
    values={};conflicts=set()
    for r in doc.get('data',[])[:200] if isinstance(doc,dict) and isinstance(doc.get('data'),list) else []:
        if not isinstance(r,dict) or not isinstance(r.get('id'),str):continue
        x=r.get('x-flop')
        if not isinstance(x,dict):continue
        h,precision=x.get('model_hash'),x.get('precision')
        if not isinstance(h,str) or not re.fullmatch(r'0x[0-9a-fA-F]{64}',h) or type(precision) is not int or not 0<=precision<=255:continue
        slug=r['id'].lower();pair=(h.lower(),precision)
        if slug in values and values[slug]!=pair:conflicts.add(slug)
        values[slug]=pair
    return {k:v for k,v in values.items() if k not in conflicts}


def failure_fraction(rows):
    """Public tracking feed's actual rolling failed offer opens / all opens.
    Advisory only; missing, contradictory or tiny samples cannot veto a miner.
    """
    out=[]
    for row in rows:
        opened,failed=row.get('opened24h'),row.get('offerFailed24h')
        if type(opened) is int and type(failed) is int and opened>=5 and 0<=failed<=opened:
            out.append((failed/opened,opened,failed))
    return max(out,default=(None,None,None),key=lambda x:x[0])


def rows(doc):
    # Explicit containers only. Never execute links, commands or arbitrary keys.
    if isinstance(doc,list):return [x for x in doc[:2000] if isinstance(x,dict)]
    if isinstance(doc,dict):
        for k in ('miners','data','results','items'):
            if isinstance(doc.get(k),list):return rows(doc[k])
            if isinstance(doc.get(k),dict):
                nested=rows(doc[k])
                if nested:return nested
    return []

def endpoint(row):
    vals={row[k].rstrip('/') for k in ('endpoint','session_endpoint','sessionEndpoint','url','session_url','sessionUrl') if isinstance(row.get(k),str)}
    return next(iter(vals)) if len(vals)==1 else None

def minimum(row):
    vals=[amount(row[k]) for k in ('min_escrow_flop','minEscrowFlop','min_flop_now','minimum_flop','minFlop') if k in row]
    if not vals or None in vals:return None
    return max(vals)

def metric(row,keys):
    for k in keys:
        v=row.get(k)
        if type(v) in (int,float,str):
            try:
                x=float(v)
                if 0<=x<=10000000:return x
            except (ValueError,OverflowError):pass
    return None

def recent_settlement_age(rows,now):
    """Public operator/indexer recency is advisory, not payment evidence."""
    values=[]
    for row in rows:
        if 'recentPaidSettlementAt' not in row:continue
        stamp=timestamp(row['recentPaidSettlementAt'])
        if stamp is not None and 0<=now-stamp<=3600:values.append(now-stamp)
    return max(values) if values else None

def settlement_signal(route):
    age=route.get('recent_settlement_age_s')
    count=route.get('settled1h')
    if type(age) in (int,float) and 0<=age<=3600:return (0,age,-(count or 0))
    if type(count) in (int,float) and count>0:return (1,3601,-count)
    return (2,3601,0)

def quality_key(r):
    # Fresh settlement first; historic rate remains an ordering signal.
    return (not r.get('live_terms',False),not r.get('recovery_ready',False),
            not r.get('operator_ready',False),r.get('waiting') is None,r.get('waiting') or 0,
            -(r.get('settled1h') or 0),r.get('success_rate') is None,-(r.get('success_rate') or 0),
            r.get('in_progress') is None,r.get('in_progress') or 0,r['minimum_raw'])

def discover(*,fetch=fetch_json,now=None,wallet=None):
    now=time.time() if now is None else now
    urls={'gateway':GATEWAY,**FEEDS}
    def read(item):
        k,u=item
        try:return k,fetch(u),None
        except HTTPError as exc:return k,None,'HTTP_'+str(exc.code)
        except (OSError,ValueError,TypeError,KeyError) as exc:return k,None,type(exc).__name__
    # Fixed public source set: fetch once in parallel rather than serial waves.
    with ThreadPoolExecutor(max_workers=len(urls)) as pool:results=list(pool.map(read,urls.items()))
    docs={k:v for k,v,_ in results}
    errors={k:err for k,_,err in results if err is not None}
    supply=quotes(docs['gateway'],now)
    identities=model_identities(docs['gateway'])
    directory={k:rows(docs[k]) for k in FEEDS}
    # The Mac-observed /api/miners schema adds explicit readiness and terms.
    # Use it for exact reviewed pairs only; a missing or stale feed never vetoes /live.
    api_doc=docs['live_api']
    api_stamp=timestamp(api_doc.get('updatedAt')) if isinstance(api_doc,dict) else None
    if not (isinstance(api_doc,dict) and api_doc.get('network')=='testnet'
            and api_stamp is not None and -30<=now-api_stamp<=300):
        directory['live_api']=[]
    output=[]
    excluded=[]
    known={(x['miner'],x['endpoint']) for x in CATALOG}
    discovered=set()
    for items in directory.values():
        for row in items:
            a,e=addr(row),endpoint(row)
            if a and e and (a,e) not in known:discovered.add((a,e))
    for item in CATALOG:
        a,e,model=item['miner'],item['endpoint'],item['model']
        def reject(reason):
            excluded.append({'miner':a,'endpoint':e,'model':model,'reason':reason})
        if a==wallet:reject('SELF');continue
        direct=direct_terms(item,now)
        expired_direct=item.get('direct_force') is True and not direct
        if supply is None and not item['legacy'] and not direct:reject('GATEWAY_UNVERIFIED');continue
        operator=[r for r in directory[item['operator']] if addr(r)==a and endpoint(r)==e]
        if item['operator']=='live':
            current=[r for r in directory['live_api'] if addr(r)==a and endpoint(r)==e
                     and type(r.get('ready')) is bool and isinstance(r.get('model'),str)
                     and minimum(r) is not None]
            if current:operator=current
        # New direct-only operator routes require a fresh exact row from that
        # operator's own bulk API. Never infer readiness from an offer or an
        # unrelated directory. Existing SDK fee, identity and journal gates
        # remain mandatory; this is not payment authorization.
        if item.get('require_operator_ready') is True:
            if (not operator or not all(r.get('ready') is True and
                    isinstance(r.get('model'),str) and r['model'].lower()==model and
                    minimum(r) is not None for r in operator)):
                reject('DIRECT_OPERATOR_LIVE_TERMS_REQUIRED');continue
        # Capture the exact operator's own model-specific minimum before
        # third-party enrichment. Legacy floor remains for other runtimes.
        primary_operator=operator[:]
        # FlopMesh's directory contains multiple operators; exact reviewed
        # address+endpoint matches can supplement missing operator telemetry.
        # Unreviewed pairs never enter the payment catalog.
        if item['operator']!='mesh':
            operator+= [r for r in directory['mesh'] if addr(r)==a and endpoint(r)==e]
        track=[r for r in directory['tracking'] if addr(r)==a]
        if any(r.get('ready') is False or r.get('online') is False or r.get('available') is False or r.get('gasPaused') is True or r.get('feePaused') is True or r.get('workerReady') is False or r.get('capacity_fits') is False for r in operator):
            reject('OPERATOR_NOT_READY');continue
        models={str(r['model']).lower() for r in operator if isinstance(r.get('model'),str)}
        if len(models)==1 and supply is not None:
            current=next(iter(models))
            if current not in item.get('models',[model]):reject('MODEL_MISMATCH');continue
            model=current
        elif models and models!={model}:reject('MODEL_MISMATCH');continue
        quote_present=supply is not None and (a,model) in supply
        if expired_direct and not quote_present:reject('DIRECT_TERMS_EXPIRED');continue
        if supply is not None and not quote_present and not direct:reject('NO_ACTIVE_GATEWAY_QUOTE');continue
        if not item['legacy'] and not models and not direct:reject('MODEL_UNVERIFIED');continue
        observed=[minimum(r) for r in operator]
        observed=[x for x in observed if x is not None]
        if not item['legacy'] and not observed and not direct:reject('MINIMUM_UNVERIFIED');continue
        floor=max([amount(item['floor_flop']),*observed])
        rates=[metric(r,('success_rate_24h','successRate24h','success_rate','successRate')) for r in track]
        rates=[x for x in rates if x is not None and x<=1]
        # The directory's rolling 24h rate includes earlier outages; use
        # recent paid settlement and current operator capacity to identify
        # recovery. Never treat a low/unknown rate alone as evidence of readiness.
        loads=[metric(r,('waiting','pendingAck')) for r in operator]
        loads=[x for x in loads if x is not None]
        recent=[metric(r,('settled1h',)) for r in track]
        recent=[x for x in recent if x is not None]
        free_slots=[metric(r,('freeSlots','free_slots','capacity_free_slots')) for r in operator]
        free_slots=[x for x in free_slots if x is not None]
        if free_slots and min(free_slots)<=0:reject('OPERATOR_NOT_READY');continue
        ready_now=any(r.get('ready') is True for r in operator) or (
            bool(operator) and bool(loads) and max(loads)==0 and
            bool(free_slots) and min(free_slots)>0)
        # A recent settlement is an indexer observation, not our own finalized
        # Voucher evidence. Keep the actual SDK proof and chain checks mandatory.
        settlement_age=recent_settlement_age(operator,now)
        recent_paid=(bool(recent) and min(recent)>0) or settlement_age is not None
        idle_now=bool(loads) and max(loads)==0
        recovery_ready=(supply is not None and bool(observed) and ready_now
                        and recent_paid and idle_now)
        # Rolling indexer rates, recent settlements and queued work are ranking
        # signals, not authorization. A funded Testnet buyer can try a ready
        # reviewed endpoint even when the rest of the network is recovering.
        # Require a current official quote and exact live minimum for any route
        # without the old trusted fallback. Direct proof is checked before payment.
        live_terms=(quote_present and bool(observed) and bool(operator) and bool(models))
        if expired_direct and not live_terms:reject('DIRECT_TERMS_EXPIRED');continue
        if direct and floor>liquidity.CAP and not live_terms:reject('DIRECT_MINIMUM_UNVERIFIED');continue
        if not live_terms and not direct and (not item['legacy'] or floor>liquidity.CAP or (rates and min(rates)<0.7)):
            reject('LIVE_TERMS_UNVERIFIED');continue
        high_budget_verified=live_terms
        if floor>liquidity.CAP and not high_budget_verified:
            reject('HIGH_BUDGET_QUALITY_UNVERIFIED');continue
        busy=[metric(r,('in_progress','inProgress')) for r in operator]
        busy=[x for x in busy if x is not None]
        # No unknown score is promoted to a proven success. Local history is
        # applied by the execution layer after this advisory order.
        operator_minima=[minimum(r) for r in primary_operator
                         if isinstance(r.get('model'),str) and r['model'].lower()==model]
        operator_minimum=(max(operator_minima) if operator_minima and None not in operator_minima else None)
        model_hash,precision=identities.get(model,(None,None))
        failure_ratio,opened24h,offer_failed24h=failure_fraction(track)
        output.append(dict(miner=a,endpoint=e,model=model,minimum_raw=floor,
                           catalog_model_hash=model_hash,catalog_precision=precision,
                           offer_failure_ratio=failure_ratio,opened24h=opened24h,offer_failed24h=offer_failed24h,
                           operator_minimum_raw=operator_minimum,
                           direct_terms=direct,live_minimum=bool(observed),quote_verified=quote_present,
                           high_budget_verified=high_budget_verified,
                           recovery_ready=recovery_ready,operator_ready=ready_now,live_terms=live_terms,
                           settled1h=min(recent) if recent else None,recent_settlement_age_s=settlement_age,
                           success_rate=min(rates) if rates else None,
                           free_slots=min(free_slots) if free_slots else None,
                           waiting=max(loads) if loads else None,
                           in_progress=max(busy) if busy else None))
    output.sort(key=quality_key)
    # Key names only: diagnostics for adapting a changing public JSON schema,
    # without echoing source text, credentials, or untrusted command strings.
    def keys(items):
        return sorted({k for r in items[:3] for k in r if isinstance(k,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,60}',k)})[:60]
    gw=docs['gateway']
    sample=[]
    if isinstance(gw,dict) and isinstance(gw.get('data'),list):
        for row in gw['data'][:3]:
            if not isinstance(row,dict):continue
            x=row.get('x-flop')
            if isinstance(x,dict) and isinstance(x.get('price_sources'),list):
                sample.extend(q for q in x['price_sources'][:3] if isinstance(q,dict))
    return output,{'gateway':'VERIFIED_SCHEMA' if supply is not None else 'UNVERIFIED_SCHEMA_OR_UNAVAILABLE',
                   'gateway_detail':('SOURCE_FETCH_FAILED' if 'gateway' in errors else 'VERIFIED_EMPTY_CATALOG' if supply==set() and isinstance(gw,dict) and gw.get('data')==[] else 'VERIFIED_NO_ACTIVE_QUOTES' if supply==set() else 'VERIFIED_ACTIVE_QUOTES' if supply is not None else 'UNRECOGNIZED_SCHEMA'),
                    'source_errors':errors,'gateway_quote_keys':keys(sample),'source_keys':{k:keys(v) for k,v in directory.items()},
                   'source_rows':{k:len(v) for k,v in directory.items()},
                   'reviewed_pairs':len(CATALOG),'unreviewed_pairs_observed':len(discovered),'eligible':len(output),
                   'active_gateway_pairs':len(supply) if supply is not None else None,
                   'direct_candidates':sum(x['direct_terms'] for x in output),
                   'excluded':excluded}

if __name__=='__main__':
    routes,report=discover()
    print(json.dumps({'report':report,'routes':routes},ensure_ascii=False,indent=2))
