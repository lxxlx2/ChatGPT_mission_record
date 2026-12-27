"""Bounded scored Testnet sessions in the existing tick, with durable intent.
No new scheduler or identity. Failed/unknown channels never count as spend.
"""
import hashlib,json,os,signal,subprocess,shutil,time
from decimal import Decimal
from pathlib import Path
from agent import DATA,utc
import faucet
import liquidity
import miner_routes
import fee_wait
import auto_recovery
from cycle import get,put,emit,GENESIS,UNIT

# Fixed reviewed endpoint/identity pairs; per-session proof still mandatory.
# Operator reports #1884 comments 7283757475 and 7284141588. Prefer our verified route.
ROUTES=(
    dict(miner='5GeLCDCkEJFpsSprKtaeh8JLmoWPkSTRXRjPGG3Xj8eRRim4',endpoint='https://edge-16.f.tensormesh.app',model='qwen/qwen3-8b',minimum_raw=950000000000000000),
    dict(miner='5FhWcieMmxQTPShrMwvirtjgDzYL8KSYg9bfimcgZG17RPkp',endpoint='https://m7.138-201-203-184.sslip.io',model='qwen/qwen3-8b',minimum_raw=3500000000000000000),
    dict(miner='5FNcP6DJeVoxipbzDsv77sHPQQnB93JcRK4yWnA4857pnJhU',endpoint='https://miner08.95-216-35-23.sslip.io',model='qwen/qwen3-8b',minimum_raw=950000000000000000),
    dict(miner='5CLZPDADxCbkvpVnYRb4yCQ5KX7VbzCeqnGZyHwruzB4YTjF',endpoint='https://miner02.95-216-35-23.sslip.io',model='qwen/qwen3-8b',minimum_raw=950000000000000000),
)
TASKS=(
    'Review the current inference and refill reliability evidence. Identify the next three engineering checks and prioritize them.',
    'Produce a concise incident triage checklist for the observed refund and unconfirmed claim states. Distinguish evidence from hypotheses.',
    'Audit the current reserve and expenditure constraints. Explain which invariant should prevent an unsafe next payment.',
    'Propose concrete verification cases for finalized settlement, duplicate claim handling and an interrupted client, based on the current measurements.',
    'Summarize the agent operational state for the next handoff. List only the remaining actionable blockers.',
    'Review the latest change in settled spending and recommend what chain evidence should be retained for audit.',
    'Assess the observed miner failure frequency and recommend a conservative availability and latency check.',
    'Explain which current observed values establish successful compute, and which still require independent confirmation.',
    'Draft a compact end-of-cycle reliability report including known successes, failures and next verification.',
    'Check the distinction between local ledger state and finalized chain data and identify a missing reconciliation test.',
)
def research_prompt(c,task,free,spent,grants,failures):
    # Only bounded public testnet operational measurements; no credentials, address,
    # local paths, email text, prior model output, or private user content.
    claim=get(c,'faucet_claim_status','UNVERIFIED')
    if claim not in ('CHAIN_FINALIZED','SAME_NONCE_RECONCILIATION_PENDING','REFUSED_NO_AUTO_RETRY','CLI_FINALIZED_REPORTED','OUTCOME_UNKNOWN_PRECOMMITTED','NOT_ATTEMPTED_OR_NOT_RECORDED'):claim='UNVERIFIED'
    data=dict(finalized_free_raw=str(free),verified_scored_spent_raw=str(spent),verified_grants=grants,observed_failed_attempts=failures,claim_status=claim)
    return TASKS[task%len(TASKS)]+' Current Testnet operational measurements: '+json.dumps(data,sort_keys=True)+'. Return a practical engineering note with a quantitative check of the supplied figures, an explanation of the actual inference voucher tariff (0.00000002 FLOP per verified G_n) versus fees and miner payout, concrete read-only diagnostics with expected evidence, and a prioritized handoff checklist. Distinguish observed facts from unknowns; avoid filler. Do not invent data, suggest bypassing eligibility, or request additional payment.'
def child(script,args,timeout):
    cli=faucet.inference_cli();node=shutil.which('node')
    if not cli or not node:raise ValueError('CLI_MISSING')
    env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR') if k in os.environ}
    if script=='scored_session.cjs' and getattr(child,'read_rpc',None):
        env['FLOP_READ_RPC']=child.read_rpc
    p=subprocess.Popen([node,str(Path(__file__).with_name(script)),cli,*map(str,args)],env=env,
      stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,start_new_session=True)
    try:out,_=p.communicate(timeout=timeout)
    except (subprocess.TimeoutExpired,KeyboardInterrupt):
        os.killpg(p.pid,signal.SIGTERM)
        try:p.wait(timeout=10)
        except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
        return {'ok':False,'code':'PROCESS_TIMEOUT'}
    for line in reversed(out.splitlines()):
        try:
            v=json.loads(line)
            if isinstance(v,dict) and 'ok' in v:
                reports=v.get('rpc_selection')
                if script=='scored_session.cjs' and isinstance(reports,list):
                    for observation in reversed(reports):
                        if observation.get('code')=='RPC_FRESHNESS_READY' and observation.get('endpoint') in ('wss://testnet.flop.network','wss://flop-testnet-rpc.publicnode.com','https://testnet.flop.network/'):
                            child.read_rpc=observation['endpoint'];break
                return v
        except ValueError:pass
    return {'ok':False,'code':'NO_STRUCTURED_RESULT'}
def record_verified(c,j,ev):
    """Preserve earlier unscored evidence, associate scored spend with its grant."""
    if ev.get('state')!='VOUCHER_VERIFIED' or ev.get('channel')!=j.get('channel') or not isinstance(ev.get('tx'),str) or int(ev['issued_raw'])<=0 or int(ev['spent_raw'])<=0 or int(ev['spent_raw'])>int(j['budget_raw']):
        raise ValueError('INVALID_SCORED_EVIDENCE')
    g=json.loads(get(c,j['grant_key'],'null'))
    if not g or g.get('status')!='CHAIN_FINALIZED' or g.get('address')!=j['wallet'] or g.get('genesis')!=GENESIS or int(ev['block'])<=int(g['block_number']):
        raise ValueError('SCORED_GRANT_MISMATCH')
    aid='cycle-'+hashlib.sha256(j['grant_key'].encode()).hexdigest()[:24]
    old=c.execute('SELECT chain_tx FROM session_attempts WHERE attempt_id=?',(aid,)).fetchone()
    if old and old[0]!=ev['tx']:aid='scored-'+j['channel'][2:]
    rec={'grant_key':j['grant_key'],'channel':j['channel'],'tx_hash':ev['tx'],'route':{'endpoint':j['endpoint'],'model':j['model']},'chain_evidence':{**ev,'finalized':True,'genesis':GENESIS,'wallet':j['wallet'],'miner':j['miner'],'grant_key':j['grant_key'],'block_number':ev['block'],'tx_hash':ev['tx']}}
    c.execute("""INSERT OR IGNORE INTO session_attempts
       (attempt_id,phase,started_utc,ended_utc,wallet,expected_genesis,miner,max_flop,cli_result,chain_verified,final_spent_flop,chain_tx)
       VALUES (?,?,?,?,?,?,?,?,?,1,?,?)""",(aid,'DIRECT_CHAIN_VERIFIED',utc(),utc(),j['wallet'],GENESIS,j['miner'],str(Decimal(j['budget_raw'])/UNIT),json.dumps(rec),str(Decimal(ev['spent_raw'])/UNIT),ev['tx']))
    c.commit()
    row=c.execute('SELECT chain_verified,chain_tx FROM session_attempts WHERE attempt_id=?',(aid,)).fetchone()
    if not row or row[0]!=1 or row[1]!=ev['tx']:raise ValueError('SCORED_LEDGER_CONFLICT')
    put(c,'last_verified_session_utc',utc())
    emit(c,'scored-voucher-'+j['channel'][2:],'[FLOP] 正式 Voucher 已链上核验','本次 Voucher：'+str(Decimal(ev['issued_raw'])/UNIT)+'\n交易：'+ev['tx']+'\n最终区块：'+str(ev['block']))

