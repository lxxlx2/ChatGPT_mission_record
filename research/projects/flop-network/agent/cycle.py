"""Existing tick's Testnet-only funding -> compute -> finalized spend -> rollover.
No new wallet, scheduler, Devnet or mainnet. Unknown results stop new payments.
Discovery schemas are conservative; missing fields never mean zero or ready.
"""
from __future__ import annotations
from decimal import Decimal, InvalidOperation
from datetime import datetime
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import secrets
from urllib.request import Request, urlopen
import subprocess
import time
from urllib.parse import urlparse
import faucet
from agent import utc
from mail import enqueue

GENESIS=faucet.GENESIS
EXPLORER='https://testnet.flopscan.io'
GUIDE='https://flop.network/llms.txt'
UNIT=10**18
# Conservative pilot ceiling; not a claim about official pricing or eligibility.
SESSION_CAP=Decimal('0.1')
FEE_RESERVE=Decimal('0.2')
HASH=re.compile(r'0x[0-9a-fA-F]{64}')
ADDRESS=re.compile(r'[1-9A-HJ-NP-Za-km-z]{42,55}')
COOLDOWN=86400
# The official 0.425 eligibility field has not been proven equivalent to
# our gross spent_raw. Preserve the reviewed conservative 0.5 gross target.
LOCAL_REFILL_SPEND_RAW=UNIT//2


def grant_amount_allowed(key,wallet,value):
    """Verification bound only, not a requested or promised grant amount."""
    if type(value) not in (str,int) or not re.fullmatch(r'[0-9]{1,40}',str(value)):
        return False
    amount=int(value)
    base=faucet.base_claim_key(wallet)
    if key==base:return amount in (UNIT,10*UNIT)
    if not re.fullmatch(re.escape(base)+r'-cycle-[1-9][0-9]{0,9}',key):return False
    return 10*UNIT<=amount<=1000*UNIT

def get(c,k,default=None):
    row=c.execute('SELECT value FROM kv WHERE key=?',(k,)).fetchone()
    return row[0] if row else default
def put(c,k,v):
    c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)',(k,str(v)))
    c.commit()
def emit(c,key,subject,body):
    if not c.execute('SELECT 1 FROM flop_mail WHERE mail_key=?',(key,)).fetchone():
        enqueue(c,key,subject,body)
def status(c,value):
    put(c,'cycle_status',value)
    put(c,'execution_mode',value)
    return value
def read_json(fetch,url):
    result=json.loads(fetch(url))
    if not isinstance(result,(dict,list)):raise ValueError('BAD_JSON')
    return result
def rows(obj):
    if isinstance(obj,list):return obj
    if isinstance(obj,dict) and isinstance(obj.get('data'),list):return obj['data']
    if isinstance(obj,dict) and isinstance(obj.get('models'),list):return obj['models']
    raise ValueError('UNKNOWN_LIST_SCHEMA')
def decimal(v):
    try:
        a=Decimal(str(v))
        if not a.is_finite() or a<0:raise ValueError('BAD_AMOUNT')
        return a
    except InvalidOperation as e:raise ValueError('BAD_AMOUNT') from e
def valid_hash(v):
    return isinstance(v,str) and HASH.fullmatch(v) is not None
def integer(v):
    if type(v) not in (int,str) or not re.fullmatch(r'[0-9]{1,16}',str(v)):return None
    return int(v)
def score_state(text,height):
    # No optimistic inference from the runtime number or vague roadmap.
    if re.search(r'no block or date is announced|no activation block|future upgrade|inference does not work yet',text,re.I):
        return 'UNSCORED_OR_NOT_ANNOUNCED'
    matches=re.findall(r'voucher earning (?:starts|started|begins|began) at (?:the )?(?:finalized )?block ([0-9,]+)',text,re.I)
    if len(set(matches))==1:
        block=int(matches[0].replace(',',''))
        return ('SCORED_AT_FINALIZED_BLOCK_' if height>=block else 'WAITING_ACTIVATION_BLOCK_')+str(block)
    return 'UNVERIFIED'

def claim_eligible(grant, settlement, at):
    if not grant or grant.get('status')!='CHAIN_FINALIZED' or not settlement:
        return False
    return (settlement.get('finalized') is True
            and settlement.get('genesis')==GENESIS and settlement.get('wallet')==grant.get('address')
            and settlement.get('grant_key')==grant.get('key')
            and integer(settlement.get('block_number')) is not None
            and integer(grant.get('block_number')) is not None
            and int(settlement['block_number'])>int(grant['block_number'])
            and valid_hash(settlement.get('tx_hash'))
            and decimal(settlement.get('spent_raw','0'))>=LOCAL_REFILL_SPEND_RAW
            and integer(grant.get('timestamp_ms')) is not None
            and at>=int(grant['timestamp_ms'])/1000+COOLDOWN)

def qualifying_grant_settlement(c, grant_key, grant, at):
    """Look beyond the first persisted attempt: later finalized settlements
    for the same grant can independently meet the reviewed spend threshold.
    Never combine ambiguous or subthreshold records to fabricate eligibility.
    """
    if not isinstance(grant,dict) or grant.get('genesis')!=GENESIS:return False
    wallet=grant.get('address')
    if not isinstance(wallet,str) or not ADDRESS.fullmatch(wallet):return False
    first='cycle-'+hashlib.sha256(grant_key.encode()).hexdigest()[:24]
    for aid,chain_tx,raw_record in c.execute(
            "SELECT attempt_id,chain_tx,cli_result FROM session_attempts WHERE chain_verified=1 AND wallet=? AND expected_genesis=? AND phase='DIRECT_CHAIN_VERIFIED'",
            (wallet,GENESIS)):
        try:
            rec=json.loads(raw_record or '{}')
            ev=rec.get('chain_evidence')
            if not isinstance(ev,dict):continue
            # Legacy first-record compatibility; every later scored row
            # must bind the exact recorded finalized transaction.
            if (chain_tx is not None or aid!=first) and chain_tx!=ev.get('tx_hash'):continue
            if aid!=first and (not aid.startswith('scored-') or not valid_hash(chain_tx)):continue
            if ev.get('miner_paid_raw') is not None and decimal(ev['miner_paid_raw'])<425*UNIT//1000:continue
            if claim_eligible({**grant,'key':grant_key},ev,at):return True
        except (ValueError,TypeError,KeyError,AttributeError):continue
    return False


