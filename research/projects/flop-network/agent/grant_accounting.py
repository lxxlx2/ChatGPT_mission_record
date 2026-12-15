"""Read-only per-grant accounting from verified local journals, not a claim authority."""
import hashlib,json,re,time
from datetime import datetime
GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
UNIT=10**18
HASH=re.compile(r'0x[0-9a-fA-F]{64}')
def raw(v):
    if type(v) not in (int,str) or not re.fullmatch(r'[0-9]{1,40}',str(v)):raise ValueError('INVALID_RAW')
    return int(v)
def hash_ok(v):return isinstance(v,str) and HASH.fullmatch(v) is not None
def report(kv,rows,*,now=None,grant_key=None):
    """Do not infer grant amount from wallet balance or infer fees from quotes."""
    wallet=kv.get('wallet_address')
    if not isinstance(wallet,str) or not re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{42,55}',wallet):return None
    base='initial-faucet-'+hashlib.sha256((GENESIS+':'+wallet).encode()).hexdigest()[:24]
    grants=[];seen=set()
    try:
        for k,v in kv.items():
            if k!=base and not re.fullmatch(re.escape(base)+r'-cycle-[1-9][0-9]{0,9}',k):continue
            g=json.loads(v)
            if g.get('status')!='CHAIN_FINALIZED':continue
            if (g.get('address')!=wallet or g.get('genesis')!=GENESIS or not hash_ok(g.get('tx_hash')) or
                g['tx_hash'].lower() in seen or raw(g.get('amount_raw'))<=0 or raw(g.get('block_number'))<=0):return None
            seen.add(g['tx_hash'].lower());grants.append((raw(g['block_number']),k,g))
        if not grants:return None
        grants.sort(key=lambda x:x[0])
        chosen=grants[-1] if grant_key is None else next((x for x in grants if x[1]==grant_key),None)
        if chosen is None:return None
        height,key,grant=chosen
        spent=issued=net=0;fees=0;unknown_fees=0;net_unknown=0;tokens=0;unknown_tokens=0;count=0;seen=set();channels=set()
        for j in rows:
            if j.get('grant_key')!=key or j.get('state')!='VOUCHER_VERIFIED':continue
            e=j.get('evidence')
            if (j.get('wallet')!=wallet or j.get('genesis')!=GENESIS or not isinstance(e,dict) or
                e.get('state')!='VOUCHER_VERIFIED' or not hash_ok(j.get('channel')) or e.get('channel')!=j['channel'] or
                not hash_ok(e.get('tx')) or e['tx'].lower() in seen or j['channel'].lower() in channels or raw(e.get('block'))<=height):return None
            s=raw(e.get('spent_raw'));v=raw(e.get('issued_raw'))
            if s<=0 or v<=0 or s>raw(j.get('budget_raw')) or (grant_key is not None and any(raw(e.get('block'))>=h for h,_,_ in grants if h>height)):return None
            seen.add(e['tx'].lower());channels.add(j['channel'].lower());spent+=s;issued+=v;count+=1
            try:net+=raw(e.get('miner_paid_raw'))
            except ValueError:net_unknown+=1
            try:fees+=raw(e.get('terminal_fee_agent_raw'))
            except ValueError:unknown_fees+=1
            try:tokens+=raw(j.get('output_tokens'))
            except ValueError:unknown_tokens+=1
        out={'grant_key':key,'grant_raw':str(raw(grant['amount_raw'])),'grant_height':height,'grant_tx':grant['tx_hash'],
             'grant_timestamp_ms':grant.get('timestamp_ms'),'sessions':count,'spent_raw':str(spent),
             'issued_raw':str(issued),'miner_paid_raw':str(net) if not net_unknown else None,
             'known_terminal_fees_raw':str(fees),'unknown_terminal_fee_sessions':unknown_fees,
             'known_output_tokens':tokens,'unknown_output_token_sessions':unknown_tokens}
        # The formula is a research scenario; never affects funding eligibility,
        # budget, signed requests or counters. Require freshly observed policy.
        if key==grants[-1][1] and kv.get('faucet_policy_supported')=='true':
            try:
                t=datetime.fromisoformat(kv.get('faucet_limits_asof','').replace('Z','+00:00'))
                n=time.time() if now is None else now
                if (t.tzinfo is not None and -30<=n-t.timestamp()<=300 and
                    kv.get('faucet_refill_flop')=='10' and kv.get('faucet_rolling_cap_flop')=='1000' and
                    kv.get('faucet_refill_multiplier')=='2' and kv.get('faucet_minimum_spend_flop')=='0.425' and spent>=425*UNIT//1000):
                    out['refill_scenario_raw']=str(min(1000*UNIT,max(10*UNIT,2*spent)))
            except (ValueError,TypeError,AttributeError):pass
        return out
    except (ValueError,TypeError,AttributeError,KeyError):return None


def recent_grants(kv,rows,*,limit=4,now=None):
    """Bounded historical local ledger, no claim authorization or inferred payments."""
    wallet=kv.get('wallet_address')
    if not isinstance(wallet,str) or not re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{42,55}',wallet):return []
    base='initial-faucet-'+hashlib.sha256((GENESIS+':'+wallet).encode()).hexdigest()[:24]
    try:
        candidates=[]
        for key,value in kv.items():
            if key!=base and not re.fullmatch(re.escape(base)+r'-cycle-[1-9][0-9]{0,9}',key):continue
            grant=json.loads(value)
            if grant.get('status')=='CHAIN_FINALIZED':candidates.append((raw(grant['block_number']),key))
        result=[]
        for _,key in sorted(candidates)[-max(1,min(8,limit)):]:
            item=report(kv,rows,now=now,grant_key=key)
            if item is None:return []
            result.append(item)
        return result
    except (ValueError,TypeError,AttributeError,KeyError):return []
