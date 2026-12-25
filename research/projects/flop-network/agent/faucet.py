"""Pinned Testnet D10 grant using reviewed official CLI releases.
Persist the nonce before signing. Reconcile only that nonce. Never create a
second grant until an independent finalized spend/eligibility verifier exists.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from agent import DATA, utc
from mail import enqueue
from liquidity import retry_delay, terminal_busy
import faucet_receipt

IDENTITY=DATA/'agent-identity.json'
GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
RECHECK_SECONDS=900
# Official 0.9.1 release uses SDK 0.12.1 and admits runtime 1014039.
# https://github.com/flop-labs/network/commit/942db04ae9cf3fed442190d824f4f8da6508a751
REVIEWED_CLI_VERSIONS=frozenset(('0.9.0','0.9.1','0.10.3','0.10.5','0.11.0','0.11.1'))


def supported_refill_policy(chain, agent):
    """Recognize observed official policy; keep the existing 24h cycle unchanged."""
    def number(v):
        if type(v) not in (str,int) or not re.fullmatch(r'[0-9]{1,30}',str(v)):
            raise ValueError('BAD_LIMIT')
        return int(v)
    try:
        if (agent['claimPath']!='/v1/testnet/agent-claims'
                or agent['rolloverRequiresSpend'] is not True
                or number(agent['refillFlop'])!=10
                or number(agent['cooldownSeconds'])!=86400):
            return False
        cap=number(agent['rolling24HourCapFlop'])
        if cap==10:
            return True
        # Official /chain and /limits agreed on 1000 (Dec 11) and 100 (Dec 17).
        # This does not authorize a shorter cooldown or a larger grant.
        a=chain.get('agentClaims',{})
        return (cap in (100,1000) and chain.get('asyncClaims') is True
                and a.get('path')==agent['claimPath']
                and number(a['refillFlop'])==10
                and number(a['rolling24HourCapFlop'])==cap
                and number(a['refillSpendMultiplier'])==number(agent['refillSpendMultiplier'])==2
                and str(a['minimumRefillSpendFlop'])==str(agent['minimumRefillSpendFlop'])=='0.425')
    except (ValueError,TypeError,KeyError,AttributeError):
        return False


def inference_cli():
    for name in ('runtime-1014058-cli','runtime-1014057-cli'):
        candidate=IDENTITY.parent/name/'node_modules'/'.bin'/'flop'
        if candidate.is_file():return str(candidate)
    return shutil.which('flop')


def claim_cli():
    # Optional isolated official CLI for faucet only; never replace inference CLI.
    candidate=IDENTITY.parent/'faucet-cli'/'node_modules'/'.bin'/'flop'
    return str(candidate) if candidate.is_file() else shutil.which('flop')


def pending_agent_retry_ready(fetch, grant, wallet, now, *, report=None, allow_healthy=False, verified_refill=False):
    """Narrow exception for an already persisted unknown grant on a degraded
    aggregate service. Fresh official lane evidence is required; never creates
    a new nonce, changes eligibility, bypasses rate limits, or relaxes reserve.
    """
    try:
        if (not isinstance(grant,dict) or grant.get('status') not in
                ('SAME_NONCE_RECONCILIATION_PENDING','OUTCOME_UNKNOWN_PRECOMMITTED')
                or grant.get('address')!=wallet or grant.get('genesis')!=GENESIS
                or grant.get('tx_hash') or not isinstance(grant.get('nonce'),str)
                or not re.fullmatch(r'(0|[1-9][0-9]{0,18})',grant['nonce'])
                or type(grant.get('retry_at')) is not int or now<grant['retry_at']):
            return False
        capacity_only = (verified_refill and grant.get('status')=='SAME_NONCE_RECONCILIATION_PENDING'
                         and grant.get('reason')=='faucet_busy' and not grant.get('receipt_status')
                         and grant.get('last_response_fields',{}).get('code')=='FAUCET_REFUSED'
                         and grant.get('last_response_fields',{}).get('retryable') is True)
        return degraded_agent_lane_ready(fetch,now,report=report,allow_healthy=allow_healthy,
                                         same_nonce_capacity=capacity_only)
    except (ValueError,TypeError,KeyError,AttributeError):
        return False


def degraded_agent_lane_ready(fetch,now,*,report=None,allow_healthy=False,same_nonce_capacity=False):
    """Fresh official Agent evidence; unrelated sponsor states may change.
    No new grant is authorized here: caller proves cooldown/spend or same nonce.
    """
    def result(ok,code):
        if report is not None:report['reason']=code
        return ok
    try:
        chain=json.loads(fetch('https://faucet.flop.network/chain'))
        limits=json.loads(fetch('https://faucet.flop.network/limits'))
        health=json.loads(fetch('https://faucet.flop.network/health'))
        def fresh(stamp):
            t=datetime.fromisoformat(stamp.replace('Z','+00:00'))
            return t.tzinfo is not None and -30<=now-t.timestamp()<=300
        def integer(v):
            if type(v) not in (str,int) or not re.fullmatch(r'[0-9]{1,30}',str(v)):
                raise ValueError('BAD_LIMIT')
            return int(v)
        d=health['dependencies']; funding=d['funding']; f=limits['faucet']
        cs=limits['claimService']; a=f['agent']
        if not (chain['network']=='testnet' and chain['genesisHash']==GENESIS
                and limits['network']=='testnet' and cs['genesisHash']==GENESIS):
            return result(False,'GENESIS_MISMATCH')
        if (allow_healthy or same_nonce_capacity) and cs.get('rpc') not in ('wss://testnet.flop.network','wss://testnet.flop.network/'):
            return result(False,'CLAIM_SERVICE_RPC_BINDING_UNVERIFIED')
        if limits['stale'] is not False or not fresh(limits['asOf']):
            return result(False,'LIMITS_STALE')
        if cs['indexerReady'] is not True or d['indexer']['ok'] is not True:
            return result(False,'INDEXER_NOT_READY')
        if (d['indexer']['details']['binding']['genesis']!=GENESIS
                or type(d['indexer']['details']['validUntil']) is not int
                or d['indexer']['details']['validUntil']<=now*1000):
            return result(False,'INDEXER_BINDING_UNVERIFIED')
        if limits['signingHeld'] is not False or d['signing']['held'] is not False:
            return result(False,'SIGNING_HELD')
        if f['status']!='open' or f['funded'] is not True:
            return result(False,'AGENT_LANE_NOT_FUNDED_OPEN')
        if not supported_refill_policy(chain,a):
            return result(False,'AGENT_POLICY_CHANGED_REVIEW_REQUIRED')
        if integer(f['dailyCap']['remainingFlop'])<10 or integer(f['balanceFlop'])<integer(f['minBalanceFlop'])+10:
            return result(False,'GLOBAL_FUNDING_INSUFFICIENT')
        # New December 3 split pools. A depleted starter pool must not veto a
        # verified refill, but a depleted refill pool must stop it.
        if 'pools' in a and integer(a['pools']['refill']['remainingFlop'])<10:
            return result(False,'REFILL_POOL_INSUFFICIENT')
        if not (health['live'] is True and health['connected'] is True
                and health['signer']==f['signer'] and re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{42,55}',f['signer'])
                and d['signer']['ok'] is True and d['ip_classification']['ok'] is True):
            return result(False,'CRITICAL_HEALTH_UNVERIFIED')
        if any(isinstance(v,dict) and v.get('ok') is False for k,v in d.items() if k!='funding'):
            return result(False,'OTHER_DEPENDENCY_UNHEALTHY')
        if (allow_healthy and health['ready'] is True and funding['ok'] is True
                and funding['stale'] is False and fresh(funding['asOf'])
                and funding['faucet']['status']=='open'):
            return result(True,'AGENT_REFILL_LANE_VERIFIED')
        if not (health['status']=='degraded' and health['ready'] is False
                and funding['ok'] is False and funding['stale'] is False
                and fresh(funding['asOf']) and funding['faucet']['status']=='open'):
            return result(False,'FUNDING_HEALTH_UNVERIFIED')
        states=[funding['sponsor'][k]['status'] for k in ('miner','validator')]
        known={'open','daily_limit_reached','automatic_full','low_balance'}
        if report is not None:report.update(miner_sponsor=states[0],validator_sponsor=states[1])
        # Miner lease capacity is independent of agent refills. Accept this
        # specific capacity label only for an already-due, verified refill
        # with an explicit retryable refusal, never for a new claim.
        if same_nonce_capacity and states[0]=='positions_full' and states[1] in known:
            return result(True,'EXISTING_NONCE_SPONSOR_CAPACITY_VERIFIED')
        if any(x not in known for x in states) or all(x=='open' for x in states):
            return result(False,'DEGRADED_CAUSE_UNVERIFIED')
        return result(True,'AGENT_REFILL_LANE_VERIFIED')
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return result(False,'OFFICIAL_LANE_EVIDENCE_UNAVAILABLE')


def funding_observation(conn, *, fetch, cli_status, runner=subprocess.run, chain_reader=None):
    """Read-only observations, never infer a grant from balance alone."""
    def save(k,v):
        conn.execute('INSERT OR REPLACE INTO kv VALUES (?,?)',(k,str(v)))
    for k in ('faucet_pool_flop','faucet_daily_remaining_flop','faucet_pending_grants',
              'faucet_grant_flop','faucet_refill_flop','faucet_rolling_cap_flop','faucet_refill_multiplier','faucet_minimum_spend_flop','faucet_policy_supported','faucet_refill_pool_remaining','faucet_refill_pool_schema','faucet_limits_asof','faucet_indexer_ready','faucet_signing_held','wallet_free_flop','wallet_reserved_flop',
              'wallet_balance_at','wallet_balance_source','wallet_balance_error','wallet_balance_height','wallet_address','faucet_signer','faucet_lane_status','faucet_claim_path','faucet_rollover_requires_spend'):
        save(k,'UNVERIFIED')
    save('funding_observed_at',utc())
    save('wallet_funding_state','UNVERIFIED')
    save('faucet_claim_status','NOT_ATTEMPTED_OR_NOT_RECORDED')
    for k in ('faucet_claim_at','faucet_claim_nonce','faucet_claim_tx','faucet_claim_reason','faucet_claim_retry_at','faucet_claim_last_attempt_epoch','faucet_claim_attempt_count','faucet_receipt_status','faucet_receipt_checked_at'):
        save(k,'UNVERIFIED')
    try:
        obj=json.loads(IDENTITY.read_text())
        address=obj.get('address')
        if not isinstance(address,str) or not re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{42,55}',address):
            raise ValueError('INVALID_ADDRESS')
        save('wallet_address',address)
        key=active_claim_key(conn,address)
        row=conn.execute('SELECT value FROM kv WHERE key=?',(key,)).fetchone()
        if row:
            claim=json.loads(row[0])
            for field,k in (('status','faucet_claim_status'),('at','faucet_claim_at'),
                            ('nonce','faucet_claim_nonce'),('tx_hash','faucet_claim_tx'),
                            ('reason','faucet_claim_reason'),('retry_at','faucet_claim_retry_at'),('last_attempt_epoch','faucet_claim_last_attempt_epoch'),('attempt_count','faucet_claim_attempt_count'),('receipt_status','faucet_receipt_status'),('receipt_checked_at','faucet_receipt_checked_at')):
                save(k,claim.get(field,'UNVERIFIED'))
    except (OSError,ValueError,TypeError,AttributeError):
        address=None
    try:
        chain=json.loads(fetch('https://faucet.flop.network/chain'))
        limits=json.loads(fetch('https://faucet.flop.network/limits'))
        if chain.get('network')!='testnet' or chain.get('genesisHash')!=GENESIS or limits.get('network')!='testnet' or limits.get('stale') is not False:
            raise ValueError('FAUCET_IDENTITY_OR_FRESHNESS')
        f=limits['faucet']
        agent=f.get('agent',{})
        # A policy observation is not a grant entitlement. Mark unsupported
        # or unverified policy explicitly instead of using the base amount alone.
        save('faucet_policy_supported',str(supported_refill_policy(chain,agent)).lower())
        for name,field in (('faucet_rolling_cap_flop','rolling24HourCapFlop'),('faucet_refill_multiplier','refillSpendMultiplier'),('faucet_minimum_spend_flop','minimumRefillSpendFlop')):
            value=agent.get(field)
            if type(value) in (str,int) and re.fullmatch(r'[0-9]{1,30}(?:\.[0-9]{1,18})?',str(value)):
                save(name,value)
        if 'pools' in agent:
            save('faucet_refill_pool_schema','SPLIT')
            remaining=agent.get('pools',{}).get('refill',{}).get('remainingFlop')
            if re.fullmatch(r'[0-9]{1,30}',str(remaining)):save('faucet_refill_pool_remaining',remaining)
        else:save('faucet_refill_pool_schema','LEGACY')
        for name,value in (('faucet_indexer_ready',limits.get('claimService',{}).get('indexerReady')),('faucet_signing_held',limits.get('signingHeld'))):
            if type(value) is bool:save(name,str(value).lower())
        save('faucet_lane_status',f.get('status','UNVERIFIED'))
        save('faucet_claim_path',f.get('agent',{}).get('claimPath','UNVERIFIED'))
        save('faucet_rollover_requires_spend',str(f.get('agent',{}).get('rolloverRequiresSpend')).lower())
        signer=f.get('signer')
        if isinstance(signer,str) and re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{42,55}',signer):
            save('faucet_signer',signer)
        for k,v in (('faucet_pool_flop',f.get('balanceFlop')),
                    ('faucet_daily_remaining_flop',f.get('dailyCap',{}).get('remainingFlop')),
                    ('faucet_pending_grants',f.get('pendingGrants')),
                    ('faucet_grant_flop',f.get('agent',{}).get('grantFlop')),
                    ('faucet_refill_flop',f.get('agent',{}).get('refillFlop'))):
            if re.fullmatch(r'[0-9]{1,30}',str(v)):
                save(k,v)
        if isinstance(limits.get('asOf'),str):
            save('faucet_limits_asof',limits['asOf'][:40])
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        pass
    if address and cli_status.get('observed_genesis')==GENESIS and cli_status.get('rpc_genesis_matches_expected') is True:
        try:
            cli=inference_cli()
            if not cli:
                raise ValueError('NO_CLI')
            source='CLI'
            try:
                cp=runner([cli,'--network','testnet','balance',address,'--json'],capture_output=True,text=True,timeout=35,check=False)
                if cp.returncode:
                    raise ValueError('RUNTIME_INCOMPATIBLE' if 'RUNTIME_INCOMPATIBLE' in (cp.stdout+cp.stderr) else 'CLI_BALANCE_FAILED')
                bal=json.loads(cp.stdout)
            except (OSError,ValueError,TypeError,subprocess.SubprocessError) as exc:
                code=str(exc)
                code=code if code in ('RUNTIME_INCOMPATIBLE','CLI_BALANCE_FAILED') else 'CLI_BALANCE_UNAVAILABLE'
                save('wallet_balance_error',code)
                if chain_reader is None:
                    from cycle import chain_check
                    reader=chain_check
                else:
                    reader=chain_reader
                bal=reader('balance',{'wallet':address})
                if not bal.get('ok') or bal.get('finalized') is not True or bal.get('genesis')!=GENESIS:
                    save('wallet_balance_error',code+' / '+str(bal.get('code','FINALIZED_BALANCE_UNVERIFIED'))[:80])
                    raise ValueError('FINALIZED_BALANCE_UNVERIFIED')
                source='FINALIZED_RPC'
                save('wallet_balance_height',bal.get('height','UNVERIFIED'))
            # CLI reports chain base units, 18 decimals. No heuristic unit conversion.
            if not isinstance(bal,dict) or bal.get('address')!=address:
                raise ValueError('BALANCE_SCHEMA_OR_ADDRESS_MISMATCH')
            from decimal import Decimal
            for field in ('free','reserved'):
                if type(bal.get(field)) not in (int,str) or not re.fullmatch(r'[0-9]{1,40}',str(bal[field])):
                    raise ValueError('BALANCE_UNITS_UNVERIFIED')
            free=Decimal(str(bal['free']))/Decimal(10**18)
            reserved=Decimal(str(bal['reserved']))/Decimal(10**18)
            save('wallet_free_flop',format(free,'f'))
            save('wallet_reserved_flop',format(reserved,'f'))
            stamp=utc()
            save('wallet_balance_at',stamp)
            save('wallet_balance_source',source)
            save('wallet_last_known_free_flop',format(free,'f'))
            save('wallet_last_known_at',stamp)
            save('wallet_funding_state','POSITIVE_BALANCE_OBSERVED' if free>0 else 'ZERO_FREE_BALANCE_OBSERVED')
            if free>0 and conn.execute("SELECT 1 FROM sqlite_master WHERE name='flop_mail'").fetchone():
                mailkey='first-funded-wallet-'+hashlib.sha256((GENESIS+':'+address).encode()).hexdigest()[:24]
                if not conn.execute('SELECT 1 FROM flop_mail WHERE mail_key=?',(mailkey,)).fetchone():
                    enqueue(conn,mailkey,'[FLOP] 首次检测到钱包测试币余额',
                            '钱包：'+address+'\n实际可用余额：'+format(free,'f')+
                            ' Test FLOP\n已读链上余额；领取交易来源和最终确认需另行核验。尚不代表空投积分。')
        except (OSError,ValueError,TypeError,subprocess.SubprocessError):
            pass
    conn.commit()


def base_claim_key(address):
    return 'initial-faucet-'+hashlib.sha256((GENESIS+':'+address).encode()).hexdigest()[:24]

def active_claim_key(conn,address):
    base=base_claim_key(address)
    row=conn.execute("SELECT value FROM kv WHERE key='cycle_active_claim_key'").fetchone()
    if row:
        key=row[0]
        if key!=base and not re.fullmatch(re.escape(base)+r'-cycle-[1-9][0-9]{0,9}',key):
            raise ValueError('ACTIVE_CLAIM_KEY_WRONG_WALLET')
        return key
    return base

def receipt_update(conn,key,attempt):
    conn.execute('UPDATE kv SET value=? WHERE key=?',(json.dumps(attempt),key))
    for field,name in (('status','faucet_claim_status'),('reason','faucet_claim_reason'),('retry_at','faucet_claim_retry_at'),
                       ('receipt_status','faucet_receipt_status'),('receipt_checked_at','faucet_receipt_checked_at')):
        conn.execute('INSERT OR REPLACE INTO kv VALUES (?,?)',(name,str(attempt.get(field,'UNVERIFIED'))))
    conn.commit()
    return attempt


def poll_known_receipt(conn,key,grant,now,*,reader=None,clock=None):
    """One read-only official poll per due tick; known receipt never re-submits."""
    if not isinstance(grant,dict) or grant.get('status') in ('CHAIN_FINALIZED','REFUSED_NO_AUTO_RETRY') or grant.get('tx_hash') or grant.get('receipt_terminal_unpaid') is True:
        return grant
    try:
        token=faucet_receipt.load(IDENTITY.parent,key,grant.get('nonce'))
    except (OSError,ValueError,TypeError):
        return receipt_update(conn,key,{**grant,'status':'REFUSED_NO_AUTO_RETRY','reason':'RECEIPT_LOCAL_EVIDENCE_UNVERIFIED','receipt_status':'LOCAL_RECEIPT_REVIEW'})
    if token is None:
        if grant.get('receipt_status') in ('ASYNC_PENDING','RECEIPT_STATUS_UNVERIFIED'):
            return receipt_update(conn,key,{**grant,'status':'REFUSED_NO_AUTO_RETRY','reason':'RECEIPT_MISSING','receipt_status':'LOCAL_RECEIPT_REVIEW'})
        return grant
    if type(grant.get('retry_at')) is not int or now<grant['retry_at']:return grant
    try:
        http,body,header=(reader or faucet_receipt.read_status)(token)
        ended=max(now,clock()) if clock is not None else now
        event=faucet_receipt.classify(http,body,header,ended)
    except (OSError,ValueError,TypeError,AttributeError):
        ended=max(now,clock()) if clock is not None else now
        event={'receipt_status':'RECEIPT_STATUS_UNVERIFIED','retry_at':int(ended)+900}
    updated={**grant,**event,'receipt_checked_at':utc()}
    if event['receipt_status']=='ASYNC_TRANSFER_FAILED_REVIEW':
        updated.update(status='SAME_NONCE_RECONCILIATION_PENDING',reason='ASYNC_TRANSFER_FAILED_REVIEW',receipt_terminal_unpaid=True)
    elif event.get('tx_hash'):
        updated.update(status='CLI_FINALIZED_REPORTED' if event.get('reported_status')=='finalized' else 'SAME_NONCE_RECONCILIATION_PENDING',reason='KNOWN_TX_CHAIN_CHECK_PENDING')
    else:
        updated.update(status='SAME_NONCE_RECONCILIATION_PENDING',reason=event['receipt_status'])
    return receipt_update(conn,key,updated)


def _cli_0122_definitely_unpaid_busy(response, address, nonce):
    """0.12.2 omits queue/outcome from JSON; its local next field distinguishes them."""
    if (response.get('status')!=503 or response.get('reason')!='faucet_busy'
            or response.get('code')!='FAUCET_REFUSED' or response.get('network')!='testnet'
            or response.get('address')!=address or str(response.get('nonce'))!=nonce
            or response.get('faucet') not in ('https://faucet.flop.network','https://faucet.flop.network/')
            or any(response.get(k) for k in ('tx_hash','txHash','transactionHash','receipt'))
            or response.get('outcome') in ('unknown','accepted','included','finalized')):
        return False
    guidance=response.get('next')
    if not isinstance(guidance,str) or len(guidance)>360:return False
    match=re.fullmatch(r'nothing was paid; retry (?:later|in [0-9hmins ]+) with: '
                       r'flop --network testnet faucet request '+re.escape(address)+
                       r' --nonce ([0-9]{1,19}) \(same --signer or --keystore\)',guidance)
    return bool(match and int(match[1])>int(nonce))


def request_initial(conn, confirmed_genesis, *, cli_runner=subprocess.run, clock=time.time, recheck_reported=False, verified_refill=False):
    if confirmed_genesis!=GENESIS:
        return {'status':'BLOCKED_NETWORK_GENESIS_NOT_VERIFIED'}
    keyfile=IDENTITY.parent/'agent-key.json'
    pwfile=IDENTITY.parent/'agent-password'
    if any(not p.is_file() or p.stat().st_mode & 0o077 for p in (IDENTITY,keyfile,pwfile)):
        return {'status':'BLOCKED_AGENT_IDENTITY_NOT_READY'}
    try:
        obj=json.loads(IDENTITY.read_text())
        address=obj.get('address')
        if not isinstance(address,str) or not re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{42,55}',address):
            return {'status':'BLOCKED_AGENT_ADDRESS_INVALID'}
        if obj.get('purpose')!='FLOP_TESTNET_ONLY' or json.loads(keyfile.read_text()).get('address')!=address:
            return {'status':'BLOCKED_AGENT_IDENTITY_NOT_READY'}
        password=pwfile.read_text().strip()
        if not password:
            return {'status':'BLOCKED_AGENT_IDENTITY_NOT_READY'}
    except (OSError,ValueError,TypeError,AttributeError):
        return {'status':'BLOCKED_AGENT_IDENTITY_NOT_READY'}
    key=active_claim_key(conn,address)
    old=conn.execute('SELECT value FROM kv WHERE key=?',(key,)).fetchone()
    now=int(clock())
    terminal_receipt=False
    if old:
        attempt=json.loads(old[0])
        if not attempt.get('nonce'):
            return {'status':'BLOCKED_LEGACY_ATTEMPT'}
        # Known transaction: reconcile independently; never replay the request.
        if attempt.get('tx_hash') or attempt.get('status') in ('CHAIN_FINALIZED','REFUSED_NO_AUTO_RETRY') or (attempt.get('status')=='CLI_FINALIZED_REPORTED' and not recheck_reported):
            return {'status':attempt['status'],'receipt':attempt}
        # A private receipt may have been persisted just before a crash.
        # Never issue another signed request when it exists or is expected.
        try:token=faucet_receipt.load(IDENTITY.parent,key,attempt['nonce'])
        except (OSError,ValueError,TypeError):
            return receipt_update(conn,key,{**attempt,'status':'REFUSED_NO_AUTO_RETRY','reason':'RECEIPT_LOCAL_EVIDENCE_UNVERIFIED','receipt_status':'LOCAL_RECEIPT_REVIEW'})
        terminal_receipt=(token is not None and verified_refill
                          and attempt.get('receipt_terminal_unpaid') is True
                          and attempt.get('receipt_status')=='ASYNC_TRANSFER_FAILED_REVIEW'
                          and not attempt.get('tx_hash'))
        if not terminal_receipt and (token is not None or attempt.get('receipt_status') in ('ASYNC_PENDING','RECEIPT_STATUS_UNVERIFIED')):
            return {'status':'SAME_NONCE_RECONCILIATION_PENDING'}
        if now < attempt.get('retry_at',0):
            return {'status':'SAME_NONCE_BACKOFF'}
    else:
        attempt={'status':'OUTCOME_UNKNOWN_PRECOMMITTED','at':utc(),
                 'network':'testnet','genesis':confirmed_genesis,'address':address,
                 'nonce':str(int(clock()*1000))}
    spec=conn.execute("SELECT value FROM kv WHERE key='scored_runtime_effective_spec'").fetchone()
    current_runtime=spec is not None and spec[0] in ('1014057','1014058')
    cli=inference_cli() if current_runtime else claim_cli()
    if not cli:
        return {'status':'BLOCKED_CLI_NOT_INSTALLED'}
    try:
        version=cli_runner([cli,'--version'],capture_output=True,text=True,timeout=20,check=False)
        versions=({'0.13.0'} if spec[0]=='1014058' else {'0.12.2','0.13.0'}) if current_runtime else REVIEWED_CLI_VERSIONS | {'0.12.1'}
        if version.returncode or version.stdout.strip() not in versions:
            return {'status':'BLOCKED_CLI_VERSION_REVIEW_REQUIRED'}
    except (OSError,subprocess.TimeoutExpired):
        return {'status':'BLOCKED_CLI_VERSION_REVIEW_REQUIRED'}
    signer=conn.execute("SELECT value FROM kv WHERE key='faucet_signer'").fetchone()
    if signer and re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{42,55}',signer[0]):
        attempt.setdefault('faucet_signer',signer[0])
    count=int(attempt.get('attempt_count',0))+1
    # Definite unpaid refusal only; archive atomically with new precommit.
    prior_fields=attempt.get('last_response_fields',{})
    rotate=(version.stdout.strip() in ('0.10.5','0.11.0','0.11.1')
            and attempt.get('status')=='SAME_NONCE_RECONCILIATION_PENDING'
            and attempt.get('return_code')==1 and not attempt.get('tx_hash')
            and attempt.get('reason')=='faucet_busy' and terminal_busy(prior_fields)
            and isinstance(attempt.get('nonce'),str)
            and re.fullmatch(r'(0|[1-9][0-9]{0,18})',attempt['nonce']))
    rotate_current=(current_runtime and verified_refill
                    and attempt.get('status')=='SAME_NONCE_RECONCILIATION_PENDING'
                    and attempt.get('return_code')==1 and attempt.get('reason')=='faucet_busy'
                    and attempt.get('cli_definitely_unpaid_busy') is True
                    and not attempt.get('tx_hash') and not attempt.get('receipt_status'))
    # Explicit structured response from the documented async API, not an
    # ambiguous refusal or prior local eligibility guess.
    rotate_api=(current_runtime and verified_refill
                and attempt.get('status')=='SAME_NONCE_RECONCILIATION_PENDING'
                and attempt.get('api_terminal_unpaid') is True
                and not attempt.get('tx_hash') and not attempt.get('receipt_status'))
    if rotate or rotate_current or rotate_api or terminal_receipt:
        next_nonce=str(max(int(attempt['nonce'])+1,int(clock()*1000)))
        if len(next_nonce)>19:return {'status':'BLOCKED_NONCE_RANGE'}
        archive='faucet-terminal-'+hashlib.sha256((key+':'+attempt['nonce']).encode()).hexdigest()
        conn.execute('INSERT OR IGNORE INTO kv VALUES (?,?)',(archive,json.dumps(attempt)))
        attempt={'status':'OUTCOME_UNKNOWN_PRECOMMITTED','at':attempt['at'],
                 'network':'testnet','genesis':confirmed_genesis,'address':address,
                 'nonce':next_nonce,'previous_terminal_nonce':attempt['nonce'],
                 'faucet_signer':attempt.get('faucet_signer')}
    # A crash or timeout must never inherit terminal refusal evidence.
    for field in ('last_response_fields','reported_status','reason','return_code','cli_definitely_unpaid_busy','api_terminal_unpaid'):
        attempt.pop(field,None)
    attempt.update(status='OUTCOME_UNKNOWN_PRECOMMITTED',retry_at=now+retry_delay({},count),attempt_count=count,last_attempt_epoch=now)
    conn.execute('INSERT OR REPLACE INTO kv(key,value) VALUES (?,?)',(key,json.dumps(attempt)))
    conn.commit()
    env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR') if k in os.environ}
    env['FLOP_KEY_PASSWORD']=password
    try:
        # The embedded CLI collapses some failures to FAUCET_REFUSED and
        # consumes the private receipt while polling. Use the documented official
        # asynchronous endpoint with the reviewed SDK's exact signing message,
        # so a receipt is saved immediately and subsequent ticks only poll it.
        sdk_manifest=IDENTITY.parent/'runtime-1014058-sdk019'/'node_modules'/'@flop-labs'/'sdk'/'package.json'
        node=shutil.which('node')
        use_api=(current_runtime and spec[0]=='1014058' and node
                 and sdk_manifest.is_file()
                 and json.loads(sdk_manifest.read_text()).get('version')=='0.19.0')
        if use_api:
            argv=[node,str(Path(__file__).with_name('faucet_claim_sdk.cjs')),str(IDENTITY.parent),address,attempt['nonce']]
        else:
            argv=[cli,'--network','testnet','--keystore',str(keyfile),
                  '--password-env','FLOP_KEY_PASSWORD','faucet','request','--json','--nonce',attempt['nonce']]
        cp=cli_runner(argv,env=env,capture_output=True,text=True,timeout=150,check=False)
        attempt['return_code']=cp.returncode
        attempt['output_sha256']=hashlib.sha256(cp.stdout.encode()).hexdigest()
        attempt['stderr_sha256']=hashlib.sha256(cp.stderr.encode()).hexdigest()
        response={}
        for raw in (cp.stdout,cp.stderr):
            try:
                parsed=json.loads(raw)
                if isinstance(parsed,dict):
                    response=parsed
                    break
            except (ValueError,TypeError):
                pass
        # Only named response wrappers; never infer tx identity from random hex.
        for name in ('result','data','receipt','grant'):
            inner=response.get(name)
            if isinstance(inner,dict):
                response={**response,**inner}
        if (current_runtime and cp.returncode==1
                and _cli_0122_definitely_unpaid_busy(response,address,attempt['nonce'])):
            attempt['cli_definitely_unpaid_busy']=True
        if (use_api and response.get('outcome')=='refused'
                and not any(response.get(k) for k in ('receipt','tx_hash','txHash'))
                and ((response.get('status')==503 and response.get('reason')=='faucet_busy'
                      and response.get('queue') not in ('busy','pending'))
                     or (response.get('status')==502 and response.get('reason') in ('transfer_failed','transfer_preparation_failed')))):
            attempt['api_terminal_unpaid']=True
        reason=response.get('reason') or response.get('code')
        if isinstance(reason,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',reason):
            attempt['reason']=reason
        # Store only bounded non-secret structured response fields for future
        # classification. A busy reason alone never proves a terminal refusal.
        attempt['last_response_fields']={}
        if type(response.get('retryable')) is bool:
            attempt['last_response_fields']['retryable']=response['retryable']
        for field in ('status','outcome','reason','code','action','queue','retryAfterSeconds','retry_after_seconds','http_status','diagnostic'):
            value=response.get(field)
            if type(value) is int and 0<=value<=10**9 or isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',value):
                attempt['last_response_fields'][field]=value
        reported=response.get('status') or response.get('outcome')
        if isinstance(reported,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,80}',reported):
            attempt['reported_status']=reported
        tx=response.get('tx_hash') or response.get('txHash') or response.get('transactionHash')
        if isinstance(tx,str) and re.fullmatch(r'0x[0-9a-fA-F]{64}',tx):
            attempt['tx_hash']=tx
        elif tx:
            attempt['last_response_fields']['outcome']='unknown'
        for field in ('blockHash','block_hash','finalizedBlockHash'):
            value=response.get(field)
            if isinstance(value,str) and re.fullmatch(r'0x[0-9a-fA-F]{64}',value):
                attempt['block_hash']=value
                break
        for field in ('blockNumber','block_number','blockHeight','block_height'):
            value=response.get(field)
            if type(value) in (str,int) and re.fullmatch(r'[0-9]{1,12}',str(value)):
                attempt['block_number']=int(value)
                break
        if response.get('status')=='pending' and not attempt.get('tx_hash') and isinstance(response.get('receipt'),str):
            try:
                faucet_receipt.save(IDENTITY.parent,key,attempt['nonce'],response['receipt'])
                attempt.update(status='SAME_NONCE_RECONCILIATION_PENDING',receipt_status='ASYNC_PENDING',
                               reason='ASYNC_PENDING',retry_at=int(clock())+faucet_receipt.wait_seconds(response,None,int(clock())))
            except (OSError,ValueError,TypeError):
                attempt.update(status='REFUSED_NO_AUTO_RETRY',reason='RECEIPT_STORAGE_FAILED',receipt_status='LOCAL_RECEIPT_REVIEW')
        elif cp.returncode==0 and (response.get('finalized') is True or response.get('status')=='finalized' or response.get('transferStatus')=='finalized') and attempt.get('tx_hash'):
            attempt['status']='CLI_FINALIZED_REPORTED'
        elif response.get('action') in ('fix_request','report_to_operator') or response.get('status') in (403,'403'):
            attempt['status']='REFUSED_NO_AUTO_RETRY'
        else:
            attempt['status']='SAME_NONCE_RECONCILIATION_PENDING'
            attempt['retry_at']=int(clock())+retry_delay(response,count)
    except (OSError,subprocess.TimeoutExpired) as exc:
        attempt['status']='SAME_NONCE_RECONCILIATION_PENDING'
        attempt['reason']=type(exc).__name__
        attempt['retry_at']=int(clock())+retry_delay({},count)
    finally:
        env.pop('FLOP_KEY_PASSWORD',None)
        password=''
    conn.execute('UPDATE kv SET value=? WHERE key=?',(json.dumps(attempt),key))
    for field,name in (('status','faucet_claim_status'),('reason','faucet_claim_reason'),('retry_at','faucet_claim_retry_at'),('at','faucet_claim_at'),('nonce','faucet_claim_nonce'),('last_attempt_epoch','faucet_claim_last_attempt_epoch'),('attempt_count','faucet_claim_attempt_count'),('receipt_status','faucet_receipt_status'),('receipt_checked_at','faucet_receipt_checked_at')):
        conn.execute('INSERT OR REPLACE INTO kv VALUES (?,?)',(name,str(attempt.get(field,'UNVERIFIED'))))
    conn.commit()
    if attempt['status']=='CLI_FINALIZED_REPORTED' and not conn.execute('SELECT 1 FROM flop_mail WHERE mail_key=?',('faucet-finalized-'+hashlib.sha256(key.encode()).hexdigest()[:15],)).fetchone():
        enqueue(conn,'faucet-finalized-'+hashlib.sha256(key.encode()).hexdigest()[:15],
                '[FLOP] Testnet Faucet 返回 finalized',
                'CLI reported finalized; independent chain verification still required. '
                'Testnet grant is not voucher credit. Transaction: '+attempt['tx_hash'])
    elif attempt.get('tx_hash') and not conn.execute('SELECT 1 FROM flop_mail WHERE mail_key=?',('faucet-tx-'+hashlib.sha256(key.encode()).hexdigest()[:15],)).fetchone():
        enqueue(conn,'faucet-tx-'+hashlib.sha256(key.encode()).hexdigest()[:15],
                '[FLOP] Faucet 已返回交易｜等待最终核验',
                '交易哈希：'+attempt['tx_hash']+'\n尚未确认最终到账；不会另起 nonce。')
    return attempt