def chain_check(kind, data, *, runner=subprocess.run):
    cli=faucet.inference_cli();node=shutil.which('node')
    if not cli or not node:return {'ok':False,'code':'CHAIN_TOOL_MISSING'}
    try:
        cp=runner([node,str(Path(__file__).with_name('chain_verify.cjs'))],
            input=json.dumps({'kind':kind,'genesis':GENESIS,'cli':cli,**data}),capture_output=True,text=True,timeout=50,check=False)
        # polkadot/api may print diagnostics before its single JSON result.
        for line in reversed(cp.stdout.splitlines()):
            try:
                obj=json.loads(line)
                if isinstance(obj,dict) and 'ok' in obj:
                    return obj if cp.returncode==0 and obj['ok'] is True else {'ok':False,'code':obj.get('code','CHAIN_ADAPTER_UNAVAILABLE')}
            except ValueError:pass
    except (OSError,subprocess.SubprocessError,ValueError):pass
    return {'ok':False,'code':'CHAIN_ADAPTER_UNAVAILABLE'}

def locate(fetch,tx,record):
    if not valid_hash(tx):return None
    hint=integer(record.get('block_number'))
    h=record.get('block_hash')
    if hint is not None:
        return {'block_number':hint,**({'block_hash':h} if valid_hash(h) else {})}
    if valid_hash(h):return {'block_hash':h}
    try:
        obj=read_json(fetch,EXPLORER+'/api/transactions/'+tx)
        if isinstance(obj,dict) and isinstance(obj.get('data'),dict):obj=obj['data']
        if not isinstance(obj,dict):return None
        for k in ('blockNumber','block_number','blockHeight','block_height'):
            n=integer(obj.get(k))
            if n is not None:
                h=obj.get('blockHash') or obj.get('block_hash')
                return {'block_number':n,**({'block_hash':h} if valid_hash(h) else {})}
        block=obj.get('block')
        if isinstance(block,dict):
            n=integer(block.get('number') or block.get('height'))
            h=block.get('hash')
            if n is not None:return {'block_number':n,**({'block_hash':h} if valid_hash(h) else {})}
    except (OSError,ValueError,TypeError,AttributeError):pass
    return None

def public_https(url):
    if not isinstance(url,str):return False
    try:
        p=urlparse(url)
        if p.scheme!='https' or not p.hostname or p.username or p.password or p.query or p.fragment or p.port not in (443,None):
            return False
        if p.hostname.endswith('.local') or 'devnet' in p.hostname.lower():return False
        ips={x[4][0] for x in socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)}
        return bool(ips) and all(ipaddress.ip_address(x).is_global for x in ips)
    except (OSError,ValueError):return False

def candidates(offers, models, height, wallet, free, *, endpoint_ok=public_https):
    """Only independently advertised verified venue + matching registry identity.
    Explicit raw or FLOP price units required; ambiguous minEscrow is rejected.
    """
    model_map={}
    for m in models:
        if not isinstance(m,dict):continue
        h=m.get('modelHash') or m.get('hash')
        slug=m.get('canonical_slug') or m.get('canonicalSlug') or m.get('slug')
        if valid_hash(h) and isinstance(slug,str) and re.fullmatch(r'[A-Za-z0-9._/-]{5,125}',slug):
            model_map.setdefault(h.lower(),set()).add(slug)
    result=[]
    for offer in offers:
        if not isinstance(offer,dict) or offer.get('venueVerified') is not True:continue
        venue=offer.get('venue')
        endpoint=venue if isinstance(venue,str) else (venue.get('endpoint') or venue.get('url') if isinstance(venue,dict) else None)
        miner=offer.get('miner') or offer.get('minerAddress')
        h=offer.get('modelHash')
        expiry=integer(offer.get('expiryBlock') or offer.get('expiry'))
        if not isinstance(miner,str) or not ADDRESS.fullmatch(miner) or miner==wallet or not valid_hash(h) or expiry is None or expiry<=height+30:continue
        slugs=model_map.get(h.lower(),set())
        if len(slugs)!=1 or not endpoint_ok(endpoint):continue
        try:
            if 'minEscrowRaw' in offer: price=decimal(offer['minEscrowRaw'])/UNIT
            elif 'minEscrowPlancks' in offer:price=decimal(offer['minEscrowPlancks'])/UNIT
            elif 'minEscrowFlop' in offer:price=decimal(offer['minEscrowFlop'])
            else:continue
            # First and recurring trials capped at 0.1 test FLOP, with reserve
            # for fees. Never increase escrow merely to spend faucet tokens.
            if price<=0 or price>SESSION_CAP or free<price+FEE_RESERVE:continue
            if price*UNIT!=(price*UNIT).to_integral_value():continue
        except ValueError:continue
        result.append({'miner':miner,'model':next(iter(slugs)),'endpoint':endpoint,
                       'max_flop':format(price,'f'),'expiry':expiry})
    return sorted(result,key=lambda x:(Decimal(x['max_flop']),-x['expiry'],x['miner']))

def discovery(c,fetch,height,wallet,free,*,runner=subprocess.run):
    put(c,'discovery_status','UNVERIFIED')
    put(c,'offer_count','UNVERIFIED');put(c,'eligible_offer_count','UNVERIFIED')
    try:
        offers=rows(read_json(fetch,EXPLORER+'/api/session-offers?limit=100'))
        put(c,'offer_count',len(offers))
        if not offers:
            put(c,'eligible_offer_count',0);put(c,'discovery_status','NO_LISTED_OFFERS')
            return []
        cli=faucet.inference_cli()
        if not cli:raise ValueError('NO_CLI')
        cp=runner([cli,'--network','testnet','model','list','--json'],capture_output=True,text=True,timeout=35,check=False)
        if cp.returncode:raise ValueError('MODEL_LIST_FAILED')
        models=rows(json.loads(cp.stdout))
        result=candidates(offers,models,height,wallet,free)
        put(c,'eligible_offer_count',len(result));put(c,'discovery_status','CANDIDATES_FOUND' if result else 'NO_VERIFIED_AFFORDABLE_VENUE')
        return result
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):
        put(c,'discovery_status','DISCOVERY_INTERFACE_UNVERIFIED')
        return []

