"""Pure Testnet budget policy; no IO, signing or reward assumptions."""
UNIT=10**18
FEE=UNIT//4
CAP=35*UNIT//10
LIVE_CAP=5*UNIT
GRANT_CAP=95*UNIT//10
# Preserve the already-reviewed 0.95 FLOP minimum: do not assume that a
# 0.5 escrow is sufficient net of all settlement semantics or miner tariffs.
RECOVERY_MIN=95*UNIT//100
REFILL_TARGET=UNIT//2


def consecutive_grants(timestamps_ms):
    """Relax reserve only after a verified cadence, not lifetime grant count."""
    if not timestamps_ms or any(type(t) is not int or t<=0 for t in timestamps_ms):return 1
    stamps=sorted(set(timestamps_ms))
    count=1
    for a,b in reversed(list(zip(stamps,stamps[1:]))):
        if not 0<b-a<=30*3600*1000:break
        count+=1
    return count


def reserve(verified_grants, refill_at_risk):
    if refill_at_risk or verified_grants<3:return 35*UNIT//10
    if verified_grants<4:return 15*UNIT//10
    return UNIT//2


def plan(free_raw, spent_raw, verified_grants, refill_at_risk, minimum, *, limit=CAP):
    """All quantities are exact base units. Keep reserve plus fee buffer."""
    if any(type(x) is not int or x<0 for x in (free_raw,spent_raw,verified_grants,minimum)) or minimum<=0:
        raise ValueError('INVALID_BUDGET_INPUT')
    floor=reserve(verified_grants,refill_at_risk)
    available=min(free_raw-floor-FEE,GRANT_CAP-spent_raw)
    if limit not in (CAP,LIVE_CAP):raise ValueError('INVALID_SESSION_LIMIT')
    if available<minimum or minimum>limit:return 0
    # Bound each independent research session; never spend the reserve.
    return min(available,limit)


def recovery_budget(free_raw,spent_raw,verified_grants,refill_at_risk,minimum,recovery_fee,*,limit=CAP):
    """Smallest reviewed escrow, screened by a necessary fee lower bound.

    Opening fee is not known until the exact SDK beforeOpen hook. Passing
    this read-only screen never authorizes signing or predicts a settlement.
    Preserve the same reserve, grant cap, route limits and 2x safety margin.
    """
    if type(recovery_fee) is not int or recovery_fee<=0 or type(minimum) is not int or minimum<=0:
        raise ValueError('INVALID_RECOVERY_FEE_OR_MINIMUM')
    target=max(RECOVERY_MIN,minimum)
    if not plan(free_raw,spent_raw,verified_grants,refill_at_risk,target,limit=limit):return 0
    if free_raw<reserve(verified_grants,refill_at_risk)+target+max(FEE,2*recovery_fee):return 0
    return target

def claim_priority(grant,ready,eligible,now):
    """An existing tx receipt is checked even during Faucet downtime."""
    if grant and grant.get('status')=='CHAIN_FINALIZED':return bool(ready and eligible)
    if grant and grant.get('tx_hash'):return True
    if grant and grant.get('status')=='REFUSED_NO_AUTO_RETRY':return False
    if not ready:return False
    try:return now>=int((grant or {}).get('retry_at',0))
    except (ValueError,TypeError):return True


def terminal_busy(response):
    """Reviewed CLI 0.10.5 definite unpaid refusal; never classify unknown."""
    return (isinstance(response,dict) and response.get('status') in (503,'503')
            and response.get('reason')=='faucet_busy' and response.get('code')=='FAUCET_REFUSED'
            and response.get('outcome') not in ('unknown','accepted','included','finalized')
            and response.get('action') not in ('fix_request','report_to_operator')
            and response.get('retryable') is not True
            and not any(response.get(k) for k in ('tx_hash','txHash','transactionHash')))

