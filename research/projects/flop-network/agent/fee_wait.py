"""Bounded read-only polling inside the existing locked Agent tick."""
import time

INTERVAL=15
REFRESH_INTERVAL=60
TICK_BUDGET=240
SAMPLE_TIMEOUT=20


def poll_window(sample,refresh,deadline,*,clock=time.monotonic,sleep=time.sleep):
    """Sample start-to-start, stop on invalid/ready; never sign or retry payments.

    The caller owns the runtime lock and performs all original payment gates.
    Slow RPC calls reduce frequency; the deadline bounds new work, not remote I/O.
    """
    next_sample=clock()+INTERVAL
    next_refresh=clock()+REFRESH_INTERVAL
    for _ in range(16):
        if max(next_sample,clock())+SAMPLE_TIMEOUT+10>deadline:return None
        sleep(max(0,next_sample-clock()))
        if clock()+SAMPLE_TIMEOUT+10>deadline:return None
        started=clock()
        verdict,value=sample()
        if verdict!='WAIT':return verdict,value
        if refresh is not None and clock()>=next_refresh and clock()+45<deadline:
            refresh()
            next_refresh=clock()+REFRESH_INTERVAL
        next_sample=started+INTERVAL
    return None


def sdk_multiplier_verdict(w):
    """Cross-check the configured SDK override; affordability remains a separate check."""
    if not isinstance(w,dict):return 'INVALID'
    if w.get('runtime') not in (1014049,1014057,1014058):return 'READY' if w.get('runtime')==1014047 else 'INVALID'
    fields=[w.get(k) for k in ('sdk_fee_multiplier_raw','sdk_fee_finalized_raw','sdk_fee_limit_raw')]
    if any(not isinstance(v,str) or not v.isascii() or not v.isdigit() for v in fields):return 'INVALID'
    best,final,limit=map(int,fields)
    if min(best,final)<=0 or limit!=100*10**18:return 'INVALID'
    verdict='WAIT' if max(best,final)>limit else 'READY'
    return verdict if w.get('sdk_fee_gate')==verdict else 'INVALID'
