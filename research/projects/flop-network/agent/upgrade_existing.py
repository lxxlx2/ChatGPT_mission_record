"""Existing-only Mac source upgrade. No installer, new jobs, wallet or manual tick."""
from contextlib import closing
import argparse, fcntl, json, math, os, plistlib, re, shutil, sqlite3, subprocess, sys, time
from pathlib import Path
from urllib.request import urlopen

def cmd(*args, timeout=30):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=timeout).stdout.strip()

def require(ok,reason):
    if not ok: raise RuntimeError(reason)

def health(port):
    with urlopen(f"http://127.0.0.1:{port}/api/health",timeout=3) as r:
        return json.load(r)

def wait_health(port,sha,root,old_pid):
    for _ in range(30):
        try:
            h=health(port)
            if (h.get("service")=="flop-dashboard" and h.get("build")=="flop-dashboard-dynamic-port-v3"
                and h.get("git_head_sha")==sha and h.get("source_path")==str(root)
                and h.get("host")=="127.0.0.1" and h.get("port")==port
                and type(h.get("pid")) is int and h["pid"]>0 and h["pid"]!=old_pid):
                return h
        except (OSError,ValueError): pass
        time.sleep(1)
    raise RuntimeError("NEW_DASHBOARD_PROCESS_NOT_VERIFIED")

GENESIS="0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800"
TERMINAL={"REFUNDED","VOUCHER_VERIFIED","PRECHECK_FAILED"}
PRESERVE_OLD="d018879c1b4b86071a640297193b1913a03c852e"
FEE_FIX="38fd2129ae22608605a2041e0b5137e26bdd5db3"
ROOT="research/projects/flop-network/agent/"
PRESERVE_TARGET_DIFF={ROOT+p for p in ("upgrade_existing.py","test_upgrade_preserve.py","DEC12_JOINT_ACCEPTANCE.md")}

def preserve_shape(j,wallet):
    if not isinstance(j,dict):return False
    digits=lambda v:isinstance(v,str) and re.fullmatch(r"[0-9]+",v) is not None
    prev=j.get("previous_channels")
    stamp=j.get("phase_at_epoch")
    return (j.get("wallet")==wallet and j.get("genesis")==GENESIS
            and j.get("state")=="SDK_STARTED" and j.get("before_runtime")==1014049
            and j.get("sdk_version")=="0.16.0" and j.get("channel_scan_scope")=="WALLET_RESERVATIONS"
            and all(j.get(k) is None for k in ("channel","fee_check","reported_tx","nonce_fence"))
            and digits(j.get("before_nonce")) and j.get("before_nonce")==j.get("channel_scan_nonce")
            and digits(j.get("before_free_raw")) and digits(j.get("before_voucher"))
            and type(j.get("before_height")) is int and j["before_height"]>0
            and type(stamp) in (int,float) and math.isfinite(stamp) and 0<stamp<=time.time()
            and isinstance(prev,list) and len(prev)<=1000
            and all(isinstance(x,str) and re.fullmatch(r"0x[0-9a-fA-F]{64}",x) for x in prev)
            and len(set(prev))==len(prev))

def preserve_observation(j,balance,exposure):
    return (balance.get("ok") is True and balance.get("nonce")==j["before_nonce"]
            and balance.get("free_raw")==j["before_free_raw"] and balance.get("voucher_raw")==j["before_voucher"]
            and type(balance.get("height")) is int and balance["height"]>=j["before_height"]
            and exposure.get("ok") is False and exposure.get("code")=="WALLET_JOURNAL_UNVERIFIED"
            and exposure.get("spec")==exposure.get("liveSpec")==1014049
            and all(exposure.get(k)==j["before_nonce"] for k in ("nonce","bestNonce","poolNonce"))
            and all(exposure.get(k)=="0" for k in ("reserved","bestReserved","finalCount","bestCount")))

def read_journals(data):
    result={}
    for p in (data/"scored-sessions").glob("attempt-*.json"):
        require(p.is_file() and not p.is_symlink(),"JOURNAL_FILE_UNVERIFIED")
        result[p]=p.read_bytes()
    return result

