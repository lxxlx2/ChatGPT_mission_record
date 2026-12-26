#!/usr/bin/env python3
"""Human-readable FLOP status. Read-only local SQLite + existing finalized RPC reader.
No secrets, signatures, payments, scheduling, mail, or journal updates.
"""
import json
import shutil
import sqlite3
from contextlib import closing
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

DATA=Path.home()/".local/share/flop-agent"
SOURCE=Path.home()/"Library/Application Support/FLOPAgent/mission/research/projects/flop-network/agent"
BKK=timezone(timedelta(hours=7))
TERMINAL={"REFUNDED","VOUCHER_VERIFIED","PRECHECK_FAILED"}
PHASES={"PRECOMMITTED":"准备推理","SDK_STARTED":"正在连接矿工","CHANNEL_PREPARED":"已准备通道，等待推理","OUTPUT_VERIFIED":"输出已核验，等待结算","SDK_RETURNED":"SDK已返回，等待链上核账","REFUNDED":"退款已核验","VOUCHER_VERIFIED":"积分已核验","PRECHECK_FAILED":"矿工预检失败"}
STATES={"SCORED_SIGNED_OFFER_WAIT":"等待可核验的矿工签名报价","SCORED_SESSION_SUBMITTING":"推理执行中","SCORED_CHAIN_RECONCILIATION_PENDING":"等待链上核账","SCORED_RECONCILIATION_PENDING":"等待链上核账","SCORED_REFUNDED":"已退款，等待后续执行","SCORED_VOUCHER_VERIFIED":"已核验积分","SCORED_GRANT_COMPLETED":"本轮计分完成","SCORED_FAILURE_BUDGET_REACHED":"候选尝试已达上限","SCORED_ROUTE_COOLDOWN":"等待切换矿工","WAITING_GRANT_FINALITY_OR_FAUCET":"等待领取或 Faucet 就绪","WAITING_GRANT_FINALITY":"等待领取最终确认","ROLLOVER_WAITING_FAUCET":"等待 Faucet 就绪","WAITING_24H_OR_QUALIFYING_SPEND":"等待领取周期或有效消费","SCORED_REFUND_RECONCILIATION_REQUIRED":"退款待核账","SCORED_PRECHECK_FAILED":"矿工预检失败","SCORED_BALANCE_LOW":"测试币余额不足","SCORED_CHANNEL_LIST_UNVERIFIED":"通道列表未核实","SCORED_OPEN":"通道开放，等待推理","SCORED_PENDING_ACK":"等待矿工确认","SCORED_REFUND_RECHECK_NEXT_TICK":"等待退款核验","SCORED_REFUND_BACKOFF":"等待退款重查","SCORED_WAITING_VERIFIED_ROUTE_OR_GRANT":"等待可用矿工或领取","SCORED_CHAIN_UNVERIFIED":"链上状态未核实","SCORED_EXTERNAL_CHANNEL_OPEN":"存在未结清通道","SCORED_CLI_VERSION_REQUIRED":"CLI版本待核实"}
HEALTH={"OPEN":"开放中","PENDING_ACK":"等待矿工确认","ACK_DELAY":"矿工确认超时","OUTPUT_DELAY":"推理输出延迟","SETTLEMENT_DELAY":"结算延迟","CHAIN_UNVERIFIED":"链上状态未核实","REFUND_STALLED":"退款停滞","EXPIRED_WAITING_RECOVERY":"超期等待恢复","VOUCHER_VERIFIED":"积分已核验","REFUNDED":"已观察退款","SCORING_IDLE":"计分停滞","OBSERVATION_SUPERSEDED":"等待下一次采样","PREPARING":"准备中"}
def label(d,v):
    return d.get(v,v or "未核实")
