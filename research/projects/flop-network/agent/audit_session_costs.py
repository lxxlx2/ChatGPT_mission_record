#!/usr/bin/env python3
"""Bounded read-only current-grant fee and workload audit. No journal changes."""
import hashlib,json,os,re,shutil,sqlite3,subprocess
from pathlib import Path
from contextlib import closing
from grant_accounting import GENESIS,report,recent_grants,raw,hash_ok
DATA=Path.home()/'.local/share/flop-agent'
SOURCE=Path(__file__).resolve().parent
def text_digest(v):
    return hashlib.sha256(v.encode()).hexdigest() if isinstance(v,str) and v else None
def validate(j,r):
    e=j['evidence']
    return (r.get('ok') is True and r.get('code')=='OPENING_FEE_VERIFIED'
            and r.get('channel')==j['channel'] and r.get('terminal_tx')==e['tx']
            and hash_ok(r.get('opening_tx')) and hash_ok(r.get('opening_block_hash'))
            and type(r.get('opening_block')) is int and j['before_height']<r['opening_block']<=e['block']
            and raw(r.get('opening_fee_raw'))>0 and raw(r.get('opening_tip_raw'))>=0)
def audit(p,j,cli,node):
    out={'state':j['state'],'verified_output_tokens':j.get('output_tokens'),
         'prompt_sha256':text_digest(j.get('prompt')),'reply_sha256':text_digest(j.get('reply')),
         'reply_chars':len(j['reply']) if isinstance(j.get('reply'),str) else None,
         'verified_output_hash':j.get('verified_output_hash') if hash_ok(j.get('verified_output_hash')) else None,
         'verified_output_saved':bool(j.get('verified_output_base64')) if isinstance(j.get('verified_output_base64'),str) else False,
         'spent_raw':j['evidence'].get('spent_raw'),'terminal_fee_raw':j['evidence'].get('terminal_fee_agent_raw')}
    try:
        cp=subprocess.run([node,str(SOURCE/'scored_session.cjs'),cli,'audit-opening',str(p)],
                          capture_output=True,text=True,timeout=90,check=False)
        result={}
        for line in reversed(cp.stdout.splitlines()):
            try:
                x=json.loads(line)
                if isinstance(x,dict) and 'ok' in x:result=x;break
            except ValueError:pass
        if cp.returncode==0 and validate(j,result):
            out.update(opening_fee_raw=result['opening_fee_raw'],opening_block=result['opening_block'],
                       opening_tx=result['opening_tx'],opening_block_hash=result['opening_block_hash'],code='OPENING_FEE_VERIFIED')
        else:
            code=result.get('code')
            out['code']=code if isinstance(code,str) and re.fullmatch(r'[A-Z_]{1,100}',code) else 'OPENING_FEE_UNVERIFIED'
    except (OSError,subprocess.SubprocessError,ValueError,TypeError,KeyError):
        out['code']='OPENING_FEE_UNVERIFIED'
    return out
def main():
    cli=shutil.which('flop');node=shutil.which('node')
    if not cli or not node:raise SystemExit('CLI_OR_NODE_MISSING')
    with closing(sqlite3.connect((DATA/'monitor.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=4)) as c:
        kv=dict(c.execute('SELECT key,value FROM kv'))
    paths=[];rows=[]
    for p in sorted((DATA/'scored-sessions').glob('attempt-*.json')):
        if p.is_symlink():raise SystemExit('JOURNAL_SYMLINK_UNVERIFIED')
        j=json.loads(p.read_text())
        if not isinstance(j,dict):raise SystemExit('JOURNAL_UNVERIFIED')
        paths.append(p);rows.append(j)
    g=report(kv,rows)
    if not g:raise SystemExit('CURRENT_GRANT_UNVERIFIED')
    wallet=kv['wallet_address']
    base='initial-faucet-'+hashlib.sha256((GENESIS+':'+wallet).encode()).hexdigest()[:24]
    history=recent_grants(kv,rows,limit=4)
    if not history:raise SystemExit('GRANT_HISTORY_UNVERIFIED')
    keys={x['grant_key'] for x in history[-2:]}
    selected=[(p,j) for p,j in zip(paths,rows) if j.get('grant_key') in keys and j.get('state') in ('VOUCHER_VERIFIED','REFUNDED') and j.get('wallet')==wallet and j.get('genesis')==GENESIS and isinstance(j.get('evidence'),dict)]
    selected.sort(key=lambda pair:pair[1]['evidence'].get('block',0),reverse=True)
    # Latest four terminal sessions across current and previous grant.
    selected=selected[:4]
    results=[{**audit(p,j,cli,node),'grant_height':next(x['grant_height'] for x in history if x['grant_key']==j['grant_key'])} for p,j in selected]
    known=[r for r in results if r.get('code')=='OPENING_FEE_VERIFIED']
    print(json.dumps({'scope':'CURRENT_AND_PREVIOUS_GRANT_LATEST_FOUR_TERMINAL_SESSIONS','recent_grants':[{k:v for k,v in x.items() if k not in ('grant_key','grant_tx')} for x in history],'grant_raw':g['grant_raw'],
      'verified_current_grant_sessions':g['sessions'],'audited':len(results),'opening_fee_verified':len(known),
      'known_opening_fees_raw':str(sum(raw(r['opening_fee_raw']) for r in known)),
      'unknown_opening_fee_count':len(results)-len(known),'sessions':results,
      'note':'Partial audit; excludes failed pre-open calls, maintenance and other balance movements. Task digests are local evidence, not proof of workload quality.'},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