def retry_delay(response,attempts=1):
    """Honor both published CLI formats; unknown and 429 stay same nonce."""
    # One submission per existing 300s tick; honor longer server waits.
    retry=300 if terminal_busy(response) else max(900,min(3600,900*max(1,int(attempts))))
    if response.get('status') in (429,'429',403,'403') or response.get('code')=='RATE_LIMITED':retry=max(retry,3600)
    for k in ('retryAfterSeconds','retry_after_seconds'):
        v=response.get(k)
        if type(v) is int and v>0:retry=max(retry,v)
    return retry


def verified_maintenance(j):
    e=j.get('reconciliation')
    f=j.get('nonce_fence')
    if (j.get('state')!='PRECHECK_FAILED' or j.get('reason')!='PREPARED_NONCE_RETIRED_NO_OPEN'
            or not isinstance(e,dict) or not isinstance(f,dict)
            or e.get('state')!='PREPARED_NONCE_RETIRED'
            or e.get('channel')!=j.get('channel') or not j.get('channel')
            or not f.get('tx') or e.get('tx')!=f['tx']
            or any(e.get(k) is not True for k in ('finalized','exact_remark','success','no_compute_events','channel_absent','pool_clear'))
            or e.get('spent_raw')!='0' or e.get('reserved_raw')!='0'
            or e.get('voucher_raw')!=j.get('before_voucher')):return False
    try:
        return (int(e['nonce_after'])==int(f['nonce'])+1
                and e['nonce_before']==f['nonce']==j['before_nonce']
                and int(e['fee_raw'])>0
                and int(f['free_raw'])-int(e['free_raw'])==int(e['fee_raw']))
    except (KeyError,ValueError,TypeError):return False

def failure_policy(history,now):
    """Distinguish definitely unsigned prechecks from chain-exposed failures.
    Keep four paid/refunded failures per rolling 24h and two total failures
    per rolling 30m. A precheck cannot create a channel or spend fees.
    Anything ambiguous is counted against the paid ceiling.
    """
    recent=[];maintenance=[]
    for x in history:
        if x.get('state') not in ('REFUNDED','PRECHECK_FAILED'):continue
        stamp=float(x.get('phase_at_epoch',x['created']))
        if 0<=now-stamp<86400:
            if verified_maintenance(x):
                maintenance.append(int(x['reconciliation']['fee_raw']));continue
            unpaid=x['state']=='PRECHECK_FAILED' and not x.get('channel')
            recent.append((stamp,x,unpaid))
    paid=sorted(t for t,x,u in recent if not u)
    short=sorted(t for t,x,u in recent if now-t<1800)
    deadlines=[]
    if len(paid)>=4:deadlines.append(paid[-4]+86400)
    if len(short)>=2:deadlines.append(short[-2]+1800)
    # Failed funded channels stay quarantined longer than unsigned failures.
    # Recheck other reviewed miners rather than repeatedly selecting the same.
    quarantine={}
    for t,x,u in recent:
        until=t+(3600 if u else 21600)
        if until>now and x.get('miner') and not (u and str(x.get('reason','')).startswith('FEE_')):
            quarantine[x['miner']]=max(quarantine.get(x['miner'],0),until)
    return {'maintenance_24h':len(maintenance),'maintenance_fee_raw':str(sum(maintenance)),
            'paid_24h':len(paid),'precheck_24h':sum(u for t,x,u in recent),
            'all_30m':len(short),'next_allowed_epoch':max(deadlines,default=0),
            'quarantine':quarantine,'blocked':bool(deadlines)}


def choose(routes,history,now):
    """Reviewed routes only; bounded failure recovery and route isolation."""
    policy=failure_policy(history,now)
    if policy['blocked']:return []
    successes=[x for x in history if x.get('state')=='VOUCHER_VERIFIED']
    last=max(successes,key=lambda x:float(x.get('phase_at_epoch',x['created'])),default={}).get('miner')
    return sorted((x for x in routes if x['miner'] not in policy['quarantine']),key=lambda x:0 if x['miner']==last else 1)
