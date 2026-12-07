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
        if clock()>=next_refresh and clock()+45<deadline:
            refresh()
            next_refresh=clock()+REFRESH_INTERVAL
        next_sample=started+INTERVAL
    return None
