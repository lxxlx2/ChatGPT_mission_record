"""Pure Testnet budget policy; no IO, signing or reward assumptions."""
UNIT=10**18
FEE=UNIT//4
CAP=35*UNIT//10
LIVE_CAP=5*UNIT
GRANT_CAP=95*UNIT//10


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


def choose(routes,history,now):
    """Allowlisted candidates only. Prefer last successful route, avoid failures.
    At most four failed attempts in a rolling 24h, two per rolling 30 min.
    Existing active/unknown journal is handled before invoking this function.
    """
    def age(x):return now-float(x.get('phase_at_epoch',x['created']))
    recent=[x for x in history if x.get('state') in ('REFUNDED','PRECHECK_FAILED') and 0<=age(x)<86400]
    if len(recent)>=4:return []
    if sum(age(x)<1800 for x in recent)>=2:return []
    recent_failed={x.get('miner') for x in recent if age(x)<1800}
    successes=[x for x in history if x.get('state')=='VOUCHER_VERIFIED']
    last=max(successes,key=lambda x:float(x['created']),default={}).get('miner')
    return sorted((x for x in routes if x['miner'] not in recent_failed),key=lambda x:0 if x['miner']==last else 1)
