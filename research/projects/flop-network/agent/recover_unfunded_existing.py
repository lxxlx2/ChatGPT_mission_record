"""Existing-only unfunded intent recovery. No signer, extrinsic or new session."""
import fcntl,json,sqlite3,subprocess
from pathlib import Path
from contextlib import closing
from scored import child,unfunded_v2_evidence,retire_unfunded_v2,GENESIS

def main():
    data=Path.home()/".local/share/flop-agent"
    with (data/"runtime.lock").open("r+") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError("EXISTING_TICK_BUSY_NO_CHANGE")
        ident=json.loads((data/"agent-identity.json").read_text())
        wallet=ident["address"]
        if ident.get("purpose")!="FLOP_TESTNET_ONLY":raise RuntimeError("IDENTITY_UNVERIFIED")
        paths=list((data/"scored-sessions").glob("attempt-*.json"))
        active=[]
        for p in paths:
            j=json.loads(p.read_text())
            if j.get("wallet")!=wallet or j.get("genesis")!=GENESIS:raise RuntimeError("JOURNAL_IDENTITY")
            if j.get("state") not in ("PRECHECK_FAILED","VOUCHER_VERIFIED","REFUNDED"):active.append((p,j))
        if len(active)!=1:raise RuntimeError("EXACTLY_ONE_ACTIVE_INTENT_REQUIRED")
        p,j=active[0]
        if p.is_symlink():raise RuntimeError("JOURNAL_SYMLINK")
        # No concurrent orphan session runner may remain after a prior tick.
        procs=subprocess.check_output(["ps","-axo","command"],text=True)
        if any("scored_session.cjs" in line and (" run " in line or " retire-prepared " in line) for line in procs.splitlines()):
            raise RuntimeError("EXISTING_SESSION_PROCESS_NO_CHANGE")
        with closing(sqlite3.connect((data/"monitor.sqlite3").as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
            kv=dict(c.execute("SELECT key,value FROM kv"))
            if c.execute("SELECT 1 FROM session_attempts WHERE chain_verified=0 LIMIT 1").fetchone():
                raise RuntimeError("LEGACY_UNKNOWN_SESSION")
        ev=child("scored_session.cjs",["reconcile-unfunded-v2",p,kv.get("channel_scan_report","{}")],180)
        print(json.dumps(ev,indent=2),flush=True)
        if not unfunded_v2_evidence(j,ev,wallet):raise RuntimeError("UNFUNDED_PROOF_NOT_ESTABLISHED_NO_CHANGE")
        retire_unfunded_v2(p,j,ev,wallet)
        print(json.dumps({"status":"UNFUNDED_INTENT_RECONCILED","state":"PRECHECK_FAILED","signed_requests":0,"spent_raw":"0"}))
if __name__=="__main__":main()