def verify_preservable(root,data,old,target,git,journals,active):
    # This is a narrow migration, not an authorization to clear the intent.
    # Pin both source semantics and destination runtime code to reviewed commits.
    require(old==PRESERVE_OLD,"PRESERVE_SOURCE_NOT_REVIEWED")
    git("merge-base","--is-ancestor",FEE_FIX,target)
    require(set(git("diff","--name-only",FEE_FIX,target).splitlines())<=PRESERVE_TARGET_DIFF,
            "PRESERVE_TARGET_RUNTIME_CHANGED")
    require(len(active)==1,"PRESERVE_REQUIRES_ONE_ACTIVE_INTENT")
    ident=json.loads((data/"agent-identity.json").read_text())
    wallet=ident.get("address")
    require(ident.get("purpose")=="FLOP_TESTNET_ONLY" and isinstance(wallet,str) and bool(wallet),
            "PRESERVE_IDENTITY_UNVERIFIED")
    require(all(json.loads(v).get("wallet")==wallet and json.loads(v).get("genesis")==GENESIS
                for v in journals.values()),"PRESERVE_JOURNAL_IDENTITY_MISMATCH")
    j=active[0]
    require(preserve_shape(j,wallet),"PRESERVE_INTENT_SHAPE_UNVERIFIED")
    procs=cmd("ps","-axo","command")
    require(not any("scored_session.cjs" in line and (" run " in line or " retire-prepared " in line)
                    for line in procs.splitlines()),"PRESERVE_SESSION_PROCESS_ACTIVE")
    node,cli=shutil.which("node"),shutil.which("flop")
    require(node and cli,"PRESERVE_CLI_MISSING")
    def observe(mode):
        out=cmd(node,str(root/"scored_session.cjs"),cli,mode,"unused",timeout=120)
        for line in reversed(out.splitlines()):
            try:
                v=json.loads(line)
                if isinstance(v,dict) and "ok" in v:return v
            except ValueError:pass
        raise RuntimeError("PRESERVE_OBSERVATION_UNVERIFIED")
    require(preserve_observation(j,observe("balance"),observe("wallet-fast-check")),
            "PRESERVE_WALLET_STATE_UNVERIFIED")
    require(read_journals(data)==journals,"PRESERVE_JOURNAL_CHANGED")

def verify_pending_fence(root,data,old,target,git,journals,active):
    # Reviewed migration only; no journal mutation or new submission.
    require(old in {"f19e36b5d18c300e2fc068129a73b1fbf36d6cb7","595f5bfbb6935cf715dd514f7761c3a1a56e1609"},"PENDING_FENCE_SOURCE_NOT_REVIEWED")
    base="faeaf311dc46e488677f77a629d896b9f36f7cb2"
    git("merge-base","--is-ancestor",base,target)
    allowed={ROOT+x for x in ("nonce_fence.cjs","scored_session.cjs","scored.py","retire_prepared.py","upgrade_existing.py","test_nonce_fence.cjs","DEC12_JOINT_ACCEPTANCE.md")}
    require(set(git("diff","--name-only",base,target).splitlines())<=allowed,"PENDING_FENCE_TARGET_UNREVIEWED")
    require(len(active)==1,"EXACTLY_ONE_PENDING_FENCE_REQUIRED")
    ident=json.loads((data/"agent-identity.json").read_text())
    wallet=ident.get("address")
    require(ident.get("purpose")=="FLOP_TESTNET_ONLY" and isinstance(wallet,str) and bool(wallet),"PENDING_FENCE_IDENTITY")
    require(all(json.loads(v).get("wallet")==wallet and json.loads(v).get("genesis")==GENESIS for v in journals.values()),"PENDING_FENCE_FOREIGN_JOURNAL")
    j=active[0];f=j.get("nonce_fence")
    hx=lambda x:isinstance(x,str) and re.fullmatch(r"0x[0-9a-fA-F]{64}",x) is not None
    require(j.get("state")=="CHANNEL_PREPARED" and hx(j.get("channel")) and j.get("sdk_version")=="0.16.0"
            and j.get("before_runtime")==1014049 and isinstance(f,dict) and hx(f.get("tx")) and hx(f.get("head"))
            and f.get("runtime")==1014049 and f.get("era")==64 and f.get("nonce")==j.get("before_nonce")==j.get("channel_scan_nonce")
            and isinstance(f.get("nonce"),str) and f["nonce"].isascii() and f["nonce"].isdigit()
            and f.get("free_raw")==j.get("before_free_raw") and f.get("voucher_raw")==j.get("before_voucher")
            and not j.get("nonce_fence_history") and not j.get("reported_tx"),"PENDING_FENCE_SHAPE_UNVERIFIED")
    procs=cmd("ps","-axo","command")
    require(not any("scored_session.cjs" in line and any(x in line for x in (" run "," retire-prepared "," retry-prepared ")) for line in procs.splitlines()),"PENDING_FENCE_SIGNER_ACTIVE")
    require(read_journals(data)==journals,"PENDING_FENCE_JOURNAL_CHANGED")

