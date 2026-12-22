"""Read-only scored business health, on the existing dashboard watchdog.
Never acquires the wallet lock, signs, changes a session journal, or submits recovery.
One immutable alert per attempt/incident. No healthy heartbeat email.
"""
import hashlib
import json
import math
import time
from pathlib import Path
from datetime import datetime,timezone
from agent import DATA,utc
from cycle import get,put,GENESIS
from mail import enqueue,init

TERMINAL={'VOUCHER_VERIFIED','REFUNDED','PRECHECK_FAILED'}
BLOCKERS={
    'SCORED_CLI_VERSION_REQUIRED','SCORED_RUNTIME_REVIEW_REQUIRED','SCORED_FEE_PREFLIGHT_BLOCKED','SCORED_LEGACY_RECONCILIATION_REQUIRED',
    'SCORED_NO_VERIFIED_GRANT','SCORED_JOURNAL_IDENTITY_MISMATCH',
    'SCORED_MULTIPLE_UNKNOWN','SCORED_REFUND_RECONCILIATION_REQUIRED',
    'SCORED_FAILURE_BUDGET_REACHED','SCORED_EXTERNAL_CHANNEL_OPEN',
    'SCORED_BALANCE_LOW','SCORED_JOURNAL_EVIDENCE_INVALID',
    'SCORED_NO_LIVE_ROUTE','SCORED_NO_AFFORDABLE_LIVE_ROUTE','SCORED_CHANNEL_LIST_UNVERIFIED','SCORED_FEE_WINDOW_UNVERIFIED',
}
def alert(c,incident,code,detail):
    key='business-'+code+'-'+hashlib.sha256(incident.encode()).hexdigest()[:24]
    init(c)
    if c.execute('SELECT 1 FROM flop_mail WHERE mail_key=?',(key,)).fetchone():return
    # Single producer (watchdog). Event key never changes with time buckets.
    enqueue(c,key,'[FLOP] 业务异常｜'+code,
            '异常：'+code+'\n'+detail+'\n仅为已观察到的测试网业务异常；未知结算不计分，不发起重复付款。\n请以最终链上事件为准。')

def retry_alert(c,terminal,claim_identity,code,detail,*,reason=None):
    """One persistent retry incident per grant and last verified settlement.
    Transient attempts, cooldowns, scans and restarts do not rearm it.
    Existing per-attempt alerts are honored on upgrade; never delete outbox
    records or resend an ambiguous delivery. Paid-session alerts stay distinct.
    """
    init(c)
    success=max((t for t in terminal if t[2]['state']=='VOUCHER_VERIFIED'),
                key=lambda t:t[0],default=None)
    since=success[0] if success else -1
    identity='retry:'+claim_identity+':'+(success[1].name if success else 'none')
    # The old producer used the latest terminal journal filename as its key.
    # Recognize already notified fee incidents even when the state oscillates
    # between precheck failure, scan, and cooldown.
    for created,f,x in terminal:
        if created<=since:continue
        if x.get('grant_key') and x['grant_key']!=claim_identity:continue
        old_id=hashlib.sha256(f.name.encode()).hexdigest()[:24]
        if reason=='FEE_RESERVE_INSUFFICIENT':
            if x.get('state')!='PRECHECK_FAILED' or x.get('reason')!=reason:continue
            codes=('MINER_PREFLIGHT_FAILED','SCORED_FEE_PREFLIGHT_BLOCKED')
        elif reason is not None:
            if x.get('state')!='PRECHECK_FAILED' or x.get('reason')!=reason:continue
            codes=('MINER_PREFLIGHT_FAILED',)
        else:codes=(code,)
        for old_code in codes:
            row=c.execute('SELECT 1 FROM flop_mail WHERE mail_key=?',
                          ('business-'+old_code+'-'+old_id,)).fetchone()
            if row:return
    if reason is not None:identity+=':'+reason
    alert(c,identity,code,detail)