def amount(v):
    s=str(v)
    if not s.isascii() or not s.isdigit():return "未核实"
    n=int(s)
    return str(n//10**18)+("."+str(n%10**18).zfill(18).rstrip("0") if n%10**18 else "")
def local_time(value):
    try:
        d=datetime.fromisoformat(value.replace("Z","+00:00"))
        if d.tzinfo is None:return "未核实"
        return d.astimezone(BKK).strftime("%m-%d %H:%M:%S")
    except (ValueError,TypeError,AttributeError):return "未核实"
def read_state():
    with closing(sqlite3.connect((DATA/"monitor.sqlite3").as_uri()+"?mode=ro",uri=True,timeout=4)) as c:
        kv=dict(c.execute("SELECT key,value FROM kv"))
        mail=c.execute("SELECT status FROM flop_mail ORDER BY created_at DESC LIMIT 1").fetchone()
        return kv,mail[0] if mail else "无记录"
def read_sessions():
    rows=[];errors=0
    for p in (DATA/"scored-sessions").glob("attempt-*.json"):
        try:
            j=json.loads(p.read_text())
            if not isinstance(j,dict) or not isinstance(j.get("state"),str):raise ValueError()
            rows.append(j)
        except (OSError,ValueError,TypeError):errors+=1
    return sorted(rows,key=lambda x:float(x.get("created",0))),errors
def chain_balance():
    candidate=DATA/"runtime-1014058-cli"/"node_modules"/".bin"/"flop"
    if not candidate.is_file():candidate=DATA/"runtime-1014057-cli"/"node_modules"/".bin"/"flop"
    cli=str(candidate) if candidate.is_file() else shutil.which("flop")
    node=shutil.which("node")
    if not cli or not node:return None
    try:
        r=subprocess.run([node,str(SOURCE/"scored_session.cjs"),cli,"balance","unused"],capture_output=True,text=True,timeout=45)
        for line in reversed(r.stdout.splitlines()):
            try:
                v=json.loads(line)
                if r.returncode==0 and v.get("ok") is True and amount(v.get("voucher_raw"))!="未核实" and amount(v.get("free_raw"))!="未核实":return v
            except (ValueError,AttributeError,TypeError):pass
    except (OSError,subprocess.SubprocessError):pass
    return None
def render(kv,mail,rows,errors,live):
    active=[x for x in rows if x["state"] not in TERMINAL]
    verified=sum(x["state"]=="VOUCHER_VERIFIED" for x in rows)
    print("FLOP 状态（曼谷时间）")
    if live:
        print("积分："+amount(live["voucher_raw"])+" Voucher（链上已确认）")
        print("可用余额："+amount(live["free_raw"])+" FLOP（链上已确认）")
    else:
        print("积分："+amount(kv.get("scored_voucher_raw"))+" Voucher（本地旧记录，实时查询失败）")
        old=kv.get("wallet_free_flop")
        if old in (None,"UNVERIFIED"):old=kv.get("wallet_last_known_free_flop","未核实")
        print("可用余额："+old+" FLOP（本地旧记录，最后成功观测 "+local_time(kv.get("wallet_last_known_at"))+"）")
    scored=kv.get("scored_status")
    mode=kv.get("execution_mode")
    blocked_network=kv.get("cycle_status") in ("WAITING_CHAIN_FINALITY","WAITING_PINNED_TESTNET","CURRENT_NETWORK_OBSERVATION_FAILED","CYCLE_CHECK_FAILED","SCORED_RUNTIME_REVIEW_REQUIRED","WAITING_VERIFIED_TESTNET_MINER_MODEL")
    state=kv.get("cycle_status") if blocked_network and mode!="SCORED_SESSION_SUBMITTING" else mode if mode=="SCORED_SESSION_SUBMITTING" else scored or mode
    STATES.update({"WAITING_CHAIN_FINALITY":"等待官方 RPC 最终区块","WAITING_PINNED_TESTNET":"等待测试网身份核验","CURRENT_NETWORK_OBSERVATION_FAILED":"当前网络观测失败","CYCLE_CHECK_FAILED":"业务检查失败"})
    STATES.update({'SCORED_RUNTIME_REVIEW_REQUIRED':'Runtime 兼容性待核验，停止付款','WAITING_VERIFIED_TESTNET_MINER_MODEL':'旧推理流程阻塞','SCORED_FAILURE_COOLDOWN':'短期失败退避','SCORED_ROUTE_QUARANTINE':'等待其他可用矿工','SCORED_FEE_PREFLIGHT_BLOCKED':'手续费预检阻塞，未付款','SCORED_CHANNEL_SCAN_CHECKPOINTED':'通道扫描已保存断点，未付款'})
    STATES.update({'SCORED_FEE_WINDOW_WAIT':'等待低手续费窗口，未付款','SCORED_FEE_WINDOW_UNVERIFIED':'手续费窗口未核实，未付款','SCORED_CHANNEL_NOT_FOUND':'通道未落链，等待安全核账','SCORED_PAID_OPEN_REJECTED':'链上拒绝开通，已核账；下一轮重新选路','SCORED_FENCE_RECONCILIATION_PENDING':'维护交易待最终核账，禁止新付款','SCORED_PREPARED_NONCE_RETIRED':'原通道未落链，旧 nonce 已安全结束'})
    STATES.update({'SCORED_RESERVE_HOLD':'保留余额，等待续领','SCORED_GRANT_SPEND_LIMIT':'本轮消费达到上限','SCORED_CLAIM_PRIORITY':'优先领取或核账','SCORED_JOURNAL_EVIDENCE_INVALID':'会话证据异常'})
    STATES.update({'SCORED_RPC_UNHEALTHY':'官方RPC暂不可用，未新增付款','SCORED_MAINTENANCE_CONSENT_REQUIRED':'待授权测试网维护','SCORED_MAINTENANCE_PROCESS_BUSY':'等待现有签名进程结束','SCORED_MAINTENANCE_RECHECK':'异常会话维护核验中','SCORED_MAINTENANCE_BOTH_CANDIDATES_PENDING':'两个同nonce候选待核账，禁止新增付款'})
    print("自动任务："+("已启用" if kv.get("scored_enabled")=="true" else "未启用或未核实")+"；"+label(STATES,state))
    if len(active)==1:
        j=active[0]
        print("当前会话："+label(PHASES,j.get("state"))+"；预算 "+amount(j.get("budget_raw"))+" FLOP")
    elif active:print("当前会话："+str(len(active))+" 个未核账会话")
    else:print("当前会话：无未核账会话")
    print("已核验计分会话："+str(verified)+" 次")
    terminal=[j for j in rows if j.get('state') in ('REFUNDED','VOUCHER_VERIFIED') and isinstance(j.get('evidence'),dict)]
    if terminal:
        last=max(terminal,key=lambda j:float(j.get('phase_at_epoch',j.get('created',0))))
        e=last['evidence']
        print("最近链上终态："+str(e.get('terminal_event',last['state']))+"；Voucher 实发 "+amount(e.get('issued_raw'))+"；消费 "+amount(e.get('spent_raw'))+" FLOP；本钱包终态交易手续费 "+amount(e.get('terminal_fee_agent_raw'))+" FLOP（不含开通费）")
        if last.get('sdk_error_phase') or last.get('sdk_error_code'):
            print("该会话 SDK 异常阶段："+str(last.get('sdk_error_phase','未核实'))+"；分类 "+str(last.get('sdk_error_code','未核实')))
        diagnostic=last.get("sdk_direct_diagnostics")
        if isinstance(diagnostic,dict) and diagnostic.get("version")==1:
            failure,recovery=(diagnostic.get(k) for k in ("failure","recovery"))
            if isinstance(failure,dict) and isinstance(recovery,dict):
                print(f"SDK 官方诊断：{failure.get('stage')}/{failure.get('code')}；恢复 {recovery.get('stage')}/{recovery.get('code')}/{recovery.get('outcome')}")
    try:
        review=json.loads(kv.get('scored_accounting_review','{}'))
        if review.get('state')=='VOUCHER_ACCOUNTING_REVIEW_REQUIRED':
            print("Voucher 规则待核验：链上发行 "+amount(review.get('observed_issued_raw'))+"；押金 "+amount(review.get('escrow_raw'))+" FLOP；尚未计入本地有效消费")
    except (ValueError,TypeError,AttributeError):pass
    print("本轮已计分消费："+amount(kv.get("scored_grant_spent_raw"))+" FLOP；最低储备："+amount(kv.get("scored_reserve_raw"))+" FLOP")
    if not errors:
        try:
            import grant_accounting
            g=grant_accounting.report(kv,rows)
            if g:
                print('最近实际到账：'+amount(g['grant_raw'])+' FLOP；最终区块 '+str(g['grant_height'])+'；本轮核验结算 '+str(g['sessions'])+' 次')
                print('本轮独立核算：有效消费 '+amount(g['spent_raw'])+' FLOP；Voucher '+amount(g['issued_raw'])+'；矿工实收 '+amount(g['miner_paid_raw'])+' FLOP')
                print('已核实终态手续费：'+amount(g['known_terminal_fees_raw'])+' FLOP（不含开通费；未知 '+str(g['unknown_terminal_fee_sessions'])+' 次）；已记录输出token '+str(g['known_output_tokens'])+'（未知 '+str(g['unknown_output_token_sessions'])+' 次）')
                history=grant_accounting.recent_grants(kv,rows,limit=4)
                if len(history)>1:
                    print('近期实际领取：'+' / '.join(amount(x['grant_raw'])+' FLOP（核验结算 '+str(x['sessions'])+' 次）' for x in history))
                if g.get('refill_scenario_raw'):
                    print('下轮续领研究估算：'+amount(g['refill_scenario_raw'])+' FLOP（非官方承诺，未核实最终公式及归属）')
            else:print('本轮独立到账/消费核算：未核实')
        except (ValueError,TypeError,AttributeError):pass
    claim=kv.get("faucet_claim_status","未核实")
    reason=kv.get("faucet_claim_reason","")
    when=kv.get("faucet_claim_retry_at","")
    try:
        retry=datetime.fromtimestamp(int(when),BKK)
        when=retry.strftime("%m-%d %H:%M:%S")
        retry_text=("重试已到期 "+when if retry<=datetime.now(BKK) else "下次重试 "+when)
    except (ValueError,TypeError,OverflowError,OSError):retry_text="重试时间未核实"
    gate=kv.get("faucet_claim_gate","未核实")
    if gate=="BLOCKED_OR_BACKOFF":gate="领取门禁阻塞或等待退避"
    elif gate=="EXISTING_NONCE_LANE_READY":gate="原 nonce 专属通道核验通过"
    elif gate=="AGGREGATE_READY":gate="整体门禁通过"
    print("续领："+claim+("；"+reason if reason and reason not in ("NONE","UNVERIFIED") else "")+("；"+retry_text+"；"+gate if claim!="CHAIN_FINALIZED" else ""))
    if kv.get('faucet_receipt_status') not in (None,'UNVERIFIED'):
        print('异步回执状态：'+kv['faucet_receipt_status']+'；最近查询 '+local_time(kv.get('faucet_receipt_checked_at')))
    try:
        due=datetime.fromtimestamp(int(kv.get("faucet_refill_due_epoch","")),BKK)
        print("续领资格："+("已核验" if kv.get("faucet_refill_eligible")=="true" else "未满足或未核实")+"；冷却截止 "+due.strftime("%m-%d %H:%M:%S")+("（已到期）" if due<=datetime.now(BKK) else ""))
    except (ValueError,TypeError,OverflowError,OSError):pass
    print("领取门禁："+gate+"；"+kv.get("faucet_gate_detail","未核实")+"；续领池剩余 "+kv.get("faucet_refill_pool_remaining","未核实")+" FLOP")
    print("官方额度观测：基础续领 "+kv.get("faucet_refill_flop","未核实")+" FLOP；滚动24小时上限 "+kv.get("faucet_rolling_cap_flop","未核实")+" FLOP；最低有效消费 "+kv.get("faucet_minimum_spend_flop","未核实")+" FLOP；消费系数 "+kv.get("faucet_refill_multiplier","未核实")+"；策略识别 "+kv.get("faucet_policy_supported","未核实")+"；采样 "+kv.get("faucet_limits_asof","未核实"))
    print("网络核验：RPC "+kv.get("rpc_reachable","未核实")+"；调度最终区块 "+kv.get("finalized_height","未核实")+"；Faucet 索引器 "+kv.get("faucet_indexer_ready","未核实"))
    print("身份核验：profile "+kv.get("profile_status","未核实")+"；来源 "+kv.get("rpc_identity_source","未核实")+"；genesis match "+kv.get("rpc_genesis_matches_expected","未核实")+"；observed genesis "+kv.get("observed_genesis","未核实"))
    print("CLI原始观测：RPC "+kv.get("cli_rpc_reachable","未核实")+"；genesis match "+kv.get("cli_genesis_match","未核实")+"；Faucet链绑定 "+kv.get("cli_faucet_matches_rpc","未核实"))
    print("Runtime核验：CLI "+kv.get("rpc_spec_version","未核实")+"；计分门禁来源 "+kv.get("scored_runtime_source","未核实")+"；独立最终版本 "+kv.get("scored_runtime_finalized_spec","未核实")+"；独立实时版本 "+kv.get("scored_runtime_live_spec","未核实"))
    print("业务循环："+kv.get("cycle_status","未核实")+"；已核验执行 Runtime "+kv.get("scored_runtime_effective_spec","未核实")+"；CLI "+kv.get("scored_cli_version","未核实"))
    if kv.get("scored_recovery_mode")=="LOWEST_LIVE_ESCROW":
        print("计分策略：按可核实的矿工实时报价从低到高；续领仍按链上矿工实收独立核验")
    if kv.get("scored_recovery_mode")=="VERIFIED_COMPUTE_YIELD":
        if kv.get("scored_runtime_effective_spec")=="1014058":
            print("计分策略：已验证单轮路径优先；原生多轮零输出失败待技术核验；续领按矿工实收" if kv.get("scored_long_route")=="NATIVE_ZERO_TURN_DIRECT_FALLBACK" else "计分策略：仅近期已成功结算、签名报价支持且未发生该路径零轮付费失败时使用官方 LongSession 最多三轮；否则单轮，已验证路径输出上限2048；续领按矿工实收")
            recent_long=next((x for x in reversed(rows) if x.get('long_workload')),None)
            if recent_long:
                info=recent_long.get('long_session',{})
                print("最近多轮："+str(info.get('turns',0))+" 轮；已核验输出 token "+str(info.get('output_tokens','未核实'))+"；本地 G_n "+str(info.get('aggregate_gn','未核实'))+"；"+str(recent_long.get('long_fallback') or recent_long.get('long_stop') or recent_long.get('state')))
        else:print("计分策略：优先近期可结算矿工与实测算力，每次最多 1024 输出 token；续领按链上矿工实收")
    if kv.get("scored_recovery_mode")=="REFILL_FIRST":
        print("恢复策略：优先达到续领消费门槛，选择可核实的最小押金")
    if kv.get('scored_fee_window_report'):
        try:
            w=json.loads(kv.get("scored_fee_window_report","{}"))
            print("手续费窗口："+str(w.get("code","未核实"))+"；退款估价 "+amount(w.get("recovery_raw"))+" FLOP；手续费预留下界 "+amount(w.get("fee_lower_bound_raw"))+" FLOP（不含开通费）；采样 "+local_time(w.get("observed_at")))
            if w.get('adaptive_fee_policy') is True:
                print('费用策略：按实际可用余额、真实最低签名报价和本次费用预留决定；历史失败费估算仅统计 '+amount(w.get('historical_failed_fee_estimate_raw'))+' FLOP')
            elif w.get('compute_fee_headroom_raw') is not None:
                print("测试网失败手续费预算：滚动 24 小时剩余 "+amount(w['compute_fee_headroom_raw'])+" / "+amount(w.get("compute_daily_fee_risk_raw","5000000000000000000"))+" FLOP（失败及未证实结算按开通和可能退款估价；已拿分结算不扣失败额度）；较高手续费暂停："+("是" if w.get('compute_elevated_hold') else "否"))
            if w.get('runtime') in (1014049,1014057,1014058):
                print('SDK手续费倍率：实时 '+amount(w.get('sdk_fee_multiplier_raw'))+'x；最终 '+amount(w.get('sdk_fee_finalized_raw'))+'x；上限 '+amount(w.get('sdk_fee_limit_raw'))+'x；门禁 '+str(w.get('sdk_fee_gate','UNVERIFIED')))
        except (ValueError,TypeError,AttributeError):pass
    try:
        rr=json.loads(kv.get('scored_rpc_selection','{}'));obs=rr.get('reports',[])
        if obs:print('RPC连接选择：'+str(obs[-1].get('code'))+'；尝试 '+str(len(obs))+'；最终区块 '+str(obs[-1].get('height'))+'；观测 '+local_time(rr.get('observed_at')))
        timing=json.loads(kv.get('scored_prepare_timing','{}'))
        if timing:print('最近费用满足至SDK启动：'+str(timing.get('ready_to_sdk_launch_s'))+' 秒；'+local_time(timing.get('observed_at')))
        ar=json.loads(kv.get('scored_maintenance_report','{}'))
        if ar:print('最近自动维护：'+str(ar.get('state') or ar.get('code') or '未核实')+'；'+local_time(ar.get('at')))
        import auto_recovery
        print('测试网自动维护：'+('已授权' if auto_recovery.enabled(DATA,kv.get('wallet_address')) else '未授权'))
    except (OSError,ValueError,TypeError,AttributeError):pass
    if kv.get('scored_last_sdk_result'):
        print('最近SDK结果：'+kv['scored_last_sdk_result'][:100])
    if kv.get("scored_fee_poll_policy"):
        print("低费检测策略："+kv["scored_fee_poll_policy"]+"（目标间隔，受 RPC 延迟和原任务周期限制）")
    if kv.get("scored_fee_report"):
        try:
            fee=json.loads(kv["scored_fee_report"])
            print("上次完整手续费预检："+str(fee.get("code","未核实"))+"；开通 "+amount(fee.get("open_raw"))+" FLOP；退款 "+amount(fee.get("recovery_raw"))+" FLOP；估算预留 "+amount(fee.get("reserve_raw"))+" FLOP")
        except (ValueError,TypeError,AttributeError):pass
    if live and str(live.get("height","")).isdigit():
        print("余额实时核验区块："+str(live["height"]))
    if kv.get("faucet_claim_gate")=="CHECKING":
        print("领取检查：正在检查或尚未写入本轮终态；不代表已提交领取。")
    print("领取健康："+kv.get("faucet_health","未核实")+"；本轮请求："+kv.get("faucet_claim_attempt_count","未核实"))
    if not errors:
        try:
            import liquidity,time
            r=liquidity.failure_policy(rows,time.time())
            retry=r.get("next_allowed_epoch",0)
            retry_text=("；下次预算开放 "+datetime.fromtimestamp(float(retry),BKK).strftime("%m-%d %H:%M:%S")) if retry else ""
            print("失败记录：链上失败 "+str(r.get("paid_24h","未核实"))+"（24小时）；未付款预检失败 "+str(r.get("precheck_24h","未核实"))+"（24小时）；RPC预检失败 "+str(r.get("rpc_24h",0))+"（24小时）；近30分钟矿工/链上失败 "+str(r.get("all_30m","未核实"))+"；短暂冷却矿工 "+str(len(r.get("quarantine",{})))+"；维护交易 "+str(r.get("maintenance_24h",0))+"（手续费 "+amount(r.get("maintenance_fee_raw","0"))+" FLOP）"+retry_text)
        except (ValueError,TypeError,AttributeError,OverflowError,OSError):pass
    if kv.get("miner_discovery_report"):
        try:
            r=json.loads(kv["miner_discovery_report"])
            print("矿工发现："+str(r.get("gateway","未核实"))+"；候选 "+str(r.get("eligible","未核实"))+" / "+str(r.get("reviewed_pairs","未核实"))+"；最近扫描 "+local_time(kv.get("miner_discovery_at")))
            from collections import Counter
            reasons=Counter(str(x.get("reason","UNKNOWN")) for x in r.get("excluded",[]) if isinstance(x,dict))
            print("矿工筛选：Gateway 有效报价对 "+str(r.get("active_gateway_pairs","未核实"))+"；审核直连候选 "+str(r.get("direct_candidates","未核实"))+"；排除原因 "+("、".join(k+":"+str(v) for k,v in reasons.most_common()) or "无记录"))
        except (ValueError,TypeError,AttributeError):pass
    if kv.get("miner_probe_status"):
        print("矿工握手："+kv["miner_probe_status"])
    if kv.get("channel_scan_report"):
        try:
            scan=json.loads(kv["channel_scan_report"])
            if scan.get("scope")=="WALLET_RESERVATIONS":
                print("通道核验：钱包级链上预留检查"+"；活跃预留 "+str(scan.get("reservation_count","未核实"))+"；已核实关闭通道 "+str(scan.get("count") if scan.get("count") is not None else "未核实")+"；无需全网历史扫描" if scan.get("complete") is True else "通道核验：存在钱包活跃预留，暂停新付款")
            else:
                print("通道扫描："+("完整" if scan.get("complete") is True else "发现未关闭通道" if scan.get("open_found") is True else str(scan.get("code") or "未完成"))+"；页数 "+str(scan.get("pages") or 0)+"；链上通道 "+str(scan.get("scanned") or 0)+"；本钱包 "+str(scan.get("count") if scan.get("count") is not None else "未核实")+("；已断点续扫" if scan.get("resumed") else "")+("；维护交易后复用完整扫描" if scan.get("reuse")=="FINALIZED_FENCE" else "")+"；快照区块 "+str(scan.get("height") or "未核实"))
        except (ValueError,TypeError,AttributeError):pass
    health=label(HEALTH,kv.get("scored_health"))
    err=kv.get("current_error")
    print("异常感知："+health+("；"+err if err else "")+("；会话记录读取失败 "+str(errors)+" 个" if errors else ""))
    print("最近任务："+local_time(kv.get("last_scheduler_tick_utc"))+"；最近邮件："+("已确认历史送达" if mail=="SENT_VERIFIED" else "仅本地记录，随加密日报汇总" if mail=="LOCAL_ONLY" else mail))
    if not live:print("提示：当前积分未能实时核实。")
def digest_snapshot(kv, rows, errors, live, asof):
    """Minimal redacted status for the existing Crypto Daily publisher.
    Window is local verified-observation time (not inferred chain block time).
    Amounts are exact integer raw strings; unknown evidence stays null.
    """
    import grant_accounting
    def raw(v):
        return str(v) if isinstance(v,(str,int)) and str(v).isascii() and str(v).isdigit() else None
    def safe_code(v):
        return v if isinstance(v,str) and len(v)<=100 and all(ch.isascii() and (ch.isalnum() or ch in '_-') for ch in v) else None
    active=sum(x.get('state') not in TERMINAL for x in rows)
    cutoff=asof.timestamp()-86400
    verified=[];seen=set();invalid=False
    for x in rows:
        if x.get('state')!='VOUCHER_VERIFIED':continue
        e=x.get('evidence') or {}
        try:
            stamp=float(x['phase_at_epoch'])
            if not cutoff<stamp<=asof.timestamp():continue
            if (e.get('ok') is not True or e.get('state')!='VOUCHER_VERIFIED'
                    or e.get('channel')!=x.get('channel') or not x.get('channel')
                    or not isinstance(e.get('tx'),str) or not e['tx'].startswith('0x') or len(e['tx'])!=66
                    or not isinstance(e.get('block'),int) or e['block']<=0
                    or e['tx'] in seen or x.get('genesis')!=grant_accounting.GENESIS
                    or x.get('wallet')!=kv.get('wallet_address')
                    or any(raw(e.get(k)) is None for k in ('issued_raw','spent_raw','miner_paid_raw'))
                    or int(e['issued_raw'])<=0 or int(e['spent_raw'])<=0):
                invalid=True;continue
            seen.add(e['tx']);verified.append(e)
        except (KeyError,ValueError,TypeError):invalid=True
    grant=grant_accounting.report(kv,rows) if not errors else None
    chain=live if isinstance(live,dict) and live.get('ok') is True and type(live.get('height')) is int and raw(live.get('voucher_raw')) is not None and raw(live.get('free_raw')) is not None else None
    last= max(verified,key=lambda e:e['block'],default=None)
    complete=not errors and not invalid
    return {
        'schema':'FLOP_DAILY_DIGEST_V1','asof_utc':asof.astimezone(timezone.utc).isoformat(),
        'balance_source':'FINALIZED_RPC' if chain else 'LOCAL_LAST_KNOWN',
        'finalized_height':chain['height'] if chain else None,
        'voucher_raw':raw(chain['voucher_raw']) if chain else raw(kv.get('scored_voucher_raw')),
        'free_raw':raw(chain['free_raw']) if chain else None,
        'local_last_known_free_flop':None if chain else kv.get('wallet_last_known_free_flop'),
        'last_balance_at':kv.get('wallet_last_known_at') if not chain else asof.isoformat(),
        'window':'last_24h_local_finalized_observation','window_complete':complete,
        'settlements_24h':len(verified) if complete else None,
        'voucher_increase_24h_raw':str(sum(int(e['issued_raw']) for e in verified)) if complete else None,
        'settled_spent_24h_raw':str(sum(int(e['spent_raw']) for e in verified)) if complete else None,
        'miner_paid_24h_raw':str(sum(int(e['miner_paid_raw']) for e in verified)) if complete else None,
        'known_sessions':sum(x.get('state')=='VOUCHER_VERIFIED' for x in rows) if not errors else None,
        'active_sessions':active if not errors else None,
        'last_settlement_block':last['block'] if last else None,
        'last_settlement_voucher_raw':raw(last['issued_raw']) if last else None,
        'last_grant_raw':raw(grant['grant_raw']) if grant else None,
        'last_grant_timestamp_ms':raw(grant['grant_timestamp_ms']) if grant else None,
        'last_grant_block':grant['grant_height'] if grant else None,
        'grant_miner_paid_raw':raw(grant['miner_paid_raw']) if grant else None,
        'refill_due_epoch':raw(kv.get('faucet_refill_due_epoch')),
        'refill_eligible':kv.get('faucet_refill_eligible') if kv.get('faucet_refill_eligible') in ('true','false') else None,
        'faucet_gate':safe_code(kv.get('faucet_gate_detail')),
        'signing_held':kv.get('faucet_signing_held') if kv.get('faucet_signing_held') in ('true','false') else None,
        'rolling_cap_flop':raw(kv.get('faucet_rolling_cap_flop')),
        'faucet_limits_asof':kv.get('faucet_limits_asof'),
        'last_tick_utc':kv.get('last_scheduler_tick_utc'),
        'cycle_status':safe_code(kv.get('cycle_status')),
        'runtime':raw(kv.get('scored_runtime_effective_spec')),
        'long_route':safe_code(kv.get('scored_long_route')),
        'receipt_errors':errors
    }

def main():
    if sys.argv[1:]==["--self-test"]:
        assert amount("950000000000000000")=="0.95"
        assert amount("3500000000000000000")=="3.5"
        assert amount("0")=="0"
        assert amount(None)=="未核实"
        assert local_time("2026-11-30T18:17:21+00:00")=="12-01 01:17:21"
        print("STATUS_SELF_TEST_PASS")
        return
    if sys.argv[1:]==['--digest-json']:
        live=chain_balance()
        try:kv,_=read_state();rows,errors=read_sessions()
        except (OSError,sqlite3.Error,ValueError,TypeError):
            print(json.dumps({'schema':'FLOP_DAILY_DIGEST_V1','error':'LOCAL_STATE_UNAVAILABLE'}));return
        print(json.dumps(digest_snapshot(kv,rows,errors,live,datetime.now(timezone.utc)),ensure_ascii=False))
        return
    # Read the local scheduler snapshot after the potentially slow RPC request
    # rather than displaying a pre-query cycle state beside a newer balance.
    live=chain_balance()
    try:kv,mail=read_state();rows,errors=read_sessions()
    except (OSError,sqlite3.Error,ValueError,TypeError):
        print("FLOP 状态：本地记录读取失败；积分未核实")
        sys.exit(1)
    render(kv,mail,rows,errors,live)
if __name__=="__main__":main()
