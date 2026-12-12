"""One explicitly authorized Testnet maintenance transaction under the existing lock.
No automatic retry, no new wallet, no scheduler changes, no mining or claim.
"""
import argparse,fcntl,json,os,shutil,subprocess,time
from pathlib import Path

def main():
    ap=argparse.ArgumentParser()
    mode=ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check',action='store_true',help='Read-only preflight; never load keys or submit')
    mode.add_argument('--confirm-testnet-fee',action='store_true',
                    help='Authorize one nonce-pinned Testnet system.remark; quoted fee <=0.025 FLOP, actual fee may differ')
    args=ap.parse_args()
    data=Path.home()/'.local/share/flop-agent'
    folder=data/'scored-sessions'
    lock=data/'runtime.lock'
    cli=shutil.which('flop')
    node=shutil.which('node')
    if not cli or not node or not lock.is_file():raise SystemExit('EXISTING_AGENT_REQUIRED')
    with lock.open('a+') as f:
        deadline=time.monotonic()+120
        while True:
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise SystemExit('RUNTIME_BUSY_NO_MAINTENANCE_SUBMITTED')
                time.sleep(1)
        ps=subprocess.check_output(['ps','-axo','command='],text=True)
        if any('scored_session.cjs' in line and ' run ' in line for line in ps.splitlines()):
            raise SystemExit('EXISTING_SIGNING_PROCESS_REVIEW_REQUIRED')
        active=[]
        for p in folder.glob('attempt-*.json'):
            j=json.loads(p.read_text())
            if j.get('state') not in ('VOUCHER_VERIFIED','REFUNDED','PRECHECK_FAILED'):active.append((p,j))
        if len(active)!=1:raise SystemExit('EXACTLY_ONE_ACTIVE_JOURNAL_REQUIRED')
        p,j=active[0]
        if j.get('nonce_fence'):raise SystemExit('FENCE_ALREADY_RECORDED_NO_RETRY')
        env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR') if k in os.environ}
        r=subprocess.run([node,str(Path(__file__).with_name('scored_session.cjs')),cli,
                          'retire-prepared-check' if args.check else 'retire-prepared',str(p),
                          'READ_ONLY' if args.check else 'CONFIRM_ONE_TESTNET_FEE'],
                         env=env,timeout=180,capture_output=True,text=True)
        # Do not print arbitrary dependency stderr or secrets. Structured result only.
        for line in reversed(r.stdout.splitlines()):
            try:result=json.loads(line)
            except ValueError:continue
            if isinstance(result,dict) and type(result.get('ok')) is bool:
                print(json.dumps(result));raise SystemExit(0 if result['ok'] and not r.returncode else 1)
        raise SystemExit('NO_STRUCTURED_MAINTENANCE_RESULT')
if __name__=='__main__':main()