def observe(c,*,folder=None,clock=time.time,call=None):
    if get(c,'scored_enabled')!='true':return 'DISABLED'
    if call is None:
        from scored import child
        call=child
    stamp=clock()
    folder=Path(folder) if folder is not None else DATA/'scored-sessions'
    def status(value,detail=''):
        put(c,'scored_health',value)
        put(c,'scored_health_detail',detail)
        put(c,'scored_health_checked_utc',datetime.fromtimestamp(stamp,timezone.utc).isoformat(timespec='seconds'))
        return value
    # Funding health is independent of successful compute. A long-running
    # same-nonce claim should not disappear behind the last successful session.
    claim=get(c,'faucet_claim_status','UNVERIFIED')
    try:
        started=datetime.fromisoformat(get(c,'faucet_claim_at','').replace('Z','+00:00'))
        age=stamp-started.timestamp() if started.tzinfo is not None else 0
    except (ValueError,TypeError,AttributeError):age=0
    nonce=get(c,'faucet_claim_nonce','UNVERIFIED')
    claim_identity=get(c,'cycle_active_claim_key') or get(c,'faucet_claim_at','UNVERIFIED')
    pending=claim in ('SAME_NONCE_RECONCILIATION_PENDING','OUTCOME_UNKNOWN_PRECOMMITTED','CLI_FINALIZED_REPORTED')
    retry_due=False
    try:
        due=int(get(c,'faucet_claim_retry_at',''))
        retry_due=stamp-due>=900
    except (ValueError,TypeError):pass
    put(c,'faucet_health','REFILL_PENDING' if pending else claim)
    if nonce.isdigit() and claim=='REFUSED_NO_AUTO_RETRY':
        alert(c,'claim:'+claim_identity,'FAUCET_REFUSED','领取请求收到需要人工复核的结果；不会自动换 nonce。')
    elif nonce.isdigit() and pending and age>=21600:
        put(c,'faucet_health','REFILL_STALLED')
        alert(c,'claim:'+claim_identity,'FAUCET_REFILL_STALLED','本轮领取已超过6小时未最终核验；检查官方通道、最后真实请求及退避状态。')
    active=[];terminal=[]
    for f in sorted(folder.glob('attempt-*.json')):
        try:
            blob=f.read_text()
            x=json.loads(blob)
            if not isinstance(x,dict) or x.get('genesis')!=GENESIS or x.get('wallet')!=get(c,'wallet_address'):
                raise ValueError('identity')
            created=float(x['created'])
            if not math.isfinite(created) or created>stamp+30:raise ValueError('time')
            phase=x.get('state')
            if not isinstance(phase,str):raise ValueError('phase')
            if phase in TERMINAL:terminal.append((created,f,x))
            else:active.append((created,f,x,blob))
        except (OSError,ValueError,TypeError,KeyError):
            alert(c,'journal:'+f.name,'JOURNAL_UNVERIFIED','会话记录无法核验；无法判断当前业务状态。')
            return status('JOURNAL_UNVERIFIED')
    if len(active)>1:
        alert(c,'multiple:'+','.join(x[1].name for x in active),'MULTIPLE_UNKNOWN','存在多个未结清会话；需要核账。')
        return status('MULTIPLE_UNKNOWN')
    if not active:
        # A finalized old grant can mask a blocked new claim; detect a verified
        # due refill even before any new nonce has been allocated.
        try:due_epoch=int(get(c,'faucet_refill_due_epoch',''))
        except (ValueError,TypeError):due_epoch=0
        if (claim=='CHAIN_FINALIZED' and due_epoch>0 and stamp-due_epoch>=900
                and get(c,'faucet_refill_eligible')=='true'
                and get(c,'faucet_claim_gate')=='BLOCKED_OR_BACKOFF'):
            put(c,'faucet_health','REFILL_GATE_BLOCKED')
            alert(c,'claim:'+claim_identity,'FAUCET_REFILL_GATE_BLOCKED',
                  '历史最终确认记录满足本地续领条件且逾期至少15分钟，尚未提交新一轮请求；实时门禁：'+get(c,'faucet_gate_detail','UNVERIFIED')+'；官方索引器：'+get(c,'faucet_indexer_ready','UNVERIFIED'))
            return status('FAUCET_REFILL_GATE_BLOCKED','新一轮续领阻塞；上轮消费上限不能视为当前正常。')
        # No active scored session can explain the missed signing deadline.
        if nonce.isdigit() and pending and claim!='CLI_FINALIZED_REPORTED' and retry_due:
            put(c,'faucet_health','RETRY_OVERDUE')
            alert(c,'claim:'+claim_identity,'FAUCET_RETRY_OVERDUE',
                  '领取重试已逾期至少15分钟，且无待核账推理会话。实际门禁：'+get(c,'faucet_claim_gate','UNVERIFIED')+
                  '；最近真实请求：'+get(c,'faucet_claim_last_attempt_epoch','UNVERIFIED')+
                  '；循环状态：'+get(c,'cycle_status','UNVERIFIED'))
        state=get(c,'scored_status','UNVERIFIED')
        latest=max(terminal,key=lambda x:x[0],default=None)
        identity=latest[1].name if latest else 'startup'
        if state in ('SCORED_RESERVE_HOLD','SCORED_GRANT_SPEND_LIMIT','SCORED_CLAIM_PRIORITY'):
            put(c,'scored_health_idle_since','')
            return status(state,'正常资金保护或领取优先；不视为推理停滞。')
        if state=='SCORED_FEE_WINDOW_WAIT':
            put(c,'scored_health_idle_since','')
            return status(state,'实时手续费、探索费用额度或已验证路由暂不满足；原调度器继续只读检查，未提交付款。')
        if state=='SCORED_RPC_UNHEALTHY':
            since=get(c,'scored_rpc_unhealthy_since','')
            try:since=float(since)
            except (TypeError,ValueError):since=stamp;put(c,'scored_rpc_unhealthy_since',stamp)
            if stamp-since>=1800:
                retry_alert(c,terminal,claim_identity,'RPC_UNHEALTHY','官方RPC连续阻塞至少30分钟；未归因矿工。')
            return status(state,'RPC连接异常，原任务有限退避；无新增付款。')
        put(c,'scored_rpc_unhealthy_since','')
        if state=='SCORED_CHANNEL_SCAN_CHECKPOINTED':
            return status(state,'全量扫描未结束，已保留最终快照断点；禁止付款。')
        if state in ('SCORED_FAILURE_COOLDOWN','SCORED_ROUTE_QUARANTINE'):
            return status(state,'有限退避或矿工隔离；每个原有 tick 重新评估，不消耗新付款预算。')
        if state=='SCORED_CHANNEL_SCAN_RUNNING':
            from runtime import live_session_in_progress
            if live_session_in_progress(c,at=datetime.fromtimestamp(stamp,timezone.utc)):
                return status(state,'原调度器正在进行有运行锁保护的通道核验。')
        if state in BLOCKERS:
            # Budget exhaustion is intentionally persistent and must not silently roll.
            detail=('；CLI Runtime：'+get(c,'scored_runtime_cli_spec','UNVERIFIED')+'；独立最终/实时版本：'+get(c,'scored_runtime_finalized_spec','UNVERIFIED')+'/'+get(c,'scored_runtime_live_spec','UNVERIFIED')) if state=='SCORED_RUNTIME_REVIEW_REQUIRED' else '；失败预算与恢复时间：'+get(c,'scored_failure_report','UNVERIFIED')
            if state=='SCORED_FEE_PREFLIGHT_BLOCKED':detail='；手续费预检：'+get(c,'scored_fee_report','UNVERIFIED')
            if state=='SCORED_CHANNEL_LIST_UNVERIFIED':detail='；通道扫描：'+get(c,'channel_scan_report','UNVERIFIED')
            if state=='SCORED_FEE_PREFLIGHT_BLOCKED':
                # Collapse the two old notification names for the same fee
                # reserve failure. Other fee error codes remain distinguishable.
                try:reason=json.loads(get(c,'scored_fee_report','{}')).get('code')
                except (ValueError,TypeError,AttributeError):reason=None
                reason=str(reason or 'FEE_UNVERIFIED')[:100]
                retry_alert(c,terminal,claim_identity,'MINER_PREFLIGHT_FAILED',
                            '手续费预检阻塞，未提交付款。原因：'+reason+detail,reason=reason)
            elif state in ('SCORED_NO_LIVE_ROUTE','SCORED_NO_AFFORDABLE_LIVE_ROUTE','SCORED_CHANNEL_LIST_UNVERIFIED','SCORED_RUNTIME_REVIEW_REQUIRED','SCORED_CLI_VERSION_REQUIRED','SCORED_FAILURE_BUDGET_REACHED','SCORED_FEE_WINDOW_UNVERIFIED'):
                retry_alert(c,terminal,claim_identity,state,'执行器报告阻塞：'+state+detail)
            else:
                alert(c,identity,state,'执行器报告阻塞：'+state+detail)
            return status(state)
        if latest and latest[2]['state']=='PRECHECK_FAILED':
            x=latest[2]
            reason=str(x.get('reason','UNVERIFIED'))[:100]
            import liquidity
            if liquidity.verified_maintenance(x):
                try:terminal_age=stamp-float(x['phase_at_epoch'])
                except (ValueError,TypeError,KeyError):terminal_age=math.inf
                if 0<=terminal_age<2400 and state=='SCORED_PREPARED_NONCE_RETIRED':
                    put(c,'scored_health_idle_since','')
                    return status('PREPARED_NONCE_RETIRED','旧通道已核账；维护手续费单列，等待原任务继续。')
            # Recovery of an already reported stalled intent is progress, not
            # a new miner error. The executor, not the watchdog, verified it.
            # Use the terminal transition time, not the old intent creation.
            elif (reason=='SDK_PRE_FUNDING_ABORT_RECONCILED'
                    and isinstance(x.get('reconciliation'),dict)
                    and x['reconciliation'].get('state')=='PRE_FUNDING_RECONCILED'
                    and x['reconciliation'].get('spent_raw')=='0'
                    and not x.get('channel')):
                try:terminal_age=stamp-float(x['phase_at_epoch'])
                except (ValueError,TypeError,KeyError):terminal_age=math.inf
                if 0<=terminal_age<2400 and state=='SCORED_PRECHECK_FAILED':
                    put(c,'scored_health_idle_since','')
                    return status('PRE_FUNDING_RECONCILED','原未知会话已核账，无付款；等待原调度器重新评估。')
            elif liquidity.rpc_fault(reason):
                return status('SCORED_RPC_UNHEALTHY','最近未付款预检失败归因RPC，不触发矿工告警。')
            else:
                retry_alert(c,terminal,claim_identity,'MINER_PREFLIGHT_FAILED',
                            '预检失败；未提交本次付款。原因：'+reason,reason=reason)
                if stamp-latest[0]<2400:return status('PRECHECK_FAILED')
        if latest and latest[2]['state']=='REFUNDED':
            if stamp-latest[0]<2400:return status('REFUNDED','退款已由执行器核验；等待后续流程。')
        if latest and latest[2]['state']=='VOUCHER_VERIFIED' and (
                state=='SCORED_GRANT_COMPLETED' or get(c,'cycle_status')=='WAITING_24H_OR_QUALIFYING_SPEND'):
            put(c,'scored_health_idle_since','')
            return status('VOUCHER_VERIFIED','已确认计分；正常等待下一轮领取时不发停滞告警。')
        # A funded, enabled agent with no active or verified session must not
        # silently remain idle forever. Use a persisted onset, not mail buckets.
        try:
            if latest and latest[2]['state']=='VOUCHER_VERIFIED':
                # Prior success does not prove current progress. Only classify
                # idle when the recorded spendable balance can fund a reviewed
                # route above the reserve and fee buffer.
                from decimal import Decimal
                import liquidity
                free=int(Decimal(get(c,'wallet_free_flop','0'))*liquidity.UNIT)
                floor=int(get(c,'scored_reserve_raw','0'))
                spent=int(get(c,'scored_grant_spent_raw','0'))
                funded=(floor>=liquidity.UNIT//2
                        and free-floor-liquidity.FEE>=liquidity.RECOVERY_MIN)
            else:funded=float(get(c,'wallet_free_flop','0'))>=0.2
        except (ValueError,TypeError,ArithmeticError):funded=False
        if funded:
            since=get(c,'scored_health_idle_since')
            try:since=float(since)
            except (ValueError,TypeError):since=stamp;put(c,'scored_health_idle_since',stamp)
            if stamp-since>=3600:
                alert(c,'idle:'+str(int(since)),'SCORING_IDLE','有测试币余额，但已连续至少1小时未观察到活跃计分会话；最近执行状态：'+state)
                return status('SCORING_IDLE')
        else:put(c,'scored_health_idle_since','')
        return status(state)
    put(c,'scored_health_idle_since','')
    created,f,x,blob=active[0]
    phase=x['state']
    age=max(0,stamp-created)
    progress=x.get('phase_at_epoch',created)
    if 'phase_at_epoch' not in x and phase in ('OUTPUT_VERIFIED','SDK_RETURNED'):
        try:progress=max(created,min(stamp,f.stat().st_mtime))
        except OSError:progress=stamp
    try:phase_age=max(0,stamp-float(progress))
    except (ValueError,TypeError):phase_age=age
    channel=x.get('channel')
    incident=f.name
    if not channel:
        if age>=300:
            alert(c,incident,'SESSION_INTENT_STALLED','会话启动超过5分钟，尚无可核验 Channel ID。')
            return status('INTENT_STALLED')
        return status('PREPARING')
    try:
        ev=call('scored_session.cjs',['inspect',f],75)
        # The writer may have completed or replaced this journal while RPC was in flight.
        if f.read_text()!=blob:return status('OBSERVATION_SUPERSEDED')
    except (OSError,ValueError,TypeError,KeyError):
        ev={'ok':False,'code':'READ_FAILED'}
    if not isinstance(ev,dict) or ev.get('ok') is not True:
        if age>=300:alert(c,incident,'SESSION_CHAIN_UNVERIFIED','无法核验会话的最终链上状态；不可判断结算或退款。')
        return status('CHAIN_UNVERIFIED')
    st=ev.get('state','UNVERIFIED')
    put(c,'scored_health_chain_state',st)
    if isinstance(ev.get('height'),int):put(c,'scored_health_finalized_height',ev['height'])
    if str(ev.get('voucher_raw','')).isdigit():
        put(c,'scored_health_voucher_raw',ev['voucher_raw'])
    if st in ('VOUCHER_VERIFIED','REFUNDED'):
        if age>=2400:
            alert(c,incident,'TERMINAL_NOT_IMPORTED','链上已观察到终态 '+st+'，执行器仍未完成本地核账。')
        return status(st,'已观察终态，等待原执行器写入账本；Watchdog 不重复计分。')
    if st in ('OPEN','PENDING_ACK'):
        height=ev.get('height');deadline=ev.get('deadline')
        if type(height) is int and type(deadline) is int and deadline>0 and height>deadline+16 and ev.get('zero_output') is True:
            if age>=2400 or get(c,'scored_status')=='SCORED_REFUND_RECONCILIATION_REQUIRED':
                alert(c,incident,'REFUND_STALLED','零输出会话已超期且仍未退款；需核对原恢复交易，禁止盲目重试。')
                return status('REFUND_STALLED')
            alert(c,incident,'SESSION_EXPIRED','零输出会话已超过链上期限；等待原执行器恢复。')
            return status('EXPIRED_WAITING_RECOVERY')
        if st=='PENDING_ACK' and age>=300:
            alert(c,incident,'MINER_ACK_DELAY','超过5分钟仍等待矿工确认；通道尚未结算。')
            return status('ACK_DELAY')
        if st=='OPEN' and ev.get('zero_output') is True and age>=480 and phase not in ('OUTPUT_VERIFIED','SDK_RETURNED'):
            alert(c,incident,'MINER_OUTPUT_DELAY','超过8分钟未观察到有效输出或链上推理记录；仍需等待链上终态。')
            return status('OUTPUT_DELAY')
        if (phase in ('OUTPUT_VERIFIED','SDK_RETURNED') or ev.get('zero_output') is False) and phase_age>=300:
            alert(c,incident,'SETTLEMENT_DELAY','已观察到输出或计算记录，但超过5分钟仍未确认最终结算。')
            return status('SETTLEMENT_DELAY')
        return status(st)
    if age>=300:
        alert(c,incident,'SESSION_OUTCOME_UNKNOWN','当前链上状态 '+str(st)[:60]+'；尚无可验证结算或退款。')
    return status(st)