def stage_manual(c,wallet,receipt,opened_height,endpoint,model,escrow):
    """Stage a single existing receipt for independent verification; never signs."""
    key=faucet.active_claim_key(c,wallet)
    grant=json.loads(get(c,key,'null'))
    if not grant or grant.get('status')!='CHAIN_FINALIZED' or grant.get('address')!=wallet or grant.get('genesis')!=GENESIS:
        raise ValueError('NO_VERIFIED_ACTIVE_GRANT')
    if integer(opened_height) is None or int(opened_height)<=int(grant['block_number']):
        raise ValueError('SESSION_BEFORE_GRANT')
    miner=receipt.get('miner');channel=receipt.get('channel');tx=receipt.get('settle_tx')
    amount=decimal(escrow)
    if not isinstance(miner,str) or not ADDRESS.fullmatch(miner) or miner==wallet or not valid_hash(channel) or not valid_hash(tx) or receipt.get('cooperative') is not True or not integer(receipt.get('verified_turns')) or amount<=0 or amount>SESSION_CAP or amount*UNIT!=(amount*UNIT).to_integral_value():
        raise ValueError('BAD_MANUAL_RECEIPT')
    if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9._/-]{5,125}',model) or not isinstance(endpoint,str) or not endpoint.startswith('https://'):
        raise ValueError('BAD_DIRECT_ROUTE')
    aid='cycle-'+hashlib.sha256(key.encode()).hexdigest()[:24]
    for row in c.execute('SELECT attempt_id,cli_result,chain_tx FROM session_attempts'):
        old=json.loads(row['cli_result'] or '{}')
        if row['attempt_id']==aid:
            if old.get('tx_hash')==tx and old.get('channel')==channel:return 'ALREADY_STAGED'
            raise ValueError('ACTIVE_GRANT_SESSION_ALREADY_EXISTS')
        if row['chain_tx']==tx or old.get('tx_hash')==tx:raise ValueError('RECEIPT_ALREADY_ATTRIBUTED')
    rec={'grant_key':key,'start_height':int(opened_height),'channel':channel,'tx_hash':tx,'manual_import':True,'route':{'endpoint':endpoint,'model':model},'return_code':0}
    c.execute("""INSERT INTO session_attempts
      (attempt_id,phase,started_utc,ended_utc,wallet,expected_genesis,miner,max_flop,cli_result)
      VALUES (?,?,?,?,?,?,?,?,?)""",(aid,'CLI_RESULT_NEEDS_CHAIN_FINALITY',utc(),utc(),wallet,GENESIS,miner,format(amount,'f'),json.dumps(rec)))
    c.commit()
    return status(c,'WAITING_FOR_FINALIZED_SETTLEMENT')

def known_direct(c,wallet,free,*,opener=urlopen,endpoint_ok=public_https):
    """Only reuse an operator-opted-in endpoint with our own verified settlement.
    Public proof fields are compared against on-chain identity; the official CLI
    verifies receipts and the finalized channel key. No bearer or new wallet.
    """
    if free<Decimal('0.005')+FEE_RESERVE:return []
    for row in c.execute("SELECT miner,cli_result FROM session_attempts WHERE chain_verified=1 AND wallet=? ORDER BY ended_utc DESC",(wallet,)):
        try:
            rec=json.loads(row['cli_result'] or '{}')
            if rec.get('manual_import') is not True:continue
            ev=rec['chain_evidence'];route=rec['route'];endpoint=route['endpoint'];model=route['model']
            if ev.get('finalized') is not True or ev.get('genesis')!=GENESIS or ev.get('wallet')!=wallet or ev.get('miner')!=row['miner'] or row['miner']==wallet or not endpoint_ok(endpoint):continue
            url=endpoint.rstrip('/')+'/session/info-proof'
            req=Request(url,data=json.dumps({'challenge':secrets.token_hex(32)}).encode(),headers={'Content-Type':'application/json'},method='POST')
            with opener(req,timeout=12) as response:
                if response.geturl()!=url:continue
                proof=json.loads(response.read(65537))
            m=proof['model_identity']
            clean=lambda v:str(v).lower().removeprefix('0x')
            if proof.get('ready') is not True or clean(proof.get('genesis_hash'))!=clean(GENESIS) or clean(proof.get('account_id'))!=clean(ev['miner_account_hex']) or clean(proof.get('enclave_key'))!=clean(ev['enclave_key']) or clean(m.get('model_hash'))!=clean(ev['model_hash']) or m.get('requested_slug')!=model or not re.fullmatch(r'(?:0x)?[0-9a-fA-F]{128}',str(proof.get('signature',''))):continue
            return [{'miner':row['miner'],'model':model,'endpoint':endpoint,'max_flop':'0.005','via':'force'}]
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
    return []

