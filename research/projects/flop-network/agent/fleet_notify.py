#!/usr/bin/env python3
"""Headless mail reporting of existing local FLOP records; no wallet operations."""
import argparse
from collections import Counter
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid

import fleet_report
from mail import init, enqueue, pump
from install import _write_private

ROOT=Path(__file__).resolve().parent
DATA=Path.home()/".local/share/flop-headless-report"
LABEL="com."+str(os.getuid())+".flop-headless-report"

def slot(now):
    n=now.astimezone(fleet_report.BKK)
    if n.hour<8:
        from datetime import timedelta
        n=n-timedelta(days=1)
        hour=20
    else:
        hour=20 if n.hour>=20 else 8
    return n.strftime("%Y%m%d")+"-"+str(hour).zfill(2)

def incidents(rows, failures):
    counts=Counter(reason for _,reason in failures)
    for r in rows:
        if r["errors"]: counts["JOURNAL_READ_ERROR"]+=1
        for key in ("health","score_health","cycle","gate"):
            if r[key] in {"REFILL_STALLED","INDEXER_NOT_READY","SCORING_IDLE","REFUND_STALLED","OBSERVATION_FAILED","CYCLE_CHECK_FAILED","CURRENT_NETWORK_OBSERVATION_FAILED","SCORED_JOURNAL_EVIDENCE_INVALID"}:
                counts[r[key]]+=1
    return dict(sorted(counts.items()))

def queue(conn, namespace, rows, failures, now):
    init(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS report_state(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    def existing(k):
        return conn.execute("SELECT 1 FROM flop_mail WHERE mail_key=?",(k,)).fetchone()
    digest="fleet-"+namespace+"-"+slot(now)
    if not existing(digest):
        enqueue(conn,digest,"[FLOP] 多钱包汇总 "+slot(now),fleet_report.render(rows,failures,now=now).rstrip())
    current=incidents(rows,failures)
    # Counts alone do not trigger repeated mail; only an incident class newly appearing.
    prior=conn.execute("SELECT value FROM report_state WHERE key='incidents'").fetchone()
    previous=json.loads(prior[0]) if prior else []
    new=sorted(set(current)-set(previous))
    if new:
        key="fleet-"+namespace+"-incident-"+uuid.uuid4().hex
        enqueue(conn,key,"[FLOP] 多钱包异常汇总",("新增异常："+ "；".join(k+":"+str(current[k]) for k in new)+"\n"+fleet_report.render(rows,failures,now=now)).rstrip())
    conn.execute("INSERT OR REPLACE INTO report_state VALUES ('incidents',?)",(json.dumps(sorted(current)),))
    conn.commit()

def run():
    cfg=json.loads((DATA/"config.json").read_text())
    with (DATA/"report.lock").open("a+") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {"status":"REPORT_ALREADY_RUNNING"}
        rows,failures=fleet_report.collect(cfg["directories"])
        with sqlite3.connect(DATA/"outbox.sqlite3") as c:
            c.row_factory=sqlite3.Row
            queue(c,cfg["namespace"],rows,failures,datetime.now(fleet_report.BKK))
            os.environ["FLOP_AGENT_DATA_DIR"]=str(DATA)
            return {"records":len(rows),"failures":len(failures),"delivery":pump(c)}

def install(dirs, oauth, recipient=None):
    if sys.platform!="darwin":raise RuntimeError("MACOS_REQUIRED")
    if not dirs:raise ValueError("EXISTING_RECORD_DIRECTORIES_REQUIRED")
    paths=[str(Path(d).expanduser().resolve()) for d in dirs]
    if any(not (Path(d)/"agent-identity.json").is_file() or not (Path(d)/"monitor.sqlite3").is_file() for d in paths):raise ValueError("EXISTING_RECORDS_NOT_FOUND")
    oauth=Path(oauth).expanduser().resolve()
    if not oauth.is_file():raise ValueError("EXISTING_GMAIL_OAUTH_FILE_REQUIRED")
    DATA.mkdir(parents=True,exist_ok=True,mode=0o700)
    os.chmod(DATA,0o700)
    config=DATA/"config.json"
    ns=json.loads(config.read_text())["namespace"] if config.is_file() else uuid.uuid4().hex
    _write_private(config,json.dumps({"namespace":ns,"directories":paths}).encode())
    mailcfg={"existing_oauth_file":str(oauth)}
    if recipient:mailcfg["recipient"]=recipient
    _write_private(DATA/"private-mail.json",json.dumps(mailcfg).encode())
    import plistlib
    file=Path.home()/"Library/LaunchAgents"/(LABEL+".plist")
    gui="gui/"+str(os.getuid())
    if file.exists():
        old=plistlib.loads(file.read_bytes())
        if old.get("Label")!=LABEL:raise ValueError("LABEL_MISMATCH")
        subprocess.run(["/bin/launchctl","bootout",gui,str(file)],capture_output=True)
    _write_private(file,plistlib.dumps({"Label":LABEL,"ProgramArguments":[sys.executable,str(ROOT/"fleet_notify.py"),"tick"],"RunAtLoad":True,"StartInterval":300,"StandardOutPath":str(DATA/"report.log"),"StandardErrorPath":str(DATA/"report-error.log")}))
    subprocess.run(["/bin/launchctl","bootstrap",gui,str(file)],check=True)
    return {"status":"REPORT_JOB_INSTALLED_DELIVERY_NOT_YET_VERIFIED","label":LABEL,"records":len(paths)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sp=p.add_subparsers(dest="action",required=True)
    sp.add_parser("tick")
    a=sp.add_parser("install")
    a.add_argument("--oauth",required=True)
    a.add_argument("--recipient")
    a.add_argument("directories",nargs="+")
    args=p.parse_args()
    result=run() if args.action=="tick" else install(args.directories,args.oauth,args.recipient)
    print(json.dumps(result,ensure_ascii=False))
if __name__=="__main__":main()
