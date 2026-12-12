"""Read-only evidence for adapting the installed official SDK; never signs or pays."""
import json, re, shutil, subprocess
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError
from concurrent.futures import ThreadPoolExecutor
from miner_routes import CATALOG

MODEL_A="0x4f8fcb1427199f8eaeaab751b6df123366a5792d021a695223c2c78e9e2634ce"
MODEL_B="0x2dc476dabd39fb86d216e04f3c50313a22fa9e5bfa65f8e236557c30ddfaba55"
TARGETS=[
 ("5CAEYxCv2QjiShuRUdf69HgtQLs3Vwd2kvrtQwLjBk6ssyXf",MODEL_A),
 ("5HbcKhSiRPnLBATaN9NS8EA5h4DK7J5A6NLE",MODEL_A),
 ("5FeCFHXj22vQYHVJDyaC6E2fmTL5oDgqGE9DuUgCihVavCwr",MODEL_A),
 ("5DHiixKYqPWcLi8qpAF9fUGbAAvyR98QcegdZPWdWrwLp2QW",MODEL_B)]
NODE=r"""
const fs=require('node:fs'),path=require('node:path'),{createRequire}=require('node:module');
const req=createRequire(fs.realpathSync(process.argv[1]));
let dir=path.dirname(fs.realpathSync(req.resolve('@flop-labs/sdk')));
for(;;){
 const file=path.join(dir,'package.json');
 if(fs.existsSync(file)&&JSON.parse(fs.readFileSync(file,'utf8')).name==='@flop-labs/sdk'){
   const p=JSON.parse(fs.readFileSync(file,'utf8'));
   console.log(JSON.stringify({root:dir,version:p.version}));break;
 }
 const parent=path.dirname(dir);if(parent===dir)throw Error('SDK_ROOT_NOT_FOUND');dir=parent;
}
"""
PAT=re.compile(r"fetchSessionInfoEvidence|listDirectSessionOffers|verify\w*Endpoint|EndpointAd|MinerEndpoint|SessionInfoEvidence|DirectSessionOptions|BeforeOpen|ModelIdentity|beforeOpen",re.I)
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def sdk_contract(cli):
    r=subprocess.run(["node","-e",NODE,cli],capture_output=True,text=True,timeout=10,check=True)
    meta=json.loads(r.stdout);root=Path(meta["root"]).resolve()
    snippets=[];total=0
    for file in sorted(root.rglob("*.d.ts")):
        if "node_modules" in file.relative_to(root).parts or file.is_symlink() or file.stat().st_size>2*1024*1024:continue
        a=file.read_text(errors="replace").splitlines()
        indices=set()
        for i,line in enumerate(a):
            if PAT.search(line):indices.update(range(max(0,i-4),min(len(a),i+12)))
        if not indices:continue
        lines=[f"{i+1}: {a[i][:1000]}" for i in sorted(indices)]
        size=sum(map(len,lines))
        if total+size>60000:break
        total+=size;snippets.append({"file":str(file.relative_to(root)),"lines":lines})
    return {"version":meta["version"],"declarations":snippets,"scope":"SDK_PACKAGE_TYPE_DECLARATIONS_ONLY"}

def cli_json(cli,args):
    try:
        r=subprocess.run([cli,"--network","testnet","--output","agent",*args],capture_output=True,text=True,timeout=45,check=False)
        if r.returncode:return {"error":"CLI_EXIT","exit_code":r.returncode}
        obj=json.loads(r.stdout)
        return obj if isinstance(obj,dict) else {"error":"UNEXPECTED_OUTPUT"}
    except (OSError,ValueError,subprocess.TimeoutExpired) as e:return {"error":type(e).__name__}

