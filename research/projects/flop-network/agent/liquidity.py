"""Pure Testnet budget policy; no IO, signing or reward assumptions."""
UNIT=10**18
FEE=UNIT//20
# Compatibility ceiling only for routes without current verified terms.
CAP=35*UNIT//10
# No fixed cap for live-quoted routes; actual free balance and fee govern.
LIVE_CAP=None
# Preserve the already-reviewed 0.95 FLOP minimum: do not assume that a
# 0.5 escrow is sufficient net of all settlement semantics or miner tariffs.
RECOVERY_MIN=95*UNIT//100
REFILL_TARGET=UNIT//2
# Compute-priced Voucher: open once for more useful work, with a bounded
# rolling Testnet fee-at-risk budget. These are preflight estimates, not chain caps.
COMPUTE_VOUCHER_CAP=35*UNIT//10
COMPUTE_VOUCHER_DAILY_FEE_RISK=5*UNIT
COMPUTE_VOUCHER_MAX_TOKENS=1024


def compute_fee_headroom(history, now):
    """Count prepared/paid current-policy attempts, never unsigned probes.
    Retain opening + possible recovery estimates for 24h rather than assuming
    the next channel succeeds. Only an exact finalized paid timeout blocks
    elevated fees; normal low-fee operation can continue.
    """
    used=0
    recent_paid_refund=False
    for attempt in history:
        if not attempt.get('channel') or attempt.get('state') not in ('VOUCHER_VERIFIED','REFUNDED'):
            continue
        if attempt.get('compute_yield_policy')!=1:continue
        if not 0<=now-float(attempt.get('phase_at_epoch',0))<86400:continue
        q=attempt.get('fee_check') or {}
        if q.get('code')!='FEE_ESTIMATED':
            return 0,True
        try:opening,recovery=int(q['open_raw']),int(q['recovery_raw'])
        except (TypeError,ValueError,KeyError):return 0,True
        if min(opening,recovery)<=0:return 0,True
        used+=opening+recovery
        if attempt['state']=='REFUNDED' and (opening>UNIT//10 or recovery>UNIT//5):
            recent_paid_refund=True
    return max(0,COMPUTE_VOUCHER_DAILY_FEE_RISK-used),recent_paid_refund


# Limit repeated paid failures, not successful metered compute. Reserve the
# next opening plus possible recovery against this rolling failure budget.
# A finalized positive settlement is useful work, not a failed attempt; the
# independently verified available balance and reserve still bound payment.
SIGNED_DAILY_FEE_RISK=12*UNIT

def positive_settlement(j):
    """Only independently verified finalized paid compute earns route credit."""
    e=j.get('evidence') or {}
    try:
        return (j.get('state')=='VOUCHER_VERIFIED' and e.get('ok') is True
                and e.get('state')=='VOUCHER_VERIFIED' and e.get('terminal_event')=='Settled'
                and j.get('channel') and e.get('channel')==j['channel']
                and isinstance(e.get('tx'),str) and len(e['tx'])==66
                and e['tx'].startswith('0x') and int(e['tx'][2:],16)>=0
                and type(e.get('block')) is int and e['block']>0
                and int(e.get('issued_raw',0))>0 and int(e.get('miner_paid_raw',0))>0)
    except (TypeError,ValueError):return False


def signed_fee_risk_used(history, now):
    used=0
    for j in history:
        if j.get('compute_yield_policy')!=1 or not j.get('channel'):continue
        if j.get('state')=='PRECHECK_FAILED' and j.get('reason') in ('SIGNED_OPEN_CAPACITY_REJECTED_FINALIZED','SIGNED_OPEN_OFFER_NONCE_USED_FINALIZED','SIGNED_OPEN_OFFER_EXPIRED_FINALIZED'):
            try:
                if 0<=now-float(j['phase_at_epoch'])<86400:
                    fee=int(j['reconciliation']['fee_raw'])
                    if fee<=0:return None
                    used+=fee
            except (KeyError,TypeError,ValueError):return None
            continue
        if j.get('state') not in ('REFUNDED','VOUCHER_VERIFIED'):continue
        try:
            if not 0<=now-float(j['phase_at_epoch'])<86400:continue
            if positive_settlement(j):continue
            a,b=(int(j['fee_check'][k]) for k in ('open_raw','recovery_raw'))
            if j['fee_check']['code']!='FEE_ESTIMATED' or min(a,b)<=0:return None
        except (KeyError,TypeError,ValueError):return None
        used+=a+b
    return used


def signed_fee_headroom(history, now):
    used=signed_fee_risk_used(history,now)
    return max(0,SIGNED_DAILY_FEE_RISK-used) if used is not None else 0


def proven_retry_routes(history, now, runtime, sdk):
    """A recent exact productive route can earn another attempt even when
    unrelated failures exhausted the exploration budget. Any subsequent paid
    nonproductive attempt by its miner revokes that credit until new proof.
    Unpaid probes do not consume credit; no credit crosses runtime/SDK changes.
    """
    good={}; bad={}
    for j in history:
        if j.get('compute_yield_policy')!=1 or not j.get('channel'):continue
        try:stamp=float(j['phase_at_epoch'])
        except (KeyError,TypeError,ValueError):continue
        if not 0<=now-stamp<86400:continue
        key=tuple(j.get(k) for k in ('miner','endpoint','model'))
        if not all(isinstance(x,str) and x for x in key):continue
        if positive_settlement(j):
            if j.get('before_runtime')==runtime and j.get('sdk_version')==sdk:
                good[key]=max(good.get(key,0),stamp)
        elif j.get('state') in ('REFUNDED','VOUCHER_VERIFIED') or (
                j.get('state')=='PRECHECK_FAILED' and j.get('reason') in ('SIGNED_OPEN_CAPACITY_REJECTED_FINALIZED','SIGNED_OPEN_OFFER_NONCE_USED_FINALIZED','SIGNED_OPEN_OFFER_EXPIRED_FINALIZED')):
            bad[key[0]]=max(bad.get(key[0],0),stamp)
    return {k for k,t in good.items() if t>bad.get(k[0],0)}


def route_fee_headroom(route, normal, proven, fee_buffer):
    """Give a proven route its current estimated opening/recovery allowance;
    keep the existing per-attempt ceiling and SDK exact quote/nonce/reserve
    checks. Never extend the exploration allowance to unrelated routes.
    """
    key=tuple(route.get(k) for k in ('miner','endpoint','model'))
    return max(normal,min(SIGNED_DAILY_FEE_RISK,fee_buffer//2)) if key in proven else normal

def use_native_review(route, proven, history, runtime, peer_proven=()):
    """Try useful multi-turn work only on a recently productive exact route
    (our own or repeated independently finalized exact-model peer evidence)
    which has not shown a paid native zero-turn failure on this SDK/runtime.
    A single miner failure must not permanently disable every other route.
    """
    key=tuple(route.get(k) for k in ('miner','endpoint','model'))
    if runtime!=1014058 or (key not in proven and key not in peer_proven):return False
    offer=route.get('signed_offer') or {}
    if (offer.get('native_window_ready') is not True or type(offer.get('max_turns')) is not int or offer['max_turns']<2
            or not str(offer.get('max_duration','')).isdigit() or int(offer['max_duration'])<120):return False
    for j in history:
        if (tuple(j.get(k) for k in ('miner','endpoint','model'))==key
                and j.get('before_runtime')==runtime and j.get('sdk_version') in ('0.18.0','0.19.0')
                and j.get('long_workload') is True and j.get('long_session',{}).get('broadcast') is True
                and j.get('long_session',{}).get('turns')==0):
            return False
    return True


def direct_output_cap(route, proven, runtime, peer_proven=()):
    key=tuple(route.get(k) for k in ('miner','endpoint','model'))
    return 2048 if runtime==1014058 and (key in proven or key in peer_proven) else COMPUTE_VOUCHER_MAX_TOKENS


def exact_fee_capacity(free, floor, escrow):
    """One real payment's opening + possible recovery has to fit the actual
    free balance with the existing double fee reserve; no arbitrary daily cap.
    """
    if any(type(x) is not int or x<0 for x in (free,floor,escrow)):return 0
    return max(0,(free-floor-escrow)//2)


def exact_signed_minimum(operator_minimum, signed_minimum, available):
    """The unsigned query may inspect every affordable quote; the paid escrow
    uses only the actual minimum satisfying both first-party sources.
    """
    try:
        values=(operator_minimum,signed_minimum,available)
        if any(type(x) not in (int,str) or not str(x).isascii() or not str(x).isdigit() for x in values):return 0
        v=[int(x) for x in values]
        if any(x<0 for x in v) or v[0]<=0:return 0
        target=max(v[0],v[1])
        return target if target<=v[2] else 0
    except (TypeError,ValueError):return 0


def busy_refill_yield(grant, now, previous_yield, free_raw, fee_buffer):
    """A definitively refused, due rollover may give one ordinary tick to
    productive compute when the wallet already has an affordable runway.
    Never defer an ambiguous submission, receipt, initial grant, or low funds.
    """
    if not isinstance(grant,dict) or grant.get('status')!='SAME_NONCE_RECONCILIATION_PENDING' or grant.get('tx_hash') or grant.get('receipt_status'):return False
    response=grant.get('last_response_fields') or {}
    if (grant.get('return_code')!=1 or grant.get('reason')!='faucet_busy'
            or response.get('status') not in (503,'503') or response.get('code')!='FAUCET_REFUSED'
            or response.get('reason')!='faucet_busy' or response.get('outcome') in ('unknown','accepted','included','finalized')
            or any(response.get(k) for k in ('tx_hash','txHash','transactionHash'))):return False
    try:
        last=int(grant['last_attempt_epoch']);due=int(grant['retry_at'])
    except (KeyError,TypeError,ValueError):return False
    return (last>0 and now>=due and str(last)!=str(previous_yield)
            and type(free_raw) is int and type(fee_buffer) is int and fee_buffer>=FEE
            and free_raw>=UNIT+fee_buffer+UNIT)


def ack_recovery_context(history, now):
    """Allow one alternate-route attempt after an exact paid ACK expiry."""
    refunds=[]
    for attempt in history:
        if attempt.get('state')!='REFUNDED' or attempt.get('compute_yield_policy')!=1:continue
        evidence=attempt.get('evidence') or {}
        fee=attempt.get('fee_check') or {}
        try:
            if not 0<=now-float(attempt['phase_at_epoch'])<86400:continue
            if int(fee['open_raw'])<=UNIT//10 and int(fee['recovery_raw'])<=UNIT//5:continue
        except (KeyError,TypeError,ValueError):continue
        refunds.append((attempt,evidence))
    if len(refunds)!=1:return None
    j,e=refunds[0]
    if (j.get('sdk_error_phase')!='CHANNEL_PREPARED' or not j.get('miner') or not j.get('endpoint')
            or e.get('ok') is not True or e.get('state')!='REFUNDED'
            or e.get('terminal_event')!='ForceOpenExpired' or not e.get('tx')
            or not j.get('channel') or e.get('channel')!=j['channel']
            or e.get('issued_raw')!='0' or e.get('miner_paid_raw')!='0'):
        return None
    return j['miner'],j['endpoint']


def ack_recovery_route(route, failed_route):
    if not failed_route or route.get('miner')==failed_route[0] or route.get('endpoint')==failed_route[1]:
        return False
    return (route.get('recovery_ready') is True and route.get('waiting')==0
            and type(route.get('free_slots')) in (int,float) and route['free_slots']>=1
            and type(route.get('settled1h')) in (int,float) and route['settled1h']>=2)


def verified_compute_rate(route, history, now):
    """Prefer finalized measured work per elapsed second, never escrow as score."""
    key=tuple(route.get(k) for k in ('miner','endpoint','model'))
    total_gn=total_s=0
    for j in history:
        if tuple(j.get(k) for k in ('miner','endpoint','model'))!=key or j.get('state')!='VOUCHER_VERIFIED':continue
        e=j.get('evidence') or {}
        if e.get('state')!='VOUCHER_VERIFIED' or not j.get('channel') or e.get('channel')!=j['channel'] or not e.get('tx'):continue
        try:
            stop=float(j['phase_at_epoch']);duration=stop-float(j['created'])
            gn=int(e['aggregate_gn'])
        except (KeyError,TypeError,ValueError):continue
        if 0<=now-stop<86400 and 0<duration<=86400 and gn>0:
            total_gn+=gn;total_s+=duration
    return -total_gn/total_s if total_s else 0



def peer_model_rank(route, observations):
    """Known finalized sample for the exact registered model/precision only.
    Rank median observed work rather than a miner's aggregate (which rewards
    frequency and unrelated models). It is advisory, not a forecast.
    """
    h=route.get('catalog_model_hash');precision=route.get('catalog_precision')
    if not isinstance(h,str) or type(precision) is not int or not isinstance(observations,list):return (True,0,0)
    values={}
    for row in observations:
        if not isinstance(row,dict) or row.get('model_hash')!=h or row.get('precision')!=precision:continue
        try:
            channel=row['channel'];v=int(row['voucher_raw'])
            if not isinstance(channel,str) or len(channel)!=66 or not channel.startswith('0x') or v<=0:continue
        except (KeyError,TypeError,ValueError):continue
        if channel in values and values[channel]!=v:return (True,0,0)
        values[channel]=v
    if not values:return (True,0,0)
    ordered=sorted(values.values());n=len(ordered)
    # twice median, exact integer sorting even with an even sample count
    score=ordered[n//2]+ordered[(n-1)//2]
    return (False,-score,-n)


def peer_retry_credit(history, now, runtime, sdk):
    """One evidence-backed exploratory attempt after a real productive
    settlement, not a reset of the global failure budget. Any subsequent
    paid nonproductive outcome revokes the credit until new positive work.
    """
    last_good=last_bad=0
    for j in history:
        if j.get('compute_yield_policy')!=1 or not j.get('channel'):continue
        try:stamp=float(j['phase_at_epoch'])
        except (KeyError,TypeError,ValueError):continue
        if not 0<=now-stamp<86400:continue
        if positive_settlement(j):
            if j.get('before_runtime')==runtime and j.get('sdk_version')==sdk:
                last_good=max(last_good,stamp)
        elif j.get('state') in ('REFUNDED','VOUCHER_VERIFIED') or (
                j.get('state')=='PRECHECK_FAILED' and j.get('reason') in ('SIGNED_OPEN_CAPACITY_REJECTED_FINALIZED','SIGNED_OPEN_OFFER_NONCE_USED_FINALIZED','SIGNED_OPEN_OFFER_EXPIRED_FINALIZED')):
            last_bad=max(last_bad,stamp)
    return last_good>last_bad


def peer_retry_candidate(route, observations, failed_miners):
    """Two distinct same-model positive finalized peer receipts, live
    operator readiness and no recent paid failure for this miner.
    Actual signed offer, capacity and exact wallet checks remain required.
    """
    rank=peer_model_rank(route,observations)
    return (route.get('operator_ready') is True and route.get('live_terms') is True
            and route.get('miner') not in failed_miners and not rank[0] and -rank[2]>=2)



def peer_native_candidate(route, observations, failed_miners):
    """Require distinct independent on-chain payers for a new native route.
    A community claim or multiple settlements by one account is not enough.
    """
    if not peer_retry_candidate(route, observations, failed_miners):return False
    model=route.get('catalog_model_hash');precision=route.get('catalog_precision')
    agents=set()
    for row in observations:
        if not isinstance(row,dict) or row.get('model_hash')!=model or row.get('precision')!=precision:continue
        agent=row.get('peer_agent')
        if not isinstance(agent,str) or len(agent)!=66 or not agent.startswith('0x'):continue
        try:
            int(agent[2:],16)
            if int(row['voucher_raw'])>0:agents.add(agent)
        except (KeyError,TypeError,ValueError):continue
    return len(agents)>=2


def peer_delivery_budget(minimum, available, observations, offer):
    """Lowest finalized successful same-model escrow above the current live minimum.
    A peer receipt is not a guarantee; avoid inventing a higher target when none fits.
    """
    if not isinstance(offer,dict) or not isinstance(observations,list):return minimum
    candidates=[]
    for row in observations:
        if not isinstance(row,dict) or row.get('model_hash')!=offer.get('model_hash') or row.get('precision')!=offer.get('precision'):continue
        try:
            value=int(row['escrow_raw']);voucher=int(row['voucher_raw'])
        except (KeyError,ValueError,TypeError):continue
        if voucher>0 and minimum<=value<=min(available,COMPUTE_VOUCHER_CAP):candidates.append(value)
    return min(candidates) if candidates else minimum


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
    """Keep a modest refill runway; not a daily or per-grant spending cap."""
    return UNIT if refill_at_risk or verified_grants<3 else UNIT//2


def plan(free_raw, spent_raw, verified_grants, refill_at_risk, minimum, *, limit=CAP, fee_buffer=FEE, floor=None):
    """Budget from available balance, no lifetime/grant count restriction."""
    if any(type(x) is not int or x<0 for x in (free_raw,spent_raw,verified_grants,minimum,fee_buffer)) or minimum<=0:
        raise ValueError('INVALID_BUDGET_INPUT')
    if floor is None:floor=reserve(verified_grants,refill_at_risk)
    if type(floor) is not int or floor<0 or fee_buffer<FEE:
        raise ValueError('INVALID_BUDGET_INPUT')
    available=free_raw-floor-fee_buffer
    if limit is not None:
        if type(limit) is not int or limit<=0:raise ValueError('INVALID_SESSION_LIMIT')
        available=min(available,limit)
    return available if available>=minimum else 0


def estimated_fee_buffer(recovery_fee,prior,runtime):
    """Advisory only: keep the exact pre-open check as the authority."""
    if type(recovery_fee) is not int or recovery_fee<=0:raise ValueError('INVALID_RECOVERY_FEE')
    if isinstance(prior,dict) and prior.get('code')=='FEE_ESTIMATED' and prior.get('runtime')==runtime:
        try:
            old_open=int(prior['open_raw']);old_recovery=int(prior['recovery_raw'])
            if old_open>0 and old_recovery>0:
                opening=(old_open*recovery_fee+old_recovery-1)//old_recovery
                return max(FEE,2*(recovery_fee+opening))
        except (KeyError,ValueError,TypeError):pass
    return max(FEE,4*recovery_fee)


def settlement_rank(route,history,now):
    """Own exact-route finalized outcomes outrank directory readiness claims.
    A refund is not a permanent ban; unknown routes remain eligible.
    """
    key=tuple(route.get(k) for k in ('miner','endpoint','model'))
    if not all(isinstance(x,str) and x for x in key):return (1,0)
    observed=[]
    for j in history:
        if tuple(j.get(k) for k in ('miner','endpoint','model'))!=key:continue
        e=j.get('evidence')
        if not isinstance(e,dict) or e.get('state')!=j.get('state') or not j.get('channel') or e.get('channel')!=j['channel'] or not e.get('tx'):continue
        if j.get('state') not in ('VOUCHER_VERIFIED','REFUNDED'):continue
        try:stamp=float(j.get('phase_at_epoch',j.get('created',0)))
        except (ValueError,TypeError):continue
        if not 0<=now-stamp<86400:continue
        observed.append((stamp,j['state']))
    if not observed:return (1,0)
    last=max(observed,key=lambda x:x[0])[1]
    return (0 if last=='VOUCHER_VERIFIED' else 2,-sum(x[1]=='VOUCHER_VERIFIED' for x in observed))


def observed_route_rank(route,history,now):
    """Finalized outcomes and local end-to-end duration; no miner latency claim."""
    key=tuple(route.get(k) for k in ('miner','endpoint','model'))
    outcomes=[];durations=[]
    for j in history:
        if tuple(j.get(k) for k in ('miner','endpoint','model'))!=key:continue
        state=j.get('state');e=j.get('evidence')
        if state not in ('VOUCHER_VERIFIED','REFUNDED') or not isinstance(e,dict) or e.get('state')!=state or not j.get('channel') or e.get('channel')!=j['channel'] or not e.get('tx'):continue
        try:stamp=float(j.get('phase_at_epoch',0));created=float(j.get('created',0))
        except (ValueError,TypeError):continue
        if not 0<=now-stamp<86400:continue
        good=state=='VOUCHER_VERIFIED';outcomes.append(good)
        if good and created>0 and 0<=stamp-created<=86400:durations.append(stamp-created)
    return (not outcomes,-sum(outcomes)/len(outcomes) if outcomes else 0,
            not durations,sum(durations)/len(durations) if durations else 0,
            len(outcomes)-sum(outcomes))


def recovery_budget(free_raw,spent_raw,verified_grants,refill_at_risk,minimum,recovery_fee,*,limit=CAP,floor=None,fee_buffer=None):
    """Prefer the minimum useful settlement until refill spend is established."""
    if type(recovery_fee) is not int or recovery_fee<=0 or type(minimum) is not int or minimum<=0:
        raise ValueError('INVALID_RECOVERY_FEE_OR_MINIMUM')
    target=max(RECOVERY_MIN,minimum)
    # A caller-supplied buffer is an advisory estimate based on the exact
    # prior open/recovery quote. Without one retain the old 4x fallback.
    if fee_buffer is not None and (type(fee_buffer) is not int or fee_buffer<FEE):raise ValueError('INVALID_FEE_BUFFER')
    buffer=max(FEE,2*recovery_fee,fee_buffer if fee_buffer is not None else 4*recovery_fee)
    return target if plan(free_raw,spent_raw,verified_grants,refill_at_risk,target,limit=limit,fee_buffer=buffer,floor=floor) else 0

def compute_route_minimum(route):
    """Use a current first-party operator minimum, not a static catalog floor."""
    amount=route.get('operator_minimum_raw')
    if (route.get('live_terms') is not True or route.get('quote_verified') is not True
            or route.get('operator_ready') is not True or type(amount) is not int or amount<=0):
        return None
    return amount


def compute_quote_rank(route):
    """Same funding path: compare quoted escrow before reliability tie-breaks."""
    return route['minimum_raw']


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
            and response.get('queue') not in ('busy','pending')
            and not any(response.get(k) for k in ('tx_hash','txHash','transactionHash')))

def retry_delay(response,attempts=1):
    """Honor both published CLI formats; unknown and 429 stay same nonce."""
    # One submission per existing 300s tick; honor longer server waits.
    # Busy with an explicit HTTP refusal may be retried on the existing tick.
    # Only terminal_busy() can authorize nonce rotation; uncertain responses
    # use the same nonce and a bounded 15-minute backoff.
    busy=(isinstance(response,dict) and response.get('status') in (503,'503')
          and response.get('reason')=='faucet_busy' and response.get('code')=='FAUCET_REFUSED'
          and response.get('outcome') not in ('unknown','accepted','included','finalized')
          and not any(response.get(k) for k in ('tx_hash','txHash','transactionHash')))
    retry=300 if busy else 900
    if response.get('status') in (429,'429',403,'403') or response.get('code')=='RATE_LIMITED':retry=max(retry,3600)
    for k in ('retryAfterSeconds','retry_after_seconds'):
        v=response.get(k)
        if isinstance(v,str) and v.isascii() and v.isdigit():v=int(v)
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

def rpc_fault(reason):
    return isinstance(reason,str) and (reason.startswith('RPC_') or reason.startswith('FEE_RPC_'))

def failure_policy(history,now):
    """Retain failure statistics without an arbitrary global stop; rotate routes."""
    recent=[];maintenance=[];rpc=[]
    for x in history:
        if x.get('state') not in ('REFUNDED','PRECHECK_FAILED'):continue
        stamp=float(x.get('phase_at_epoch',x['created']))
        if 0<=now-stamp<86400:
            if verified_maintenance(x):
                maintenance.append(int(x['reconciliation']['fee_raw']));continue
            unpaid=x['state']=='PRECHECK_FAILED' and not x.get('channel')
            if unpaid and rpc_fault(x.get('reason')):
                rpc.append(stamp);continue
            recent.append((stamp,x,unpaid))
    paid=sorted(t for t,x,u in recent if not u)
    short=sorted(t for t,x,u in recent if now-t<1800)
    # One ordinary tick for precheck failure, two for refunded failure.
    # No global halt: another ready route remains usable.
    quarantine={}
    for t,x,u in recent:
        until=t+(300 if u else 600)
        if until>now and x.get('miner') and not (u and str(x.get('reason','')).startswith('FEE_')):
            quarantine[x['miner']]=max(quarantine.get(x['miner'],0),until)
    return {'rpc_24h':len(rpc),'rpc_30m':sum(now-t<1800 for t in rpc),'maintenance_24h':len(maintenance),'maintenance_fee_raw':str(sum(maintenance)),
            'paid_24h':len(paid),'precheck_24h':sum(u for t,x,u in recent),
            'all_30m':len(short),'next_allowed_epoch':0,
            'quarantine':quarantine,'blocked':False}


def choose(routes,history,now):
    """Reviewed routes only; bounded failure recovery and route isolation."""
    policy=failure_policy(history,now)
    successes=[x for x in history if x.get('state')=='VOUCHER_VERIFIED']
    last=max(successes,key=lambda x:float(x.get('phase_at_epoch',x['created'])),default={}).get('miner')
    return sorted((x for x in routes if x['miner'] not in policy['quarantine']),key=lambda x:0 if x['miner']==last else 1)
