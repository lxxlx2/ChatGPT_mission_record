"""Existing-only Mac source upgrade. No installer, new jobs, wallet or manual tick."""
from contextlib import closing
import argparse, fcntl, json, os, plistlib, re, sqlite3, subprocess, sys, time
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

def upgrade(repo,target,apply):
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
        for p in (data/"scored-sessions").glob("attempt-*.json"):
            j=json.loads(p.read_text())
            require(j.get("state") in ("REFUNDED","VOUCHER_VERIFIED","PRECHECK_FAILED"),"UNRECONCILED_SCORED_SESSION")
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
            return {"status":"SOURCE_AND_DASHBOARD_UPGRADED","old":old,"sha":target,"dashboard_pid":new["pid"],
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
    a=p.parse_args();print(json.dumps(upgrade(a.repo,a.target,a.apply),indent=2))