def upgrade(repo,target,apply,preserve_unfunded=False,preserve_pending_fence=False):
    require(sys.platform=="darwin","MAC_REQUIRED")
    require(re.fullmatch(r"[0-9a-f]{40}",target) is not None,"PINNED_SHA_REQUIRED")
    repo=repo.resolve(); root=repo/"research/projects/flop-network/agent"
    data=Path.home()/".local/share/flop-agent"
    require(root.is_dir() and data.is_dir(),"EXISTING_AGENT_REQUIRED")
    git=lambda *a:cmd("git","-C",str(repo),*a,timeout=90)
    old=git("rev-parse","HEAD")
    require(not git("status","--porcelain","--untracked-files=no"),"TRACKED_CHANGES_PRESENT")
    require(git("rev-parse",target+"^{commit}")==target,"TARGET_NOT_FETCHED")
    git("merge-base","--is-ancestor",old,target)
    label="com."+str(os.getuid())+".flop-agent"
    gui="gui/"+str(os.getuid())+"/"
    jobs={}
    for name,script,action in (("tick","runtime.py","tick"),("dashboard","agent.py","dashboard")):
        job=label+"."+name
        p=Path.home()/"Library/LaunchAgents"/(job+".plist")
        v=plistlib.loads(p.read_bytes())
        args=v.get("ProgramArguments",[])
        require(v.get("Label")==job and len(args)==3 and Path(args[1]).resolve()==root/script
                and args[2]==action and Path(v.get("WorkingDirectory","")).resolve()==root,
                "EXISTING_JOB_SOURCE_MISMATCH_"+name)
        env=v.get("EnvironmentVariables",{})
        require(Path(env.get("FLOP_AGENT_DATA_DIR",str(data))).expanduser().resolve()==data.resolve(),
                "EXISTING_JOB_DATA_MISMATCH_"+name)
        require(Path(args[0]).is_file(),"EXISTING_PYTHON_MISSING_"+name)
        cmd("/bin/launchctl","print",gui+job)
        jobs[name]=(job,v,p,p.read_bytes())
    port=int(jobs["dashboard"][1]["EnvironmentVariables"].get("FLOP_DASHBOARD_PORT","18766"))
    require(1024<=port<=65535,"BAD_PORT")
    lock=data/"runtime.lock"
    require(lock.is_file(),"EXISTING_RUNTIME_LOCK_REQUIRED")
    with lock.open("r+") as handle:
        try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError("BUSY_EXISTING_AGENT_NO_CHANGE")
        tick=cmd("/bin/launchctl","print",gui+jobs["tick"][0])
        require(not re.search(r"(?m)^\s*pid\s*=\s*[1-9]\d*",tick),"TICK_PROCESS_ACTIVE_NO_CHANGE")
        with closing(sqlite3.connect((data/"monitor.sqlite3").as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
            require(c.execute("SELECT COUNT(*) FROM session_attempts WHERE chain_verified=0").fetchone()[0]==0,
                    "UNRECONCILED_LEGACY_SESSION")
        journals=read_journals(data)
        active=[json.loads(v) for v in journals.values() if json.loads(v).get("state") not in TERMINAL]
        if active:
            if preserve_pending_fence:
                verify_pending_fence(root,data,old,target,git,journals,active)
            else:
                require(preserve_unfunded,"UNRECONCILED_SCORED_SESSION")
                verify_preservable(root,data,old,target,git,journals,active)
        h=health(port)
        require(h.get("service")=="flop-dashboard" and h.get("source_path")==str(root)
                and h.get("git_head_sha")==old and type(h.get("pid")) is int,"OLD_DASHBOARD_NOT_VERIFIED")
        if not apply:return {"status":"UPGRADE_PREFLIGHT_PASS","old":old,"target":target}
        if old==target:return {"status":"ALREADY_AT_TARGET","sha":target,"dashboard_pid":h["pid"]}
        changed=False
        try:
            git("checkout","--detach",target);changed=True
            require(git("rev-parse","HEAD")==target,"CHECKOUT_MISMATCH")
            cmd("/bin/launchctl","kickstart","-k",gui+jobs["dashboard"][0])
            new=wait_health(port,target,root,h["pid"])
            for _,_,p,original in jobs.values():require(p.read_bytes()==original,"JOB_CONFIG_CHANGED")
            cmd("/bin/launchctl","print",gui+jobs["tick"][0])
            require(read_journals(data)==journals,"JOURNAL_CHANGED_DURING_UPGRADE")
            return {"status":"SOURCE_AND_DASHBOARD_UPGRADED","old":old,"sha":target,"dashboard_pid":new["pid"],
                    "preserved_unreconciled_intents":len(active),"intent_reconciled":False,
                    "tick_next_scheduled_run_unverified":True,"wallet_and_job_configuration_unchanged":True}
        except Exception:
            if changed:
                git("checkout","--detach",old)
                try:pid=health(port).get("pid")
                except (OSError,ValueError):pid=None
                cmd("/bin/launchctl","kickstart","-k",gui+jobs["dashboard"][0])
                wait_health(port,old,root,pid)
                print("ROLLBACK_SOURCE_AND_DASHBOARD_VERIFIED",file=sys.stderr)
            raise

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--repo",required=True,type=Path);p.add_argument("--target",required=True);p.add_argument("--apply",action="store_true")
    p.add_argument("--preserve-unfunded-intent",action="store_true")
    p.add_argument('--preserve-pending-fence',action='store_true')
    a=p.parse_args();print(json.dumps(upgrade(a.repo,a.target,a.apply,a.preserve_unfunded_intent,a.preserve_pending_fence),indent=2))