def submit(c,key,grant,candidate,height,*,runner=subprocess.run):
    cli=shutil.which('flop')
    if not cli:return status(c,'CLI_UNAVAILABLE')
    # Existing encrypted identity only; no new keystore and no secrets on CLI args.
    ident=faucet.IDENTITY; keyfile=ident.parent/'agent-key.json';pwfile=ident.parent/'agent-password'
    try:
        if any(not p.is_file() or p.stat().st_mode & 0o077 for p in (ident,keyfile,pwfile)):raise ValueError()
        obj=json.loads(ident.read_text());wallet=obj['address']
        if obj.get('purpose')!='FLOP_TESTNET_ONLY' or wallet!=grant['address'] or json.loads(keyfile.read_text()).get('address')!=wallet:raise ValueError()
        password=pwfile.read_text().strip()
        if not password:raise ValueError()
        version=runner([cli,'--version'],capture_output=True,text=True,timeout=20,check=False)
        if version.returncode or version.stdout.strip()!='0.10.3':return status(c,'CLI_VERSION_REVIEW_REQUIRED')
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        return status(c,'IDENTITY_OR_CLI_UNVERIFIED')
    aid='cycle-'+hashlib.sha256(key.encode()).hexdigest()[:24]
    rec={'grant_key':key,'start_height':height,'route':{'endpoint':candidate['endpoint'],'model':candidate['model']}}
    c.execute("""INSERT INTO session_attempts
      (attempt_id,phase,started_utc,wallet,expected_genesis,miner,max_flop,cli_result)
      VALUES (?,?,?,?,?,?,?,?)""",(aid,'RESERVED_UNKNOWN_MAY_SUBMIT',utc(),wallet,GENESIS,candidate['miner'],candidate['max_flop'],json.dumps(rec)))
    c.commit()
    status(c,'TESTNET_SESSION_SUBMITTING')
    env=dict(os.environ,FLOP_KEY_PASSWORD=password,FLOP_INDEXER_URL=EXPLORER)
    try:
        cp=runner([cli,'--network','testnet','--keystore',str(keyfile),'--password-env','FLOP_KEY_PASSWORD',
          'session','run','--miner',candidate['miner'],'--model',candidate['model'],'--prompt',
          'Give one short explanation of why finalized inference settlement matters.',
          '--max-flop',candidate['max_flop'],'--via',candidate.get('via','offer'),'--max-duration','1200','--max-tokens','32','--endpoint',candidate['endpoint'],'--json'],
          env=env,capture_output=True,text=True,timeout=2100,check=False)
        rec['return_code']=cp.returncode
        rec['stdout_sha256']=hashlib.sha256(cp.stdout.encode()).hexdigest()
        rec['stderr_sha256']=hashlib.sha256(cp.stderr.encode()).hexdigest()
        obj={}
        for raw in (cp.stdout,cp.stderr):
            try:
                x=json.loads(raw)
                if isinstance(x,dict):obj=x;break
            except ValueError:pass
        for k in ('result','data'):
            if isinstance(obj.get(k),dict):obj={**obj,**obj[k]}
        settle=obj.get('settlement') if isinstance(obj.get('settlement'),dict) else {}
        channel=obj.get('channelId') or obj.get('channel_id') or obj.get('channel')
        if isinstance(channel,dict):channel=channel.get('id') or channel.get('channelId')
        tx=obj.get('settle_tx') or obj.get('settlementTx') or obj.get('settlement_tx') or obj.get('settlementTxHash') or settle.get('txHash') or settle.get('tx_hash')
        if isinstance(tx,dict):tx=tx.get('hash') or tx.get('txHash')
        if valid_hash(channel):rec['channel']=channel
        if valid_hash(tx):rec['tx_hash']=tx
        for v in (settle.get('blockNumber'),obj.get('settlementBlockNumber')):
            n=integer(v)
            if n is not None:rec['block_number']=n;break
        phase='CLI_RESULT_NEEDS_CHAIN_FINALITY' if rec.get('channel') and rec.get('tx_hash') else 'UNKNOWN_MAY_HAVE_SUBMITTED'
    except (OSError,subprocess.SubprocessError) as e:
        phase='UNKNOWN_MAY_HAVE_SUBMITTED';rec['error']=type(e).__name__
    finally:
        env.pop('FLOP_KEY_PASSWORD',None);password=''
    c.execute('UPDATE session_attempts SET phase=?,ended_utc=?,cli_result=?,last_error=? WHERE attempt_id=?',
              (phase,utc(),json.dumps(rec),None if phase=='CLI_RESULT_NEEDS_CHAIN_FINALITY' else 'RECONCILIATION_REQUIRED',aid))
    c.commit()
    return status(c,'WAITING_FOR_FINALIZED_SETTLEMENT')

