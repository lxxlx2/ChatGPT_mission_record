"""Bounded signer-free direct offer validation with the installed official CLI.
Only reviewed catalog miners; no endpoint contact, wallet, payment or job changes.
"""
import collections, hashlib, json, re, shutil, sqlite3, subprocess
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError

from miner_routes import CATALOG

FEEDS=("https://mailbox.testnet.flop.network","https://flopmesh.com")
GENESIS="0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800"
HEX32=re.compile(r"0x[0-9a-fA-F]{64}")
SIG=re.compile(r"0x[0-9a-fA-F]{128}")
BASE58="123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
MAX_RAW=3500000000000000000
MAX_CHECKS=4

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def public_key(s):
    if not isinstance(s,str):return None
    if HEX32.fullmatch(s):return s[2:].lower()
    if not 42<=len(s)<=55 or any(c not in BASE58 for c in s):return None
    n=0
    for c in s:n=n*58+BASE58.index(c)
    raw=b"\0"*(len(s)-len(s.lstrip("1")))+n.to_bytes((n.bit_length()+7)//8,"big")
    if not raw or raw[0]>=128:return None
    prefix=2 if raw[0]&64 else 1
    if len(raw)!=prefix+34:return None
    if hashlib.blake2b(b"SS58PRE"+raw[:-2],digest_size=64).digest()[:2]!=raw[-2:]:return None
    return raw[prefix:-2].hex()

def uint(v,limit):
    if type(v) not in (str,int) or not re.fullmatch(r"[0-9]{1,40}",str(v)):return None
    n=int(v)
    return n if n<=limit else None

def one_field(obj,names):
    values=[obj[n] for n in names if n in obj]
    if not values or any(type(v)!=type(values[0]) or v!=values[0] for v in values):return None
    return values[0]

def candidate(row,reviewed,own):
    if not isinstance(row,dict) or not isinstance(row.get("offer"),dict):return None,"BAD_ROW"
    if not isinstance(row.get("minerSignature"),str) or not SIG.fullmatch(row["minerSignature"]):return None,"BAD_SIGNATURE_SHAPE"
    o=row["offer"]
    pk=public_key(one_field(o,("miner","minerAddress","miner_address")))
    if not pk:return None,"UNKNOWN_MINER_SCHEMA"
    if pk==own:return None,"SELF"
    if pk not in reviewed:return None,"UNREVIEWED_MINER"
    model=one_field(o,("modelHash","model_hash","model"))
    if not isinstance(model,str) or not HEX32.fullmatch(model):return None,"UNKNOWN_MODEL_HASH"
    precision=uint(o.get("precision"),5)
    minimum=uint(one_field(o,("minEscrow","min_escrow")),2**128-1)
    expiry=uint(o.get("expiry"),2**64-1)
    nonce=uint(o.get("nonce"),2**64-1)
    if None in (precision,minimum,expiry,nonce) or minimum==0:return None,"UNKNOWN_TERMS_SCHEMA"
    if minimum>MAX_RAW:return None,"OVER_DIAGNOSTIC_BUDGET"
    return {"miner":reviewed[pk],"model_hash":model.lower(),"precision":precision,
            "minimum_raw":minimum,"expiry":expiry,"nonce":nonce},None

def read_feed(base,offset):
    if base not in FEEDS:raise ValueError("SOURCE_NOT_ALLOWED")
    opener=build_opener(ProxyHandler({}),NoRedirect())
    url=base+"/api/session-offers?limit=100&offset="+str(offset)
    with opener.open(Request(url,headers={"Accept":"application/json","User-Agent":"FLOP-readonly-offer-verification"}),timeout=10) as r:
        raw=r.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:raise ValueError("BODY_LIMIT")
    doc=json.loads(raw)
    if not isinstance(doc,dict) or not isinstance(doc.get("data"),list):raise ValueError("UNKNOWN_FEED_SCHEMA")
    return doc["data"][:100]

def parse_cli(raw):
    try:doc=json.loads(raw)
    except ValueError:
        doc=None
        for line in reversed(raw.splitlines()):
            try:obj=json.loads(line)
            except ValueError:continue
            if isinstance(obj,dict):doc=obj;break
    if not isinstance(doc,dict):return {"status":"CLI_OUTPUT_UNRECOGNIZED"}
    # Support explicit object wrappers, not arbitrary nested objects.
    objs=[doc]+[doc[k] for k in ("result","data") if isinstance(doc.get(k),dict)]
    matched=[o for o in objs if isinstance(o.get("offers"),list)]
    if len(matched)!=1:return {"status":"CLI_OUTPUT_UNRECOGNIZED","keys":sorted(doc)[:30]}
    obj=matched[0]
    return {"status":"CLI_VERIFIED_OFFERS_RETURNED" if obj["offers"] else "CLI_VERIFIED_EMPTY",
            "count":len(obj["offers"]),
            "finalized_block":obj.get("finalizedBlock",obj.get("finalized_block",doc.get("finalizedBlock"))),
            "output_keys":sorted(obj)[:30]}

def main():
    cli=shutil.which("flop")
    if not cli:raise RuntimeError("EXISTING_CLI_REQUIRED")
    data=Path.home()/".local/share/flop-agent/monitor.sqlite3"
    with closing(sqlite3.connect(data.as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
        kv=dict(c.execute("SELECT key,value FROM kv"))
    own=public_key(kv.get("wallet_address"))
    if not own:raise RuntimeError("LOCAL_WALLET_IDENTITY_UNVERIFIED")
    reviewed={public_key(x["miner"]):x["miner"] for x in CATALOG}
    reviewed.pop(None,None)
    summary={};candidates=[]
    for base in FEEDS:
        rejected=collections.Counter();keys=set();seen=0
        try:
            for offset in (0,100):
                rows=read_feed(base,offset)
                seen+=len(rows)
                for row in rows:
                    if isinstance(row,dict) and isinstance(row.get("offer"),dict):
                        keys.update(k for k in row["offer"] if re.fullmatch(r"[A-Za-z0-9_-]{1,60}",k))
                    item,reason=candidate(row,reviewed,own)
                    if item is None:rejected[reason]+=1;continue
                    candidates.append({**item,"feed":base})
                if len(rows)<100:break
            summary[base]={"rows":seen,"rejected":dict(rejected),"offer_keys":sorted(keys)[:60]}
        except HTTPError as e:summary[base]={"http_error":e.code,"rows_before_error":seen}
        except (OSError,ValueError,TypeError) as e:summary[base]={"error":type(e).__name__,"rows_before_error":seen}
    # Preview only, 3.5 FLOP diagnostic ceiling; not a new execution limit.
    # Prefer smallest terms and fresher signed expiry. Do not claim feed rows
    # are verified until the official CLI has checked them against finality.
    candidates.sort(key=lambda x:(x["minimum_raw"],-x["expiry"],x["feed"]!=FEEDS[0]))
    unique={}
    for item in candidates:
        key=(item["feed"],item["miner"],item["model_hash"],item["precision"])
        unique.setdefault(key,item)
    results=[]
    for item in list(unique.values())[:MAX_CHECKS]:
        args=[cli,"--network","testnet","--output","agent","session","offers",
              "--indexer",item["feed"],"--miner",item["miner"],"--model-hash",item["model_hash"],
              "--precision",str(item["precision"]),"--max-flop","3.5"]
        try:
            r=subprocess.run(args,capture_output=True,text=True,timeout=45,check=False)
            result=parse_cli(r.stdout) if r.returncode==0 else {"status":"CLI_READ_FAILED","exit_code":r.returncode}
        except (OSError,subprocess.TimeoutExpired) as e:result={"status":"CLI_READ_FAILED","error":type(e).__name__}
        results.append({"feed":item["feed"],"miner":item["miner"],"model_hash":item["model_hash"],"precision":item["precision"],
                        "advertised_minimum_flop":str(Decimal(item["minimum_raw"])/10**18),**result})
    print(json.dumps({"status":"SIGNER_FREE_OFFER_REVIEW","sources":summary,
          "reviewed_miner_candidate_queries":len(unique),"cli_checks":results,
          "diagnostic_ceiling_flop":"3.5","max_cli_checks":MAX_CHECKS,
          "endpoint_ad_verified":False,"endpoint_ready_verified":False,
          "payment_authorized":False,"signed_requests":0},indent=2))
if __name__=="__main__":main()