def endpoint_ad(endpoint):
    # Fixed catalog origins only; no redirects or request to URLs in responses.
    url=endpoint+"/.well-known/flop-miner-endpoint.json"
    try:
        opener=build_opener(ProxyHandler({}),NoRedirect())
        with opener.open(Request(url,headers={"Accept":"application/json","User-Agent":"FLOP-readonly-ad-review"}),timeout=8) as r:
            raw=r.read(65537)
        if len(raw)>65536:raise ValueError("BODY_LIMIT")
        doc=json.loads(raw)
        if not isinstance(doc,dict):raise ValueError("AD_SCHEMA")
        # Public signed advertisement only. Never return auth headers, tokens,
        # environment or unrelated response fields.
        allowed={"version","domain","network","genesis","genesisHash","genesis_hash","miner","minerAddress","miner_address",
                 "account","account_id","endpoint","url","model","modelHash","model_hash","modelIdentity","model_identity",
                 "precision","enclaveKey","enclave_key","issuedAt","issued_at","expiresAt","expires_at","expiry",
                 "signature","minerSignature","ad","payload"}
        def filter_fields(v,depth=0):
            if depth>3:return None
            if isinstance(v,dict):return {k:filter_fields(x,depth+1) for k,x in v.items() if k in allowed}
            if type(v) in (str,int,bool):return v[:1024] if isinstance(v,str) else v
            return None
        return {"status":"AD_DOCUMENT_RETRIEVED","keys":sorted(doc)[:50],"public_fields":filter_fields(doc),"signature_verified":False}
    except HTTPError as e:return {"status":"AD_UNAVAILABLE","http_error":e.code}
    except (OSError,ValueError,TypeError) as e:return {"status":"AD_UNAVAILABLE","error":type(e).__name__}

def review(cli,item):
    miner,model=item
    catalog=[x for x in CATALOG if x["miner"]==miner]
    if len(catalog)!=1:return {"miner":miner,"error":"CATALOG_NOT_UNIQUE"}
    cat=catalog[0]
    doc=cli_json(cli,["session","offers","--indexer","https://mailbox.testnet.flop.network","--miner",miner,
                     "--model-hash",model,"--precision","2","--max-flop","3.5"])
    rows=doc.get("offers")
    good=doc.get("ok") is True and isinstance(rows,list)
    selected=[]
    if good:
        for r in rows[:100]:
            if not isinstance(r,dict) or not isinstance(r.get("offer"),dict):continue
            o=r["offer"];sig=r.get("minerSignature")
            if not isinstance(sig,str) or not re.fullmatch(r"0x[0-9a-fA-F]{128}",sig):continue
            selected.append({"offer":{k:o.get(k) for k in ("miner","modelHash","precision","enclaveKey","expiry","nonce",
                          "minEscrow","maxTurns","maxDuration","reattestEvery","feeProfile","capacityHint")},
                          "minerSignature":sig})
            if len(selected)>=1:break
    return {"miner":miner,"catalog_endpoint":cat["endpoint"],"catalog_floor_flop":cat["floor_flop"],
            "catalog_models":cat.get("models",[cat["model"]]),"requested_model_hash":model,
            "cli_ok":good,"returned_count":len(rows) if good else None,"finalized_block":doc.get("finalizedBlock"),
            "finalized_hash":doc.get("finalizedHash"),"output_keys":sorted(doc)[:30],
            "first_exact_offer":selected[0] if selected else None,
            "endpoint_ad":endpoint_ad(cat["endpoint"]),"payment_authorized":False}

def main():
    cli=shutil.which("flop")
    if not cli:raise RuntimeError("EXISTING_CLI_REQUIRED")
    print(json.dumps({"status":"READ_ONLY_SDK_CONTRACT",**sdk_contract(cli)},indent=2),flush=True)
    # One model lookup per distinct registered hash, and sequential offer
    # queries to avoid unnecessary parallel load on the public RPC.
    for model in (MODEL_A,MODEL_B):
        doc=cli_json(cli,["model","get",model])
        print(json.dumps({"status":"MODEL_LOOKUP","requested_model_hash":model,"result":doc},indent=2),flush=True)
    results=[review(cli,x) for x in TARGETS]
    print(json.dumps({"status":"READ_ONLY_OFFER_ENDPOINT_EVIDENCE","results":results,
                       "endpoint_signature_verified":False,"ready_proof_verified":False,
                       "signed_requests":0,"payment_authorized":False},indent=2))
if __name__=="__main__":main()