def valid_fence_hash(value):
    return isinstance(value,str) and len(value)==66 and value.startswith('0x') and all(ch in '0123456789abcdefABCDEF' for ch in value[2:])

def unfunded_v2_evidence(j,ev,wallet):
    """Accept only the exact reviewed unfunded journal and full public proof."""
    if not isinstance(ev,dict) or not isinstance(j,dict):return False
    digits=lambda x:isinstance(x,str) and x.isascii() and x.isdigit()
    prev=j.get('previous_channels')
    return (j.get('state')=='SDK_STARTED' and j.get('wallet')==wallet and j.get('genesis')==GENESIS
            and j.get('before_runtime')==1014049 and j.get('sdk_version')=='0.16.0'
            and j.get('channel_scan_scope')=='WALLET_RESERVATIONS'
            and all(j.get(k) is None for k in ('channel','fee_check','reported_tx','nonce_fence'))
            and digits(j.get('before_nonce')) and j.get('channel_scan_nonce')==j['before_nonce']
            and digits(j.get('before_free_raw')) and digits(j.get('before_voucher'))
            and type(j.get('before_height')) is int and j['before_height']>0
            and isinstance(prev,list) and len(prev)<=1000 and all(valid_fence_hash(x) for x in prev)
            and len(set(prev))==len(prev)
            and ev.get('ok') is True and ev.get('state')=='PRE_FUNDING_RECONCILED'
            and ev.get('runtime')==1014049 and ev.get('sdk_version')=='0.16.0'
            and ev.get('wallet')==wallet and ev.get('genesis')==GENESIS
            and all(ev.get(k)==j['before_nonce'] for k in ('nonce','best_nonce','pool_nonce'))
            and all(ev.get(k)=='0' for k in ('reserved_raw','best_reserved_raw','final_count','best_count','spent_raw'))
            and ev.get('voucher_raw')==j['before_voucher'] and ev.get('free_raw')==j['before_free_raw']
            and ev.get('best_free_raw')==j['before_free_raw']
            and ev.get('previous_count')==len(prev)
            and all(ev.get(k) is True for k in ('fee_marker_absent','channel_marker_absent','historical_account_match','historical_inventory_match','current_inventory_match'))
            and valid_fence_hash(ev.get('snapshot')) and valid_fence_hash(ev.get('finalized_hash'))
            and type(ev.get('snapshot_height')) is int and 0<ev['snapshot_height']<=j['before_height']
            and type(ev.get('height')) is int and ev['height']>j['before_height']
            and type(j.get('phase_at_epoch')) in (int,float) and time.time()-j['phase_at_epoch']>=3600)


def retire_unfunded_v2(p,j,ev,wallet):
    if not unfunded_v2_evidence(j,ev,wallet):raise ValueError('UNFUNDED_V2_EVIDENCE_INVALID')
    if json.loads(p.read_text())!=j:raise ValueError('JOURNAL_CHANGED')
    new={**j,'state':'PRECHECK_FAILED','reason':'SDK_PRE_FUNDING_ABORT_RECONCILED',
         'reconciliation':ev,'phase_at_epoch':time.time()}
    tmp=p.with_suffix('.unfunded-v2.tmp')
    with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as out:
        json.dump(new,out);out.flush();os.fsync(out.fileno())
    os.replace(tmp,p)

def runtime_cli_allowed(spec,version):
    # Explicit pairs; no implicit fallback for unknown or excluded runtimes.
    return version in {'1014042':('0.10.5','0.11.0'),
                       '1014047':('0.11.0','0.11.1'),
                       '1014049':('0.11.1',),
                       '1014057':('0.12.2','0.13.0'),'1014058':('0.13.0',)}.get(str(spec),())