def run_tick(c,fetch,*,clock=time.time,verifier=chain_check,runner=subprocess.run):
    """Run from the existing locked runtime tick only."""
    put(c,'faucet_claim_gate','CHECKING')
    put(c,'faucet_refill_eligible','false')
    put(c,'faucet_gate_detail','CHECKING')
    put(c,'faucet_refill_due_epoch','UNVERIFIED')
    # Recover historical finalized grant/spend eligibility for diagnostics only,
    # even if this tick cannot establish live finality. Never submit from cache.
    wallet=get(c,'wallet_address')
    if isinstance(wallet,str) and ADDRESS.fullmatch(wallet):
        key=faucet.active_claim_key(c,wallet)
        grant_raw=get(c,key)
        grant=json.loads(grant_raw) if grant_raw else None
        if grant and grant.get('status')=='CHAIN_FINALIZED' and grant.get('address')==wallet and grant.get('genesis')==GENESIS and integer(grant.get('timestamp_ms')) is not None:
            put(c,'faucet_refill_due_epoch',int(grant['timestamp_ms'])//1000+COOLDOWN)
            if qualifying_grant_settlement(c,key,grant,clock()):
                put(c,'faucet_refill_eligible','true')
    # Match the network observer's accepted official active profile states.
    # Keep the independent Genesis pin and explicit CLI match mandatory.
    profile=get(c,'profile_status','UNVERIFIED')
    failures=[]
    if get(c,'rpc_reachable')!='true':failures.append('RPC_NOT_REACHABLE')
    if get(c,'observed_genesis')!=GENESIS:failures.append('OBSERVED_GENESIS_NOT_PINNED')
    if get(c,'rpc_genesis_matches_expected')!='true':failures.append('CLI_GENESIS_MATCH_NOT_TRUE')
    if profile not in ('live','active','launched'):failures.append('PROFILE_NOT_ACTIVE')
    if failures:
        put(c,'faucet_claim_gate','BLOCKED_OR_BACKOFF')
        put(c,'faucet_gate_detail',' / '.join(failures))
        return status(c,'WAITING_PINNED_TESTNET')
    # Read a separate finalized head even during faucet downtime.
    height=integer(get(c,'finalized_height'))
    if not height:
        put(c,'faucet_claim_gate','BLOCKED_OR_BACKOFF')
        put(c,'faucet_gate_detail','CHAIN_FINALITY_UNVERIFIED')
        return status(c,'WAITING_CHAIN_FINALITY')
    try:
        guide=fetch(GUIDE)
        scoring=score_state(guide,height)
    except (OSError,ValueError,TypeError):scoring='UNVERIFIED'
    old_score=get(c,'cycle_scoring','UNVERIFIED')
    put(c,'cycle_scoring',scoring)
    if scoring.startswith('SCORED_AT_FINALIZED_BLOCK_') and scoring!=old_score:
        emit(c,'scoring-'+scoring,'[FLOP] 官方计分区块已达到',scoring+'；有效积分仍须独立核验。')
    wallet=get(c,'wallet_address')
    if not isinstance(wallet,str) or not ADDRESS.fullmatch(wallet):return status(c,'WAITING_EXISTING_WALLET')
    key=faucet.active_claim_key(c,wallet)
    grant_raw=get(c,key)
    grant=json.loads(grant_raw) if grant_raw else None
    if grant and grant.get('address')==wallet and grant.get('genesis')==GENESIS and grant.get('nonce'):
        grant=faucet.poll_known_receipt(c,key,grant,clock(),clock=clock)
    ready=(get(c,'faucet_ready')=='true' and get(c,'faucet_matches_rpc')=='true'
           and get(c,'faucet_policy_supported')=='true'
           and get(c,'faucet_lane_status')=='open' and get(c,'faucet_claim_path')=='/v1/testnet/agent-claims'
           and get(c,'faucet_rollover_requires_spend')=='true'
           and ADDRESS.fullmatch(get(c,'faucet_signer','')) is not None
           and (get(c,'faucet_grant_flop')=='10' or get(c,'faucet_refill_flop')=='10') and integer(get(c,'faucet_daily_remaining_flop')) is not None
           and int(get(c,'faucet_daily_remaining_flop'))>=10)
    # Scored wallets must never silently fall through to the retired pilot.
    # CLI status can have a valid genesis/finality but omit the runtime version.
    # Independently prove both live and finalized spec on the pinned official
    # RPC before restoring the reviewed runtime gate. SDK 0.15.0 and CLI
    # 0.11.0 explicitly admit 1014047; SDK 0.16.0/CLI 0.11.1 admit
    # 1014049 (Dec 7); CLI 0.12.2/SDK 0.17.2 admit 1014057 (Dec 16).
    raw_spec=get(c,'rpc_spec_version','UNVERIFIED')
    put(c,'scored_runtime_cli_spec',raw_spec)
    put(c,'scored_runtime_source','CLI')
    put(c,'scored_runtime_finalized_spec','UNVERIFIED')
    put(c,'scored_runtime_live_spec','UNVERIFIED')
    put(c,'scored_runtime_effective_spec','UNVERIFIED')
    scored_mode=raw_spec=='1014042'
    if scored_mode:put(c,'scored_runtime_effective_spec',raw_spec)
    if not scored_mode and get(c,'scored_enabled')=='true':
        ev=verifier('finality',{})
        if isinstance(ev,dict) and ev.get('ok') is True and ev.get('genesis')==GENESIS and ev.get('finalized') is True and valid_hash(ev.get('hash')) and type(ev.get('height')) is int and ev['height']>=height:
            put(c,'scored_runtime_source','PINNED_FINALIZED_RPC')
            put(c,'scored_runtime_finalized_spec',ev.get('spec_version','UNVERIFIED'))
            put(c,'scored_runtime_live_spec',ev.get('live_spec_version','UNVERIFIED'))
            if (ev.get('spec_version') in (1014042,1014047,1014049,1014057,1014058)
                    and ev.get('live_spec_version')==ev.get('spec_version')
                    and (raw_spec in ('UNVERIFIED','null','None','') or raw_spec==str(ev['spec_version']))):
                put(c,'scored_runtime_effective_spec',ev['spec_version'])
                put(c,'finalized_head',ev['hash'].lower())
                put(c,'finalized_height',ev['height'])
                scored_mode=True
        if not scored_mode:
            put(c,'faucet_claim_gate','BLOCKED_OR_BACKOFF')
            put(c,'faucet_gate_detail','SCORED_RUNTIME_REVIEW_REQUIRED')
            put(c,'scored_status','SCORED_RUNTIME_REVIEW_REQUIRED')
            return status(c,'SCORED_RUNTIME_REVIEW_REQUIRED')
    if scored_mode:
        ready=ready and get(c,'faucet_indexer_ready')=='true' and get(c,'faucet_signing_held')=='false'
        from scored import run_scored
        from liquidity import claim_priority, busy_refill_yield
        def verified_eligibility(grant_key,record):
            if not record or record.get('address')!=wallet or record.get('genesis')!=GENESIS:
                return False
            return qualifying_grant_settlement(c,grant_key,record,clock())
        eligible=verified_eligibility(key,grant) if grant and grant.get('status')=='CHAIN_FINALIZED' else False
        if grant and grant.get('status')=='CHAIN_FINALIZED' and integer(grant.get('timestamp_ms')) is not None:
            put(c,'faucet_refill_due_epoch',int(grant['timestamp_ms'])//1000+COOLDOWN)
        # A newly allocated refill key has no nonce yet. Re-prove the previous
        # finalized grant, qualifying spend and 24h interval before using a
        # degraded aggregate exception. Never enable an initial wallet grant.
        fresh_refill=False
        pending_refill=False
        number=integer(get(c,'cycle_number','0'))
        base=faucet.base_claim_key(wallet)
        # Re-prove pending rollover eligibility for status only; it does not
        # prevent affordable inference during a legitimate retry backoff.
        pending_intent=(isinstance(grant,dict)
                        and grant.get('status') in ('SAME_NONCE_RECONCILIATION_PENDING','OUTCOME_UNKNOWN_PRECOMMITTED')
                        and grant.get('address')==wallet and grant.get('genesis')==GENESIS
                        and isinstance(grant.get('nonce'),str)
                        and re.fullmatch(r'(0|[1-9][0-9]{0,18})',grant['nonce']) is not None)
        if (grant is None or pending_intent) and number and key==base+'-cycle-'+str(number):
            previous=base if number==1 else base+'-cycle-'+str(number-1)
            raw_previous=get(c,previous)
            if raw_previous:
                previous_eligible=verified_eligibility(previous,json.loads(raw_previous))
                fresh_refill=bool(grant is None and previous_eligible)
                pending_refill=bool(pending_intent and previous_eligible)
        put(c,'faucet_refill_eligible',str(eligible or fresh_refill or pending_refill).lower())
        # Aggregate degraded funding can include unrelated sponsor saturation.
        # Keep the ordinary gate and reserve policy intact; only an existing
        # due unknown nonce may use fresh lane-specific recovery evidence.
        pool=get(c,'faucet_refill_pool_schema')
        remaining=integer(get(c,'faucet_refill_pool_remaining'))
        refill_pool_ok=pool!='SPLIT' or (remaining is not None and remaining>=10)
        if not refill_pool_ok:ready=False
        # An independent live pinned RPC observation does not prove the
        # Faucet is ready. Require fresh direct official service evidence for
        # an existing refill/nonce, and do not override an explicit mismatch.
        independent=get(c,'rpc_identity_source')=='PINNED_FINALIZED_RPC'
        if independent:ready=False
        aggregate_ready=ready
        lane_report={}
        lane_candidate=refill_pool_ok and not ready and (
                        (get(c,'faucet_ready')=='false' and get(c,'faucet_matches_rpc')=='true')
                        or (independent and get(c,'cli_faucet_matches_rpc') in ('true','null'))) and (
                        get(c,'faucet_indexer_ready')=='true' and get(c,'faucet_signing_held')=='false')
        # The independent lane requires a prior finalized grant; never use
        # this recovery path to initialize another wallet.
        if independent:
            prefix=faucet.base_claim_key(wallet)
            prior_finalized=False
            for gk,gv in c.execute("SELECT key,value FROM kv WHERE key LIKE ?",(prefix+'%',)):
                if gk==key or not (gk==prefix or re.fullmatch(re.escape(prefix)+r'-cycle-[1-9][0-9]{0,9}',gk)):continue
                try:
                    prev=json.loads(gv)
                    if verified_eligibility(gk,prev):prior_finalized=True;break
                except (ValueError,TypeError,KeyError,AttributeError):continue
            if not (eligible or fresh_refill or prior_finalized):lane_candidate=False
        kwargs={'report':lane_report,'allow_healthy':True} if independent else {'report':lane_report}
        recovery_ready=bool(lane_candidate and faucet.pending_agent_retry_ready(
            fetch,grant,wallet,clock(),verified_refill=pending_refill,**kwargs))
        eligible_lane_ready=bool(lane_candidate and not recovery_ready and (eligible or fresh_refill)
                                 and faucet.degraded_agent_lane_ready(fetch,clock(),**kwargs))
        ready=bool(ready or recovery_ready or eligible_lane_ready)
        put(c,'faucet_claim_gate','AGGREGATE_READY' if aggregate_ready else
            'EXISTING_NONCE_LANE_READY' if recovery_ready else
            'VERIFIED_REFILL_LANE_READY' if eligible_lane_ready else 'BLOCKED_OR_BACKOFF')
        detail=('AGGREGATE_READY' if aggregate_ready else
                'REFILL_POOL_INSUFFICIENT_OR_UNVERIFIED' if not refill_pool_ok else
                'INDEXER_NOT_READY' if get(c,'faucet_indexer_ready')!='true' else
                'SIGNING_HELD_OR_UNVERIFIED' if get(c,'faucet_signing_held')!='false' else
                lane_report.get('reason') or ('COOLDOWN_OR_SPEND_NOT_VERIFIED' if grant and grant.get('status')=='CHAIN_FINALIZED' and not eligible else
                'CRITICAL_GATE_OR_BACKOFF'))
        put(c,'faucet_gate_detail',detail)
        priority=claim_priority(grant,ready,eligible,clock())
        if priority and pending_refill and get(c,'scored_runtime_effective_spec')=='1014058':
            try:
                free=decimal(get(c,'wallet_free_flop','UNVERIFIED'))*UNIT
                w=json.loads(get(c,'scored_fee_window_report','{}'))
                fee=int(w['fee_lower_bound_raw'])
                fresh=datetime.fromisoformat(w['observed_at'].replace('Z','+00:00'))
                if (w.get('runtime')==1014058 and fresh.tzinfo is not None and 0<=clock()-fresh.timestamp()<=1800
                        and free==free.to_integral_value()
                        and busy_refill_yield(grant,clock(),get(c,'faucet_busy_compute_yielded_attempt'),int(free),fee)):
                    put(c,'faucet_busy_compute_yielded_attempt',grant['last_attempt_epoch'])
                    priority=False
            except (ValueError,TypeError,KeyError,AttributeError):pass
        result=run_scored(c,wallet,allow_new=not priority,faucet_ready=aggregate_ready)
        if result is not None:return status(c,result)
        # Preserve the retry deadline without changing the status or sending
        # another request if no affordable inference was started.
        if pending_refill and not grant.get('tx_hash') and type(grant.get('retry_at')) is int and clock()<grant['retry_at']:
            return status(c,'WAITING_GRANT_FINALITY')
    def submit_ready_claim():
        outcome=faucet.request_initial(c,GENESIS,cli_runner=runner,clock=clock,recheck_reported=True,
                                       verified_refill=bool(scored_mode and pending_refill))
        put(c,'faucet_claim_status',outcome.get('status','UNVERIFIED'))
        if outcome.get('status') in ('BLOCKED_AGENT_IDENTITY_NOT_READY','BLOCKED_CLI_VERSION_REVIEW_REQUIRED','BLOCKED_LEGACY_ATTEMPT','REFUSED_NO_AUTO_RETRY'):
            return status(c,outcome['status'])
        return status(c,'WAITING_GRANT_FINALITY')

    # A grant's balance is not a receipt. Recheck the same nonce on the existing
    # ledger until a transaction can be independently verified.
    if not grant or grant.get('status')!='CHAIN_FINALIZED':
        if grant and valid_hash(grant.get('tx_hash')):
            if grant.get('address')!=wallet or grant.get('genesis')!=GENESIS:
                return status(c,'GRANT_WALLET_OR_GENESIS_MISMATCH')
            # A finalized receipt cannot count again under a different grant key.
            for other_key,raw_record in c.execute('SELECT key,value FROM kv WHERE key LIKE ?',(faucet.base_claim_key(wallet)+'%',)):
                if other_key==key:continue
                other=json.loads(raw_record)
                if other.get('status')=='CHAIN_FINALIZED' and str(other.get('tx_hash','')).lower()==grant['tx_hash'].lower():
                    return status(c,'GRANT_RECEIPT_ALREADY_ATTRIBUTED')
            signer=grant.get('faucet_signer') or get(c,'faucet_signer')
            loc=locate(fetch,grant['tx_hash'],grant)
            if not loc:
                try:
                    stamp=datetime.fromisoformat(grant['at'].replace('Z','+00:00'))
                    if stamp.tzinfo is None:raise ValueError('NAIVE_GRANT_TIME')
                    search={'tx_hash':grant['tx_hash'],'request_ms':int(stamp.timestamp()*1000)}
                    cursor=integer(grant.get('search_next_height'))
                    if cursor is not None:search['cursor']=cursor
                    found=verifier('locate_grant',search)
                    if found.get('ok') and found.get('genesis')==GENESIS:
                        if found.get('found') is True and integer(found.get('block_number')) is not None and valid_hash(found.get('block_hash')):
                            loc={'block_number':int(found['block_number']),'block_hash':found['block_hash']}
                            grant.update(loc)
                            put(c,key,json.dumps(grant))
                        elif found.get('found') is False and integer(found.get('next_height')) is not None:
                            grant['search_next_height']=int(found['next_height'])
                            put(c,key,json.dumps(grant))
                            put(c,'cycle_verify_reason','LOCATING_GRANT_FINALIZED_BLOCK')
                    else:
                        put(c,'cycle_verify_reason',found.get('code','GRANT_BLOCK_LOCATION_UNVERIFIED'))
                except (ValueError,TypeError,KeyError,AttributeError):
                    put(c,'cycle_verify_reason','GRANT_BLOCK_LOCATION_UNVERIFIED')
            if loc and isinstance(signer,str) and ADDRESS.fullmatch(signer):
                # Read the actual unique attributed transfer at finality.
                ev=verifier('grant',{'tx_hash':grant['tx_hash'],'wallet':wallet,'signer':signer,'observe_amount':True,**loc})
                if ev.get('ok') and ev.get('finalized') is True and ev.get('wallet')==wallet and ev.get('signer')==signer and ev.get('genesis')==GENESIS and grant_amount_allowed(key,wallet,ev.get('amount_raw')) and ev.get('tx_hash')==grant['tx_hash'].lower() and integer(ev.get('timestamp_ms')) is not None:
                    grant.update(ev,status='CHAIN_FINALIZED',key=key)
                    if 'reason' in grant:grant['previous_reason']=grant.pop('reason')
                    put(c,key,json.dumps(grant));put(c,'faucet_claim_status','CHAIN_FINALIZED')
                    put(c,'faucet_claim_reason','NONE')
                    emit(c,'grant-chain-'+hashlib.sha256(key.encode()).hexdigest()[:24],
                         '[FLOP] 测试币领取已链上最终确认','到账 '+format(Decimal(grant['amount_raw'])/UNIT,'f')+' Test FLOP\n钱包：'+wallet+'\n交易：'+grant['tx_hash']+'\n不代表空投积分。')
                    return status(c,'GRANT_FINALIZED_READY_FOR_DISCOVERY')
                put(c,'cycle_verify_reason',ev.get('code','GRANT_EVIDENCE_MISMATCH'))
        if grant and valid_hash(grant.get('tx_hash')):
            put(c,'faucet_claim_status',grant.get('status','UNVERIFIED'))
            put(c,'faucet_claim_reason','KNOWN_TX_CHAIN_CHECK_PENDING')
            return status(c,'WAITING_GRANT_CHAIN_VERIFICATION')
        if grant and grant.get('status')=='REFUSED_NO_AUTO_RETRY':
            return status(c,'GRANT_REFUSED_REQUIRES_REVIEW')
        if grant and grant.get('receipt_status') in ('ASYNC_PENDING','RECEIPT_STATUS_UNVERIFIED'):
            return status(c,'WAITING_GRANT_FINALITY')
        if ready:return submit_ready_claim()
        return status(c,'WAITING_GRANT_FINALITY_OR_FAUCET')
    if grant.get('address')!=wallet or grant.get('genesis')!=GENESIS:return status(c,'GRANT_WALLET_OR_GENESIS_MISMATCH')
    put(c,'cycle_verify_reason','NONE')
    grant['key']=key
    aid='cycle-'+hashlib.sha256(key.encode()).hexdigest()[:24]
    # Unknown legacy or parallel sessions prevent any new payment.
    prior=c.execute('SELECT attempt_id FROM session_attempts WHERE chain_verified=0 AND attempt_id<>? LIMIT 1',(aid,)).fetchone()
    if prior:return status(c,'BLOCKED_OTHER_UNRECONCILED_SESSION')
    row=c.execute('SELECT * FROM session_attempts WHERE attempt_id=?',(aid,)).fetchone()
    if row:
        rec=json.loads(row['cli_result'] or '{}')
        if not row['chain_verified']:
            loc=locate(fetch,rec.get('tx_hash'),rec)
            if not loc and valid_hash(rec.get('channel')) and valid_hash(rec.get('tx_hash')):
                found=verifier('locate_settlement',{'tx_hash':rec['tx_hash'],'channel':rec['channel'],'start_height':rec['start_height']})
                if found.get('ok') and found.get('genesis')==GENESIS and found.get('found') is True and integer(found.get('block_number')) is not None and valid_hash(found.get('block_hash')):
                    loc={'block_number':int(found['block_number']),'block_hash':found['block_hash']}
                else:
                    search={'tx_hash':rec['tx_hash'],'request_ms':0,'cursor':int(rec.get('search_next_height',rec['start_height']))}
                    found=verifier('locate_grant',search)
                    if found.get('ok') and found.get('genesis')==GENESIS:
                        if found.get('found') is True and integer(found.get('block_number')) is not None and valid_hash(found.get('block_hash')):
                            loc={'block_number':int(found['block_number']),'block_hash':found['block_hash']}
                        elif found.get('found') is False and integer(found.get('next_height')) is not None:
                            rec['search_next_height']=int(found['next_height'])
                            c.execute('UPDATE session_attempts SET cli_result=? WHERE attempt_id=?',(json.dumps(rec),aid));c.commit()
                    if not loc:put(c,'cycle_verify_reason','LOCATING_FINALIZED_SETTLEMENT')
                if loc:
                    rec.update(loc);c.execute('UPDATE session_attempts SET cli_result=? WHERE attempt_id=?',(json.dumps(rec),aid));c.commit()
            if not loc or not valid_hash(rec.get('channel')):return status(c,'SESSION_OUTCOME_UNKNOWN_NO_NEW_PAYMENT')
            ev=verifier('settlement',{'tx_hash':rec['tx_hash'],'channel':rec['channel'],'wallet':wallet,
                'miner':row['miner'],'grant_height':grant['block_number'],'start_height':rec['start_height'],
                'max_raw':str(int(Decimal(row['max_flop'])*UNIT)),**loc})
            if (not ev.get('ok') or ev.get('finalized') is not True or ev.get('wallet')!=wallet or ev.get('miner')!=row['miner']
                    or ev.get('genesis')!=GENESIS or ev.get('channel')!=rec['channel'] or ev.get('tx_hash')!=rec['tx_hash'].lower()
                    or decimal(ev.get('spent_raw','0'))<=0 or decimal(ev.get('spent_raw','0'))>Decimal(row['max_flop'])*UNIT):
                put(c,'cycle_verify_reason',ev.get('code','SETTLEMENT_EVIDENCE_MISMATCH'))
                return status(c,'WAITING_FINALIZED_SETTLEMENT')
            ev['grant_key']=key
            if int(ev['block_number'])<=int(grant['block_number']):return status(c,'SETTLEMENT_BEFORE_GRANT')
            rec['chain_evidence']=ev
            c.execute("UPDATE session_attempts SET chain_verified=1,phase='DIRECT_CHAIN_VERIFIED',final_spent_flop=?,chain_tx=?,last_error=NULL,cli_result=? WHERE attempt_id=?",
              (format(Decimal(ev['spent_raw'])/UNIT,'f'),ev['tx_hash'],json.dumps(rec),aid))
            c.commit();put(c,'last_verified_session_utc',utc())
            emit(c,'session-chain-'+aid,'[FLOP] 推理支付已链上最终确认','已核验自有钱包向独立 Miner 的结算：'+format(Decimal(ev['spent_raw'])/UNIT,'f')+' Test FLOP\n交易：'+ev['tx_hash']+'\n计分状态：'+scoring+'；积分归属仍以官方为准。')
            return status(c,'SETTLEMENT_FINALIZED_WAIT_COOLDOWN')
        ev=rec.get('chain_evidence')
        if not (qualifying_grant_settlement(c,key,grant,clock()) if scored_mode else claim_eligible(grant,ev,clock())):
            if integer(grant.get('timestamp_ms')) is not None:
                put(c,'next_claim_eligible_after_utc_epoch',int(grant['timestamp_ms'])//1000+COOLDOWN)
            return status(c,'WAITING_24H_OR_QUALIFYING_SPEND')
        if not ready:return status(c,'ROLLOVER_WAITING_FAUCET')
        # Atomic advance of ledger identity; old grant and settlement retained.
        number=integer(get(c,'cycle_number','0'))
        if number is None:raise ValueError('BAD_CYCLE_NUMBER')
        newkey=faucet.base_claim_key(wallet)+'-cycle-'+str(number+1)
        if get(c,newkey):return status(c,'ROLLOVER_KEY_ALREADY_EXISTS')
        c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)',('cycle_active_claim_key',newkey))
        c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)',('cycle_number',str(number+1)))
        c.commit()
        # The locked scored cycle already confirmed fresh readiness and the
        # previous finalized grant/spend/cooldown. Request once through the
        # existing durable nonce path now, instead of waiting another tick.
        if scored_mode:return submit_ready_claim()
        return status(c,'ROLLOVER_ELIGIBLE_NEXT_TICK')
    if scored_mode:return status(c,'SCORED_WAITING_VERIFIED_ROUTE_OR_GRANT')
    try:free=decimal(get(c,'wallet_free_flop','UNVERIFIED'))
    except ValueError:return status(c,'WAITING_WALLET_BALANCE')
    offers=discovery(c,fetch,height,wallet,free,runner=runner)
    if not offers:
        offers=known_direct(c,wallet,free)
        if offers:put(c,'discovery_status','PREVIOUSLY_SETTLED_DIRECT_ROUTE_READY_REPORTED')
    if not offers:return status(c,'WAITING_VERIFIED_TESTNET_MINER_MODEL')
    if 'RUNTIME_INCOMPATIBLE' in get(c,'wallet_balance_error',''):
        return status(c,'CLI_RUNTIME_UPGRADE_REQUIRED_NO_PAYMENT')
    # Verify our independent adapter can actually decode current runtime before
    # permitting first payment; future schemas still fail closed.
    probe=verifier('probe',{})
    if not probe.get('ok') or probe.get('genesis')!=GENESIS or probe.get('settlement_schema_ready') is not True:
        put(c,'cycle_verify_reason',probe.get('code','SETTLEMENT_SCHEMA_UNVERIFIED'))
        return status(c,'CHAIN_VERIFIER_UNAVAILABLE_NO_PAYMENT')
    return submit(c,key,grant,offers[0],height,runner=runner)
