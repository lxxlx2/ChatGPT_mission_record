"""Existing Testnet tick only; explicit local consent for bounded maintenance."""
import argparse,fcntl,json,math,os,subprocess,time
from pathlib import Path
GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
POLICY='SAME_NONCE_MAX_TWO_CANDIDATES_0025_FLOP_QUOTE'
def enabled(data,wallet):
    try:
        p=data/'auto-maintenance-consent.json'
        if p.is_symlink() or p.stat().st_mode&0o077:return False
        return json.loads(p.read_text())=={'purpose':'FLOP_TESTNET_ONLY','wallet':wallet,'genesis':GENESIS,'policy':POLICY}
    except (OSError,ValueError,TypeError):return False
def action(j,ev,now):
    if j.get('state')!='CHANNEL_PREPARED' or j.get('before_runtime')!=1014049 or j.get('sdk_version')!='0.16.0' or j.get('reported_tx'):
        return None
    if ev.get('ok') is not True or ev.get('nonce')!=j.get('before_nonce'):return None
    height=ev.get('height')
    if type(height) is not int or height<1:return None
    f=j.get('nonce_fence')
    if f is None:
        stamp=j.get('phase_at_epoch')
        if ev.get('state')=='CHANNEL_NOT_FOUND' and type(stamp) in (float,int) and math.isfinite(stamp) and now-stamp>=3600:
            return ('retire-prepared',height)
    elif (isinstance(f,dict) and not j.get('nonce_fence_history') and ev.get('state')=='FENCE_RECONCILIATION_PENDING'
          and type(f.get('height')) is int and height>=f['height']+128):
        return ('retry-prepared',height)
    return None
def signer_busy():
    ps=subprocess.check_output(['ps','-axo','command='],text=True,timeout=10)
    return any('scored_session.cjs' in line and any(x in line for x in (' run ',' retire-prepared ',' retry-prepared ')) for line in ps.splitlines())
def enable(data):
    ident=json.loads((data/'agent-identity.json').read_text())
    wallet=ident.get('address')
    if ident.get('purpose')!='FLOP_TESTNET_ONLY' or not isinstance(wallet,str) or not wallet:
        raise SystemExit('TESTNET_IDENTITY_REQUIRED')
    lock=data/'runtime.lock'
    if not lock.is_file():raise SystemExit('EXISTING_RUNTIME_REQUIRED')
    with lock.open('r+') as f:
        deadline=time.monotonic()+120
        while True:
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise SystemExit('RUNTIME_BUSY_NO_CHANGE')
                time.sleep(2)
        p=data/'auto-maintenance-consent.json'
        tmp=data/'auto-maintenance-consent.tmp'
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as out:
            json.dump({'purpose':'FLOP_TESTNET_ONLY','wallet':wallet,'genesis':GENESIS,'policy':POLICY},out)
            out.flush();os.fsync(out.fileno())
        os.replace(tmp,p)
    print('TESTNET_AUTO_MAINTENANCE_ENABLED')
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--enable-testnet-maintenance',action='store_true',required=True)
    parser.parse_args()
    enable(Path.home()/'.local/share/flop-agent')