def run_scored(c,wallet,*,call=child,allow_new=True,faucet_ready=False,route_loader=None):
    """Reconcile first, then bounded serial research while preserving refill runway."""
    poll_deadline=time.monotonic()+fee_wait.TICK_BUDGET
    live_call=call is child
    raw_call=call
    def call(script,args,timeout):
        result=raw_call(script,args,timeout)
        if live_call and script=='scored_session.cjs':
            reports=result.get('rpc_selection')
            if isinstance(reports,list):
                put(c,'scored_rpc_selection',json.dumps({'observed_at':utc(),'mode':str(args[0]),'reports':reports},sort_keys=True))
        return result
    def rpc_wait(result):
        reason=str(result.get('code',''))
        if not liquidity.rpc_fault(reason):return False
        put(c,'scored_last_sdk_result',reason)
        return True
    def state(s):
        put(c,'scored_status',s)
        return s
    if get(c,'scored_enabled','false')!='true':
        put(c,'scored_status','SCORED_PILOT_NOT_ENABLED');return None
    cli=faucet.inference_cli()
    version=subprocess.run([cli,'--version'],capture_output=True,text=True,timeout=20).stdout.strip() if cli else ''
    put(c,'scored_cli_version',version or 'UNVERIFIED')
    effective=get(c,'scored_runtime_effective_spec',get(c,'rpc_spec_version','1014042'))
    if not runtime_cli_allowed(effective,version):
        return state('SCORED_CLI_VERSION_REQUIRED')
    if c.execute('SELECT 1 FROM session_attempts WHERE chain_verified=0 LIMIT 1').fetchone():
        return state('SCORED_LEGACY_RECONCILIATION_REQUIRED')
    key=faucet.active_claim_key(c,wallet)
    # Resolve the newest independently finalized grant without moving the active nonce.
    grants=[];grant_times=[]
    for k,v in c.execute("SELECT key,value FROM kv WHERE key LIKE ?",(faucet.base_claim_key(wallet)+'%',)):
        try:g=json.loads(v)
        except ValueError:continue
        if g.get('status')=='CHAIN_FINALIZED' and g.get('address')==wallet and g.get('genesis')==GENESIS:
            grants.append((int(g['block_number']),k))
            stamp=g.get('timestamp_ms')
            grant_times.append(int(stamp) if str(stamp).isdigit() else None)
    if not grants:
        put(c,'scored_status','SCORED_NO_VERIFIED_GRANT')
        return None
    grant_key=max(grants)[1]
    folder=DATA/'scored-sessions';folder.mkdir(mode=0o700,exist_ok=True)
    paths=sorted(folder.glob('attempt-*.json'))
    active=[];done=[];failed=[]
    for p in paths:
        j=json.loads(p.read_text())
        if j.get('wallet')!=wallet or j.get('genesis')!=GENESIS:return state('SCORED_JOURNAL_IDENTITY_MISMATCH')
        if j.get('state')=='VOUCHER_VERIFIED':done.append(j)
        elif j.get('state') in ('REFUNDED','PRECHECK_FAILED'):failed.append(j)
        else:active.append((p,j))
    # Native multi-turn admission is route-specific, not a permanent global
    # ban triggered by a single miner. It still requires local paid success,
    # live signed terms and no prior paid native zero-turn for that exact route.
    put(c,'scored_long_route','PEER_OR_LOCAL_PROVEN_MULTITURN_WHEN_ALLOWED' if effective=='1014058' else 'DIRECT_ONLY')
    if len(active)>1:return state('SCORED_MULTIPLE_UNKNOWN')
    if active:
        p,j=active[0]
        recover_unfunded=(j.get('state')=='SDK_STARTED' and j.get('channel') is None
                          and j.get('fee_check') is None and j.get('reported_tx') is None
                          and effective=='1014047' and version=='0.11.0')
        recover_v2=(j.get('state')=='SDK_STARTED' and j.get('channel') is None
                    and j.get('fee_check') is None and j.get('reported_tx') is None
                    and effective=='1014049' and version=='0.11.1'
                    and j.get('before_runtime')==1014049 and j.get('sdk_version')=='0.16.0')
        if recover_v2:
            ev=call('scored_session.cjs',['reconcile-unfunded-v2',p,get(c,'channel_scan_report','{}')],180)
        elif recover_unfunded:
            # The last scan is the one recorded before this sole active intent.
            # The read-only adapter independently verifies the historical
            # snapshot and current nonce/balance/closure evidence.
            ev=call('scored_session.cjs',['reconcile-unfunded',p,get(c,'channel_scan_report','{}')],180)
        else:
            ev=call('scored_session.cjs',['inspect',p],90)
        if not ev.get('ok'):return state('SCORED_RPC_UNHEALTHY' if rpc_wait(ev) else 'SCORED_CHAIN_RECONCILIATION_PENDING')
        put(c,'scored_voucher_raw',ev.get('voucher_raw','UNVERIFIED'))
        put(c,'cycle_scoring','SCORED_AGENT_ASSET_OBSERVED')
        st=ev.get('state')
        if st in ('CHANNEL_NOT_FOUND','FENCE_RECONCILIATION_PENDING') and live_call and effective=='1014049':
            plan=auto_recovery.action(j,ev,time.time())
            if plan:
                if not auto_recovery.enabled(DATA,wallet):
                    return state('SCORED_MAINTENANCE_CONSENT_REQUIRED')
                try:busy=auto_recovery.signer_busy()
                except (OSError,subprocess.SubprocessError):busy=True
                if busy:return state('SCORED_MAINTENANCE_PROCESS_BUSY')
                mode,height=plan
                result=call('scored_session.cjs',[mode,p,'CONFIRM_ONE_TESTNET_FEE',str(height)],180)
                put(c,'scored_maintenance_report',json.dumps({'at':utc(),'mode':mode,'ok':result.get('ok'),'code':result.get('code'),'state':result.get('state'),'tx':result.get('tx'),'quoted_fee_raw':result.get('quoted_fee_raw')},sort_keys=True))
                if rpc_wait(result):return state('SCORED_RPC_UNHEALTHY')
                if result.get('state')=='FENCE_SUBMITTED_AWAIT_FINALITY':return state('SCORED_FENCE_RECONCILIATION_PENDING')
                return state('SCORED_MAINTENANCE_RECHECK')
            if st=='FENCE_RECONCILIATION_PENDING' and j.get('nonce_fence_history'):
                return state('SCORED_MAINTENANCE_BOTH_CANDIDATES_PENDING')
        if st=='PRE_FUNDING_RECONCILED' and recover_v2:
            if not unfunded_v2_evidence(j,ev,wallet):return state('SCORED_UNKNOWN_NO_CHANNEL')
            retire_unfunded_v2(p,j,ev,wallet)
            put(c,'scored_unfunded_reconciliation',json.dumps(ev,sort_keys=True))
            return state('SCORED_PRECHECK_FAILED')
        if st=='PRE_FUNDING_RECONCILED':
            if (not recover_unfunded or ev.get('genesis')!=GENESIS or ev.get('wallet')!=wallet
                    or ev.get('sdk_version')!='0.15.0' or ev.get('runtime')!=1014047
                    or ev.get('fee_marker_absent') is not True or ev.get('channel_marker_absent') is not True
                    or not isinstance(j.get('before_nonce'),str) or not j['before_nonce'].isdigit()
                    or any(ev.get(k)!=j['before_nonce'] for k in ('nonce','best_nonce','pool_nonce'))
                    or ev.get('voucher_raw')!=j.get('before_voucher') or ev.get('reserved_raw')!='0'
                    or ev.get('spent_raw')!='0' or ev.get('previous_count')!=len(j.get('previous_channels',[]))
                    or not isinstance(ev.get('height'),int) or ev['height']<1):
                return state('SCORED_UNKNOWN_NO_CHANNEL')
            # Preserve the original journal and attach the evidence. This is
            # an unsigned failure, not a paid failure or a settlement.
            j.update(state='PRECHECK_FAILED',reason='SDK_PRE_FUNDING_ABORT_RECONCILED',
                     reconciliation=ev,phase_at_epoch=time.time())
            tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(j));os.chmod(tmp,0o600);os.replace(tmp,p)
            put(c,'scored_unfunded_reconciliation',json.dumps(ev,sort_keys=True))
            return state('SCORED_PRECHECK_FAILED')
        if st=='PREPARED_NONCE_RETIRED':
            # An exact finalized, same-nonce maintenance remark is not a
            # scored settlement or a refund. Preserve the original channel ID
            # and report the finalized maintenance fee separately from miner failures.
            history=j.get('nonce_fence_history',[])
            if not isinstance(history,list) or len(history)>1:return state('SCORED_FENCE_RECONCILIATION_PENDING')
            candidates=[x for x in [*history,j.get('nonce_fence')] if isinstance(x,dict)]
            matches=[x for x in candidates if x.get('tx')==ev.get('tx')]
            if len(matches)!=1:return state('SCORED_FENCE_RECONCILIATION_PENDING')
            f=matches[0]
            def digits(x):return isinstance(x,str) and x.isascii() and x.isdigit()
            if (not isinstance(f,dict) or j.get('state')!='CHANNEL_PREPARED'
                    or j.get('before_runtime')!=1014049 or ev.get('runtime')!=1014049
                    or ev.get('wallet')!=wallet or ev.get('genesis')!=GENESIS
                    or ev.get('channel')!=j.get('channel') or not valid_fence_hash(f.get('tx'))
                    or ev.get('tx')!=f['tx'] or not valid_fence_hash(ev.get('block_hash'))
                    or not digits(f.get('nonce')) or f['nonce']!=j.get('before_nonce')
                    or ev.get('nonce_before')!=f['nonce'] or not digits(ev.get('nonce_after'))
                    or int(ev['nonce_after'])!=int(f['nonce'])+1
                    or type(ev.get('block')) is not int or type(f.get('height')) is not int
                    or ev['block']<=f['height']
                    or any(ev.get(k) is not True for k in ('finalized','exact_remark','success','no_compute_events','channel_absent','pool_clear'))
                    or ev.get('reserved_raw')!='0' or ev.get('spent_raw')!='0'
                    or ev.get('voucher_raw')!=j.get('before_voucher')
                    or not digits(f.get('free_raw')) or f['free_raw']!=j.get('before_free_raw')
                    or not digits(ev.get('free_raw')) or not digits(ev.get('fee_raw'))
                    or int(ev['fee_raw'])<=0 or int(f['free_raw'])-int(ev['free_raw'])!=int(ev['fee_raw'])):
                return state('SCORED_FENCE_RECONCILIATION_PENDING')
            j['nonce_fence_history']=[x for x in candidates if x is not f]
            j['nonce_fence']=f
            j.update(state='PRECHECK_FAILED',reason='PREPARED_NONCE_RETIRED_NO_OPEN',
                     reconciliation=ev,phase_at_epoch=time.time())
            tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(j));os.chmod(tmp,0o600);os.replace(tmp,p)
            put(c,'scored_nonce_fence_reconciliation',json.dumps(ev,sort_keys=True))
            return state('SCORED_PREPARED_NONCE_RETIRED')
        if st=='SIGNED_MORTAL_DIRECT_OPEN_RECONCILED':
            # Exact signed bytes and finalized era death are stronger than a
            # wall-clock estimate. No re-sign or duplicate spend is necessary.
            try:
                m=j['opening_signed']
                valid=(effective=='1014058' and j['before_runtime']==ev['runtime']==1014058
                       and j['sdk_version'] in ('0.18.0','0.19.0') and j['state']=='CHANNEL_PREPARED'
                       and not j.get('reported_tx') and not j.get('nonce_fence')
                       and ((j.get('long_session',{}).get('prepared') is not True and j.get('long_session',{}).get('broadcast') is not True)
                            or (j.get('long_workload') is True and j.get('long_open_tx')==m['tx']
                                and j.get('long_session',{}).get('prepared') is True
                                and j.get('long_session',{}).get('broadcast') is True
                                and type(j['long_session'].get('turns')) is int and j['long_session']['turns']==0
                                and j['long_session'].get('output_tokens')==j['long_session'].get('aggregate_gn')=='0'
                                and not j.get('verified_output_hash')))
                       and j['channel_scan_scope']=='WALLET_RESERVATIONS' and j['channel_scan_nonce']==m['nonce']==j['before_nonce']
                       and j['fee_check']['code']=='FEE_ESTIMATED' and j['fee_check']['open_tip_raw']==m['tip_raw']
                       and ev['reason']=='SIGNED_MORTAL_DIRECT_OPEN_NO_SPEND' and ev['wallet']==wallet and ev['genesis']==GENESIS and ev['channel']==j['channel']
                       and all(valid_fence_hash(ev[k]) and ev[k]==m[k] for k in ('tx','call_hash','anchor_hash'))
                       and valid_fence_hash(ev['finalized_hash']) and ev['era_birth']==m['era_birth']>=j['before_height']
                       and m['era_period']==128 and ev['era_death']==m['era_death']==m['era_birth']+128 and ev['height']>ev['era_death']
                       and all(ev[k]==j['before_nonce'] for k in ('nonce','best_nonce','pool_nonce','anchor_nonce'))
                       and all(ev[k]==j['before_free_raw'] for k in ('free_raw','best_free_raw','anchor_free_raw'))
                       and ev['voucher_raw']==j['before_voucher'] and ev['reserved_raw']==ev['spent_raw']=='0'
                       and all(ev[k] is True for k in ('channel_absent','tombstone_absent','zero_exposure','fresh')))
            except (KeyError,TypeError,ValueError,OverflowError):
                valid=False
            if not valid:return state('SCORED_CHANNEL_NOT_FOUND')
            if json.loads(p.read_text())!=j:return state('SCORED_CHAIN_RECONCILIATION_PENDING')
            j.update(state='PRECHECK_FAILED',reason=ev['reason'],reconciliation=ev,phase_at_epoch=time.time())
            tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(j));os.chmod(tmp,0o600);os.replace(tmp,p)
            return state('SCORED_SIGNED_MORTAL_DIRECT_OPEN_RECONCILED')
        if st=='EXPIRED_DIRECT_OPEN_RECONCILED':
            # The pinned SDK direct opening uses a mortal extrinsic. A finalized
            # post-error timestamp plus its full era, expired offer, unchanged
            # account and independent absence prove no payment remains possible.
            try:
                error_at=j.get('sdk_error_at_epoch',j['phase_at_epoch'])
                period=max(4,min(65536,1<<(min(int(ev['block_hash_count']),300000//int(ev['block_ms'])+5)-1).bit_length()))
                valid=(effective=='1014058' and j['before_runtime']==ev['runtime']==1014058
                       and j['sdk_version'] in ('0.18.0','0.19.0') and j['state']=='CHANNEL_PREPARED'
                       and j['sdk_error_phase']=='CHANNEL_PREPARED' and j['sdk_error_code']=='SDK_OR_RPC_ERROR'
                       and j['sdk_transport_trace']==[] and not j.get('reported_tx') and not j.get('nonce_fence')
                       and j.get('long_session',{}).get('prepared') is not True and j.get('long_session',{}).get('broadcast') is not True
                       and ev['reason']=='EXPIRED_DIRECT_OPEN_NO_SPEND' and ev['wallet']==wallet and ev['genesis']==GENESIS and ev['channel']==j['channel']
                       and ev['sdk_error_at_epoch']==error_at and ev['expiry']==int(j['signed_offer']['expiry'])
                       and ev['height']>ev['expiry']>j['before_height'] and ev['anchor_height']>j['before_height']
                       and ev['height']-ev['anchor_height']>=period==ev['era_period']
                       and ev['anchor_time_ms']>error_at*1000+300000 and ev['anchor_time_ms']<=time.time()*1000
                       and valid_fence_hash(ev['anchor_hash']) and valid_fence_hash(ev['finalized_hash'])
                       and all(ev[k]==j['before_nonce'] for k in ('nonce','best_nonce','pool_nonce','old_nonce','anchor_nonce'))
                       and all(ev[k]==j['before_free_raw'] for k in ('free_raw','best_free_raw','old_free_raw','anchor_free_raw'))
                       and ev['voucher_raw']==j['before_voucher'] and ev['reserved_raw']==ev['spent_raw']=='0'
                       and all(ev[k] is True for k in ('channel_absent','tombstone_absent','zero_exposure','fresh')))
            except (KeyError,TypeError,ValueError,ZeroDivisionError,OverflowError):
                valid=False
            if not valid:return state('SCORED_CHANNEL_NOT_FOUND')
            if json.loads(p.read_text())!=j:return state('SCORED_CHAIN_RECONCILIATION_PENDING')
            j.update(state='PRECHECK_FAILED',reason=ev['reason'],reconciliation=ev,
                     sdk_error_at_epoch=error_at,phase_at_epoch=time.time())
            tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(j));os.chmod(tmp,0o600);os.replace(tmp,p)
            return state('SCORED_EXPIRED_DIRECT_OPEN_RECONCILED')
        if st=='PAID_OPEN_REJECTED':
            # The read-only adapter matched the failed extrinsic, signed offer
            # and actual fee to this journal. The absent channel is not a refund.
            try:
                valid=(effective in ('1014057','1014058') and str(j.get('before_runtime'))==effective and j['state']=='CHANNEL_PREPARED'
                       and (ev['reason'],ev['error']) in (('SIGNED_OPEN_CAPACITY_REJECTED_FINALIZED','MinerCapacityFullyReserved'),
                           ('SIGNED_OPEN_OFFER_NONCE_USED_FINALIZED','OfferNonceUsed'),('SIGNED_OPEN_OFFER_EXPIRED_FINALIZED','OfferExpired'))
                       and (not j.get('opening_signed') or ev['tx']==j['opening_signed']['tx'])
                       and (ev['error']!='OfferExpired' or ev['block']>int(j['signed_offer']['expiry']))
                        and ev['runtime']==j['before_runtime']
                       and ev['wallet']==wallet and ev['genesis']==GENESIS and ev['channel']==j['channel']
                       and ev['nonce_before']==j['before_nonce']
                       and int(ev['nonce_after'])==int(j['before_nonce'])+1
                       and valid_fence_hash(ev['tx']) and valid_fence_hash(ev['block_hash'])
                       and j['before_height']<ev['block']<=ev['height']
                       and ev['voucher_raw']==j['before_voucher'] and ev['reserved_raw']=='0'
                       and int(ev['fee_raw'])==int(j['before_free_raw'])-int(ev['free_raw'])>0
                       and type(ev['block_time_ms']) is int and 0<ev['block_time_ms']<=time.time()*1000)
            except (KeyError,ValueError,TypeError):
                valid=False
            if not valid:return state('SCORED_CHANNEL_NOT_FOUND')
            j.update(state='PRECHECK_FAILED',reason=ev['reason'],reconciliation=ev,
                     phase_at_epoch=ev['block_time_ms']/1000)
            tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(j));os.chmod(tmp,0o600);os.replace(tmp,p)
            return state('SCORED_PAID_OPEN_REJECTED')
        if st=='VOUCHER_ACCOUNTING_REVIEW_REQUIRED':
            put(c,'scored_accounting_review',json.dumps(ev,sort_keys=True))
            return state('SCORED_VOUCHER_ACCOUNTING_REVIEW_REQUIRED')
        if st in ('REFUNDED','VOUCHER_VERIFIED'):

            if st=='VOUCHER_VERIFIED':record_verified(c,j,ev)
            j.update(state=st,evidence=ev,phase_at_epoch=time.time())
            put(c,'scored_accounting_review','{}')
            tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(j));os.chmod(tmp,0o600);os.replace(tmp,p)
            return state('SCORED_'+st)
        if st in ('OPEN','PENDING_ACK') and ev.get('zero_output') is True and int(ev['height'])>int(ev['deadline'])+16:
            # Existing single-channel refund tool uses the same wallet journal and
            # bounded nonce recovery; the outer runtime already holds the lock.
            journal=DATA/('recovery-'+j['channel'].lower()+'.json')
            if journal.exists():
                history=[journal,*journal.parent.glob(journal.name+'.retry.json'),*journal.parent.glob(journal.name+'.attempt-*.json')]
                try:
                    old=max((json.loads(x.read_text()) for x in history),key=lambda x:int(x['height']))
                    if int(ev['height'])<=max(int(old['height'])+2*int(old.get('era',128)),int(old.get('era_death',0))):return state('SCORED_REFUND_BACKOFF')
                except (OSError,ValueError,KeyError,TypeError):return state('SCORED_REFUND_RECONCILIATION_REQUIRED')
            flag='--retry-expired-same-nonce' if journal.exists() else '--refund-expired'
            call('recover_channel.cjs',[j['channel'],flag],190)
            return state('SCORED_REFUND_RECHECK_NEXT_TICK')
        return state('SCORED_'+str(st))
    # Existing active/unknown sessions always took the reconciliation path above.
    # The caller may give a due claim or receipt priority over starting a session.
    if not allow_new:
        put(c,'scored_status','SCORED_CLAIM_PRIORITY')
        return None
    successes=[x for x in done if x.get('grant_key')==grant_key]
    spent=0
    for x in successes:
        ev=x.get('evidence',{})
        if ev.get('state')!='VOUCHER_VERIFIED' or ev.get('channel')!=x.get('channel') or int(ev.get('spent_raw','0'))<=0 or int(ev.get('spent_raw','0'))>int(x['budget_raw']):
            return state('SCORED_JOURNAL_EVIDENCE_INVALID')
        spent+=int(ev['spent_raw'])
    put(c,'scored_grant_spent_raw',spent)
    risk=key!=grant_key or not faucet_ready
    cadence=liquidity.consecutive_grants(grant_times)
    put(c,'scored_grant_cadence',cadence)
    floor=liquidity.reserve(cadence,risk)
    put(c,'scored_reserve_raw',floor)
    put(c,'scored_refill_at_risk',str(risk).lower())
    # Failure counters are telemetry; only per-route short cooldown remains.
    policy=liquidity.failure_policy(failed,time.time())
    put(c,'scored_failure_report',json.dumps(policy,sort_keys=True))
    # Apply the same reserve screen to the reviewed fee-aware runtimes.
    # Offline injected fixtures and the older runtime retain their contract.
    recovery_mode=live_call and effective in ('1014047','1014049','1014057','1014058') and spent<liquidity.REFILL_TARGET
    # On 1014057 larger idle escrow does not buy more Voucher for the same verified work.
    minimum_escrow_mode=live_call and effective in ('1014057','1014058')
    bounded_escrow=recovery_mode or minimum_escrow_mode
    # This preliminary reserve check only tests whether any amount is
    # possible. The exact route minimum is validated again after discovery.
    entry_minimum=1 if minimum_escrow_mode else liquidity.RECOVERY_MIN
    put(c,'scored_recovery_mode','VERIFIED_COMPUTE_YIELD' if minimum_escrow_mode else 'REFILL_FIRST' if recovery_mode else 'NORMAL')
    signed_mode=minimum_escrow_mode
    adaptive_mode=signed_mode and effective=='1014058'
    fee_risk_used=liquidity.signed_fee_risk_used(done+failed,time.time()) if signed_mode else None
    fee_headroom=max(0,liquidity.SIGNED_DAILY_FEE_RISK-fee_risk_used) if fee_risk_used is not None else 0
    proven=set().union(*(liquidity.proven_retry_routes(done+failed,time.time(),int(effective),sdk) for sdk in ('0.18.0','0.19.0'))) if signed_mode and effective=='1014058' and (adaptive_mode or fee_risk_used is not None) else set()
    put(c,'scored_proven_retry_count',len(proven))
    peer_credit=bool(signed_mode and effective=='1014058' and (adaptive_mode or fee_risk_used is not None) and any(liquidity.peer_retry_credit(done+failed,time.time(),int(effective),sdk) for sdk in ('0.18.0','0.19.0')))
    qualified_routes=set(proven)
    adaptive_evidence=set()
    put(c,'scored_peer_retry_mode','NOT_USED')
    elevated_hold=False
    fee_aware=live_call and effective in ('1014047','1014049','1014057','1014058')
    balance=call('scored_session.cjs',['balance-window',wallet] if fee_aware else ['balance','unused'],60)
    # A brief finality pause can clear within the same tick. Reobserve only
    # this read-only entry gate, once, before any channel intent or signing.
    if (fee_aware and balance.get('ok') is not True
            and balance.get('code') in ('RPC_FINALITY_STALE','RPC_FINALITY_LAG')
            and time.monotonic()+fee_wait.INTERVAL+fee_wait.SAMPLE_TIMEOUT+10<=poll_deadline):
        time.sleep(fee_wait.INTERVAL)
        balance=call('scored_session.cjs',['balance-window',wallet],fee_wait.SAMPLE_TIMEOUT)
    if not balance.get('ok'):return state('SCORED_RPC_UNHEALTHY' if rpc_wait(balance) else 'SCORED_VOUCHER_BALANCE_UNVERIFIED')
    put(c,'scored_voucher_raw',balance['voucher_raw'])
    put(c,'cycle_scoring','SCORED_AGENT_ASSET_OBSERVED')
    free=int(balance['free_raw'])
    if not liquidity.plan(free,spent,cadence,risk,entry_minimum,floor=floor):
        put(c,'scored_status','SCORED_RESERVE_HOLD');return None

    def scan_live():
        # Shared by warm scans and actual payment preparation. Never use a
        # cached DB report as authorization: the adapter must prove exhaustion
        # of its canonical snapshot and recheck every known channel each time.
        put(c,'scored_status','SCORED_CHANNEL_SCAN_RUNNING')
        put(c,'execution_mode','SCORED_CHANNEL_SCAN_RUNNING')
        put(c,'scored_scan_started_epoch',str(time.time()))
        put(c,'channel_scan_report',json.dumps({'code':'RUNNING'}))
        channels=call('scored_session.cjs',['channels',wallet],660)
        put(c,'channel_scan_report',json.dumps({k:channels.get(k) for k in ('code','complete','open_found','pages','scanned','count','height','nonce','resumed','snapshot','reuse','scope','reservation_count','known_absent')}))
        if channels.get('ok') is not True:
            if rpc_wait(channels):return None,state('SCORED_RPC_UNHEALTHY')
            return None,state('SCORED_CHANNEL_SCAN_CHECKPOINTED' if channels.get('code')=='CHANNEL_SCAN_CHECKPOINTED' else 'SCORED_CHANNEL_LIST_UNVERIFIED')
        if channels.get('open_found') is True:return None,state('SCORED_EXTERNAL_CHANNEL_OPEN')
        if channels.get('complete') is not True or not isinstance(channels.get('nonce'),str) or not channels['nonce'].isdigit():
            return None,state('SCORED_CHANNEL_LIST_UNVERIFIED')
        try:
            if channels['count']!=len(channels['channels']):return None,state('SCORED_CHANNEL_LIST_UNVERIFIED')
            if any('closed' not in x['state'] for x in channels['channels']):return None,state('SCORED_EXTERNAL_CHANNEL_OPEN')
        except (TypeError,KeyError):return None,state('SCORED_CHANNEL_LIST_UNVERIFIED')
        put(c,'scored_scan_complete_epoch',str(time.time()))
        return channels,None

    # Advisory discovery is independent of the fee gate. Never use the waiting
    # snapshot to sign: the original fresh discovery and SDK proof still run.
    loader=route_loader or (miner_routes.discover if live_call else None)
    live_snapshot=[]
    live_snapshot_at=0.0
    def discover_live():
        nonlocal live_snapshot,live_snapshot_at
        try:
            live,report=loader(wallet=wallet)
        except (OSError,ValueError,TypeError,KeyError):
            put(c,'miner_discovery_status','DISCOVERY_FAILED')
            put(c,'miner_discovery_report',json.dumps({'gateway':'DISCOVERY_FAILED','eligible':None,'reviewed_pairs':len(miner_routes.CATALOG)}))
            put(c,'miner_discovery_at',utc())
            return []
        put(c,'miner_discovery_status',report['gateway'] if live else 'NO_ELIGIBLE_LIVE_ROUTE')
        put(c,'miner_discovery_report',json.dumps(report,sort_keys=True))
        put(c,'miner_discovery_at',utc())
        live_snapshot,live_snapshot_at=live,time.monotonic()
        return live

    def wait_fee_window():
        # The reviewed wallet-scoped runtime has a fresh inventory check
        # immediately before funding. No speculative scan while fees block.
        if effective in ('1014049','1014057','1014058'):return state('SCORED_FEE_WINDOW_WAIT')
        # Keep the scan warm on the original scheduler, without an intent,
        # payment or extra job. Do not extend the adapter's 2h snapshot TTL.
        # Skip a costly recheck when a recent completed scan matches nonce.
        try:
            old=json.loads(get(c,'channel_scan_report','{}'))
            age=time.time()-float(get(c,'scored_scan_complete_epoch','0'))
            warm=(old.get('complete') is True and old.get('open_found') is False
                  and old.get('nonce')==balance.get('nonce') and 0<=age<3600)
        except (ValueError,TypeError,AttributeError):warm=False
        if not warm:
            _,problem=scan_live()
            if problem:return problem
        return state('SCORED_FEE_WINDOW_WAIT')

    recovery_fee=None
    ready_started=None
    fee_buffer=liquidity.FEE
    if fee_aware:
        def assess_window(observed):
            if rpc_wait(observed):
                put(c,'scored_fee_window_report',json.dumps({'code':observed.get('code'),'observed_at':utc()}))
                return 'RPC',None
            w=observed.get('fee_window') if observed.get('ok') is True else None
            if (not isinstance(w,dict) or w.get('ok') is not True
                    or w.get('runtime')!=int(effective) or w.get('nonce')!=balance.get('nonce')
                    or observed.get('nonce')!=balance.get('nonce')
                    or observed.get('voucher_raw')!=balance.get('voucher_raw')
                    or not isinstance(observed.get('free_raw'),str) or not observed['free_raw'].isdigit()
                    or not isinstance(w.get('recovery_raw'),str) or not w['recovery_raw'].isdigit()
                    or int(w['recovery_raw'])<=0):
                put(c,'scored_fee_window_report',json.dumps({'code':'FEE_WINDOW_UNVERIFIED','observed_at':utc()}))
                return 'INVALID',None
            available=int(observed['free_raw'])
            fee=int(w['recovery_raw'])
            chain_floor=w.get('spend_floor_raw')
            if not isinstance(chain_floor,str) or not chain_floor.isdigit():return 'INVALID',None
            effective_floor=max(floor,int(chain_floor))
            try:prior=json.loads(get(c,'scored_fee_report','{}'))
            except (ValueError,TypeError):prior=None
            buffer=liquidity.estimated_fee_buffer(fee,prior,int(effective))
            report={**w,'free_raw':str(available),'floor_raw':str(effective_floor),
                    'fee_lower_bound_raw':str(buffer),
                    **({'compute_fee_headroom_raw':str(liquidity.exact_fee_capacity(available,effective_floor,0) if adaptive_mode else fee_headroom),'compute_elevated_hold':elevated_hold,'compute_open_mode':'SIGNED_OFFER_ONLY','proven_retry_routes':len(proven),'compute_daily_fee_risk_raw':None if adaptive_mode else str(liquidity.SIGNED_DAILY_FEE_RISK),'historical_failed_fee_estimate_raw':str(fee_risk_used) if fee_risk_used is not None else None,'adaptive_fee_policy':adaptive_mode} if minimum_escrow_mode else {}),
                    'minimum_budget_raw':None if minimum_escrow_mode else str(liquidity.RECOVERY_MIN)}
            put(c,'scored_fee_window_report',json.dumps(report,sort_keys=True))
            sdk_gate=fee_wait.sdk_multiplier_verdict(w)
            if sdk_gate!='READY':return sdk_gate,None
            if minimum_escrow_mode and not adaptive_mode and fee>=fee_headroom and not (proven or peer_credit):
                return 'WAIT',None
            if liquidity.plan(available,spent,cadence,risk,entry_minimum,limit=None,fee_buffer=buffer,floor=effective_floor):
                return 'READY',(observed,fee,effective_floor,buffer)
            return 'WAIT',None

        verdict,value=assess_window(balance)
        if verdict=='RPC':return state('SCORED_RPC_UNHEALTHY')
        if verdict=='INVALID':return state('SCORED_FEE_WINDOW_UNVERIFIED')
        if verdict=='WAIT':
            # Keep a fresh advisory snapshot even when high gas prevents payment.
            if loader:discover_live()
            waiting=wait_fee_window()
            if waiting!='SCORED_FEE_WINDOW_WAIT':return waiting
            put(c,'execution_mode','SCORED_FEE_WINDOW_WAIT')
            put(c,'scored_fee_poll_policy','15S_TARGET_240S_TICK_BUDGET')
            def sample():
                observed=call('scored_session.cjs',['balance-window',wallet],fee_wait.SAMPLE_TIMEOUT)
                return assess_window(observed)
            # On the wallet-scoped runtime the initial advisory discovery is
            # sufficient while fees block. Preserve the mandatory fresh scan
            # after a READY sample; do not spend the polling window rescanning.
            refresh=discover_live if loader and effective not in ('1014049','1014057','1014058') else None
            result=fee_wait.poll_window(sample,refresh,poll_deadline)
            if result is None:return state('SCORED_FEE_WINDOW_WAIT')
            verdict,value=result
            if verdict=='RPC':return state('SCORED_RPC_UNHEALTHY')
            if verdict!='READY':return state('SCORED_FEE_WINDOW_UNVERIFIED')
        ready_started=time.monotonic()
        balance,recovery_fee,floor,fee_buffer=value
        free=int(balance['free_raw'])
        put(c,'scored_reserve_raw',floor)
    # Reuse only current-tick advisory candidates while fresh. SDK probe,
    # wallet inventory and exact beforeOpen fee checks remain authoritative.
    if loader:
        live=live_snapshot if live_snapshot and time.monotonic()-live_snapshot_at<=fee_wait.REFRESH_INTERVAL else discover_live()
        if not live:
            put(c,'miner_probe_status','NOT_RUN_NO_CANDIDATES')
            return state('SCORED_NO_LIVE_ROUTE')
    else:live=ROUTES
    if minimum_escrow_mode:
        live=[{**route,'minimum_raw':quoted,'lowest_live_escrow':True}
              for route in live if (quoted:=liquidity.compute_route_minimum(route)) is not None]
        if not live:return state('SCORED_NO_LIVE_ROUTE')
    policy=liquidity.failure_policy(failed,time.time())
    put(c,'scored_failure_report',json.dumps(policy,sort_keys=True))
    candidates=liquidity.choose(live,done+failed,time.time())
    if not candidates:
        return state('SCORED_ROUTE_QUARANTINE')
    peers={}
    peer_proven=set()
    # Known busy routes should not outrank a free alternative merely because
    # one prior session settled. Keep history as the tie-breaker.
    if loader:
        # Fresh proof/settlements remain primary; among comparably healthy
        # candidates prefer a miner with our own verified prior settlement.
        verified_miners={x.get('miner') for x in done}
        rank_now=time.time()
        history=done+failed
        failed_ack_miners={j['miner'] for j in failed if j.get('miner')
            and (j.get('evidence') or {}).get('terminal_event') in ('ForceOpenExpired','TimedOutRefunded')
            and 0<=rank_now-float(j.get('phase_at_epoch',0))<86400}
        # Advisory input only: finalized paid peer sessions with actual Agent Voucher.
        # Exact offer identity, fees, wallet fence and chain capacity still gate any open.
        if minimum_escrow_mode and live_call and not route_loader and time.monotonic()+30<poll_deadline:
            sampled=call('scored_session.cjs',['peer-tape',wallet],23)
            if sampled.get('ok') is True:
                peers={x['miner']:x for x in sampled.get('peers',[]) if isinstance(x,dict)
                       and isinstance(x.get('miner'),str) and str(x.get('voucher_raw','')).isdigit()
                       and isinstance(x.get('settlements'),int)}
                put(c,'scored_peer_tape',json.dumps({k:sampled.get(k) for k in ('height','requested_blocks','readable_blocks','settlements','peers')},sort_keys=True))
                peer_proven={tuple(x.get(k) for k in ('miner','endpoint','model')) for x in candidates if liquidity.peer_native_candidate(x,peers.get(x['miner'],{}).get('successful_escrows'),set(policy['quarantine'])|failed_ack_miners)}
        if adaptive_mode:
            # Verified productive and current independently observed peer routes
            # are permitted by actual wallet affordability, not a global daily cap.
            evidenced=[x for x in candidates if tuple(x.get(k) for k in ('miner','endpoint','model')) in proven or
                        liquidity.peer_retry_candidate(x,peers.get(x['miner'],{}).get('successful_escrows'),policy['quarantine'])]
            if evidenced:
                adaptive_evidence={tuple(x.get(k) for k in ('miner','endpoint','model')) for x in evidenced}
                if not peer_credit:candidates=evidenced
                put(c,'scored_peer_retry_mode','ADAPTIVE_EXACT_MODEL_EVIDENCE')
            elif not peer_credit and failed_ack_miners:
                # No live positive evidence: don't blindly repeat expensive failed opens.
                candidates=[x for x in candidates if x.get('miner') not in failed_ack_miners and not liquidity.peer_model_rank(x,peers.get(x['miner'],{}).get('successful_escrows'))[0]]
                if not candidates:return state('SCORED_SIGNED_OFFER_WAIT')
        elif minimum_escrow_mode and fee_headroom<fee_buffer//2:
            local=[x for x in candidates if tuple(x.get(k) for k in ('miner','endpoint','model')) in proven]
            if local:
                candidates=local
            elif peer_credit:
                # A prior locally productive attempt earned one chance on a
                # live peer-proven alternative, only if local productive routes
                # are unavailable. Failed paid outcomes consume that credit.
                candidates=[x for x in candidates if liquidity.peer_retry_candidate(
                    x,peers.get(x['miner'],{}).get('successful_escrows'),failed_ack_miners)]
                qualified_routes.update(tuple(x.get(k) for k in ('miner','endpoint','model')) for x in candidates)
                if candidates:put(c,'scored_peer_retry_mode','EXACT_MODEL_RECENT_FINALIZED_PEERS')
            else:candidates=[]
            if not candidates:return wait_fee_window()
        # Unpaid failures need not be permanent exclusions. Prefer an equally
        # live alternative before repeating a route failing multiple prechecks.
        recent_prechecks={j.get('miner') for j in failed if j.get('state')=='PRECHECK_FAILED' and not j.get('channel')
                          and not str(j.get('reason','')).startswith(('RPC_','FEE_'))
                          and 0<=rank_now-float(j.get('phase_at_epoch',0))<900}
        def rank(x):
            q=miner_routes.quality_key(x)
            settled=liquidity.settlement_rank(x,history,rank_now)
            observed=miner_routes.settlement_signal(x)
            # Current readiness and queue precede recent/local historical success.
            load=(x.get('waiting') is None,x.get('waiting') or 0,
                  x.get('in_progress') is None,x.get('in_progress') or 0,
                  x.get('free_slots') is None,-(x.get('free_slots') or 0))
            minimum=max(liquidity.RECOVERY_MIN,x['minimum_raw']) if bounded_escrow and not minimum_escrow_mode else x['minimum_raw']
            if minimum_escrow_mode:
                failure_ratio=x.get('offer_failure_ratio')
                # Known local positive work and current live health beat generic
                # popularity. Exact model peer results distinguish compute
                # potential; 24h failed-open ratios are advisory tie breakers.
                return (not x.get('operator_ready',False),
                        adaptive_mode and bool(adaptive_evidence) and tuple(x.get(k) for k in ('miner','endpoint','model')) not in adaptive_evidence,
                        x.get('miner') in failed_ack_miners,
                        x.get('miner') in recent_prechecks,
                        not x.get('recovery_ready',False),
                        liquidity.peer_model_rank(x,peers.get(x['miner'],{}).get('successful_escrows')) if tuple(x.get(k) for k in ('miner','endpoint','model')) in peer_proven else (True,0,0),
                        settled[0]!=0, *observed,*load,
                        failure_ratio is None,failure_ratio if failure_ratio is not None else 1,
                        liquidity.verified_compute_rate(x,history,rank_now),
                        *liquidity.peer_model_rank(x,peers.get(x['miner'],{}).get('successful_escrows')),
                        x.get('success_rate') is None,-(x.get('success_rate') or 0),*settled[1:],minimum)
            return (not x.get('operator_ready',False),*load,*observed,*settled,
                    *liquidity.observed_route_rank(x,history,rank_now),
                    x.get('miner') not in verified_miners,*q[5:8],not x.get('live_terms',False),minimum)
        candidates.sort(key=rank)
    affordable=[]
    excluded_by_fee=False
    for candidate in candidates:
        limit=None if adaptive_mode else liquidity.COMPUTE_VOUCHER_CAP if minimum_escrow_mode else (None if candidate.get('live_terms') is True else liquidity.CAP)
        minimum=candidate['minimum_raw']
        budget=liquidity.plan(free,spent,cadence,risk,minimum,limit=limit,fee_buffer=fee_buffer,floor=floor)
        if budget and minimum_escrow_mode:
            if not adaptive_mode:budget=minimum
        elif budget and bounded_escrow:
            budget=liquidity.recovery_budget(free,spent,cadence,risk,minimum,recovery_fee,limit=limit,floor=floor,fee_buffer=fee_buffer)
            if not budget:excluded_by_fee=True
        if budget:
            affordable.append({**candidate,'minimum_raw':str(minimum),'budget_raw':str(budget)})
    if not affordable:
        if minimum_escrow_mode and not adaptive_mode and all(x['minimum_raw']>liquidity.COMPUTE_VOUCHER_CAP for x in candidates):
            return state('SCORED_NO_AFFORDABLE_LIVE_ROUTE')
        if bounded_escrow and excluded_by_fee:return wait_fee_window()
        put(c,'scored_status','SCORED_NO_AFFORDABLE_LIVE_ROUTE' if loader else 'SCORED_RESERVE_HOLD')
        return None
    route=affordable[0]
    if live_call:
        # Probe six reviewed routes concurrently per batch, continuing to other
        # candidates within the existing preparation budget when needed.
        now=time.time()
        try:cool=json.loads(get(c,'miner_probe_cooldown','{}'))
        except (ValueError,TypeError):cool={}
        if not isinstance(cool,dict):cool={}
        cool={k:v for k,v in cool.items() if type(v) in (int,float) and now<v<=now+300}
        pending=[x for x in affordable if x['endpoint'] not in cool]
        if not pending:
            put(c,'miner_probe_status','ALL_IN_COOLDOWN')
            return state('SCORED_NO_LIVE_ROUTE')
        passed=[]
        report=[]
        for offset in range(0,len(pending),6):
            if offset and time.monotonic()+20>poll_deadline:break
            batch=pending[offset:offset+6]
            req=[{**{k:x[k] for k in ('miner','endpoint','model','minimum_raw','budget_raw','high_budget_verified','quote_verified','live_minimum','live_terms','lowest_live_escrow') if k in x},'prefer_long':tuple(x.get(k) for k in ('miner','endpoint','model')) in (proven|peer_proven)} for x in batch]
            probed=call('scored_session.cjs',['offer-probe' if signed_mode else 'probe',json.dumps(req,separators=(',',':'))],75 if signed_mode else 60)
            if probed.get('ok') is not True or not isinstance(probed.get('results'),list):
                put(c,'miner_probe_status','PROBE_UNAVAILABLE')
                if rpc_wait(probed):return state('SCORED_RPC_UNHEALTHY')
                break
            result_map={(x.get('miner'),x.get('endpoint'),x.get('model')):x for x in probed['results'] if isinstance(x,dict)}
            for x in batch:
                r=result_map.get((x['miner'],x['endpoint'],x['model']),{})
                ok=r.get('ok') is True
                report.append(dict(endpoint=x['endpoint'],ok=ok,code=str(r.get('code',''))[:80]))
                if ok:
                    if adaptive_mode:
                        # Never fund the full probe allowance. Only the larger
                        # of first-party live minimum and verified signed minimum.
                        terms=r.get('signed_offer') or {}
                        target=liquidity.exact_signed_minimum(x['minimum_raw'],terms.get('minimum_escrow_raw'),x['budget_raw'])
                        if not target:continue
                        passed.append({**x,'budget_raw':str(target),'signed_minimum_budget_raw':str(target),'live_probe_verified':True,'signed_offer':terms})
                    else:passed.append({**x,'live_probe_verified':True,**({'signed_offer':r['signed_offer']} if signed_mode else {})})
                elif r.get('ok') is False and not signed_mode:cool[x['endpoint']]=time.time()+300
            if passed:break
        put(c,'miner_probe_cooldown',json.dumps(cool))
        put(c,'miner_probe_report',json.dumps(report))
        if passed:put(c,'miner_probe_status','READY')
        elif report:put(c,'miner_probe_status','NO_READY_PROOF')
        if not passed:return state('SCORED_SIGNED_OFFER_WAIT' if signed_mode else 'SCORED_NO_LIVE_ROUTE')
        route=passed[0]
        if signed_mode:
            route=next((x for x in passed if liquidity.use_native_review(x,proven,failed,int(effective),peer_proven)),route)
        if minimum_escrow_mode and signed_mode and not adaptive_mode:
            minimum=int(route['minimum_raw'])
            available=liquidity.plan(free,spent,cadence,risk,minimum,limit=liquidity.COMPUTE_VOUCHER_CAP,fee_buffer=fee_buffer,floor=floor)
            target=liquidity.peer_delivery_budget(minimum,available,peers.get(route['miner'],{}).get('successful_escrows'),route.get('signed_offer'))
            if target>minimum:
                route={**route,'budget_raw':str(target),'peer_delivery_budget_raw':str(target)}
    put(c,'scored_selected_miner',route['miner'])
    put(c,'scored_selected_endpoint',route['endpoint'])
    put(c,'scored_selected_minimum_raw',route['minimum_raw'])
    # Wallet-local inventory is preferred on the reviewed runtime. Full map
    # scan is only a fallback when scoped evidence cannot be established.
    scan_nonce=None
    if live_call:
        channels,problem=scan_live()
        if problem:return problem
        scan_nonce=channels['nonce']
    else:
        # Preserve the offline injected transport contract.
        try:
            p=subprocess.run([cli,'--network','testnet','channel','list','--agent',wallet,'--include-closed','--json'],capture_output=True,text=True,timeout=60,check=True)
            channels=json.loads(p.stdout)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):return state('SCORED_CHANNEL_LIST_UNVERIFIED')
    try:
        if channels['count']!=len(channels['channels']):return state('SCORED_CHANNEL_LIST_UNVERIFIED')
        if any('closed' not in x['state'] for x in channels['channels']):return state('SCORED_EXTERNAL_CHANNEL_OPEN')
    except (TypeError,KeyError):return state('SCORED_CHANNEL_LIST_UNVERIFIED')
    # A long scan can consume the entire low-fee window. Refresh the read-only
    # bound after it, before creating an intent. Keep the exact SDK hook too.
    if fee_aware:
        fresh=call('scored_session.cjs',['balance-window',wallet],60)
        if rpc_wait(fresh):return state('SCORED_RPC_UNHEALTHY')
        w=fresh.get('fee_window') if fresh.get('ok') is True else None
        if (not isinstance(w,dict) or w.get('ok') is not True or w.get('runtime')!=int(effective)
                or fresh.get('nonce')!=scan_nonce or w.get('nonce')!=scan_nonce
                or not isinstance(w.get('recovery_raw'),str) or not w['recovery_raw'].isdigit()
                or int(w['recovery_raw'])<=0 or fresh.get('voucher_raw')!=balance['voucher_raw']):
            return state('SCORED_FEE_WINDOW_UNVERIFIED')
        verdict,value=assess_window(fresh)
        if verdict!='READY':return state('SCORED_RPC_UNHEALTHY' if verdict=='RPC' else 'SCORED_FEE_WINDOW_WAIT' if verdict=='WAIT' else 'SCORED_FEE_WINDOW_UNVERIFIED')
        balance,recovery_fee,floor,fee_buffer=value
        free=int(balance['free_raw'])
        put(c,'scored_reserve_raw',floor)
        limit=None if adaptive_mode else liquidity.COMPUTE_VOUCHER_CAP if minimum_escrow_mode else (None if route.get('live_terms') is True else liquidity.CAP)
        minimum=int(route['minimum_raw'])
        budget=liquidity.plan(free,spent,cadence,risk,minimum,limit=limit,floor=floor,fee_buffer=fee_buffer)
        if budget and minimum_escrow_mode:
            target=int(route.get('signed_minimum_budget_raw',minimum) if adaptive_mode else route.get('peer_delivery_budget_raw',minimum))
            budget=target if minimum<=target<=budget else 0
        elif budget and bounded_escrow:
            budget=liquidity.recovery_budget(free,spent,cadence,risk,minimum,recovery_fee,limit=limit,floor=floor,fee_buffer=fee_buffer)
        if not budget:return state('SCORED_FEE_WINDOW_WAIT')
        route={**route,'budget_raw':str(budget)}
    j=dict(route,wallet=wallet,genesis=GENESIS,grant_key=grant_key,state='PRECOMMITTED',created=time.time(),minimum_remaining_raw=str(floor+fee_buffer),reserve_floor_raw=str(floor),fee_buffer_raw=str(fee_buffer),prompt=research_prompt(c,len(successes),free,spent,len(grants),len(failed)),before_voucher=balance['voucher_raw'],previous_channels=[x['channel_id'] for x in channels['channels']])
    if minimum_escrow_mode:
        j['max_tokens']=liquidity.direct_output_cap(route,proven,int(effective),peer_proven)
        j['compute_yield_policy']=1
        if liquidity.use_native_review(route,proven,failed,int(effective),peer_proven):j['long_workload']=True
        route_headroom=(liquidity.exact_fee_capacity(free,floor,int(route['budget_raw'])) if adaptive_mode else liquidity.route_fee_headroom(route,fee_headroom,qualified_routes,fee_buffer))
        j['adaptive_fee_policy']=adaptive_mode
        if route_headroom<=0:return state('SCORED_FEE_WINDOW_WAIT')
        j['compute_fee_headroom_raw']=str(route_headroom)
        j['compute_fee_proven_retry']=not adaptive_mode and route_headroom>fee_headroom
        j['compute_fee_peer_retry']=not adaptive_mode and route_headroom>fee_headroom and tuple(route.get(k) for k in ('miner','endpoint','model')) not in proven
        j['compute_elevated_hold']=False
    if scan_nonce is not None:
        j['channel_scan_nonce']=scan_nonce
        j['channel_scan_scope']=channels.get('scope','FULL_MAP')
    p=folder/('attempt-'+str(time.time_ns())+'.json')
    with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as out:json.dump(j,out)

    put(c,'scored_status','SCORED_SESSION_SUBMITTING')
    put(c,'execution_mode','SCORED_SESSION_SUBMITTING')
    put(c,'scored_submit_started_epoch',str(time.time()))
    if ready_started is not None:
        put(c,'scored_prepare_timing',json.dumps({'ready_to_sdk_launch_s':round(time.monotonic()-ready_started,3),'observed_at':utc()}))
    result=call('scored_session.cjs',['run',p],2100)
    current=json.loads(p.read_text())
    put(c,'scored_last_sdk_result',str(result.get('code') or result.get('state') or 'UNVERIFIED')[:100])
    # Before SDK_STARTED the script cannot sign or open. The child has exited (or its process group was killed). An unchanged
    # precommit means SDK was never called. Later stages stay unknown.
    if current['state']=='PRECOMMITTED' and result.get('ok') is not True:
        current.update(state='PRECHECK_FAILED',phase_at_epoch=time.time(),reason=result.get('code','PRECHECK_UNAVAILABLE'))
        if result.get('run_stage') in ('CONNECT','IDENTITY','FINALIZED_SNAPSHOT','JOURNAL','BALANCE_NONCE','WALLET_INVENTORY','ROUTE_PROOF','OFFER_IDENTITY','FRESHNESS_FEE','SIGNER_LOAD','SDK_SESSION'):
            current['run_stage']=result['run_stage']
            put(c,'scored_last_precheck_stage',result['run_stage'])
        tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(current));os.chmod(tmp,0o600);os.replace(tmp,p)
        if rpc_wait(result):return state('SCORED_RPC_UNHEALTHY')
        if str(current.get('reason','')).startswith('FEE_'):
            put(c,'scored_fee_report',json.dumps(current.get('fee_check',{'code':current['reason']}),sort_keys=True))
            return state('SCORED_FEE_PREFLIGHT_BLOCKED')
        return state('SCORED_PRECHECK_FAILED')
    if current.get('fee_check'):put(c,'scored_fee_report',json.dumps(current['fee_check'],sort_keys=True))
    return state('SCORED_RECONCILIATION_PENDING')
