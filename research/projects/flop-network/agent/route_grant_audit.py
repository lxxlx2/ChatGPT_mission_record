"""One-shot read-only grant and discovery audit. No signing or automation changes."""
import json,sqlite3,collections
from contextlib import closing
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from decimal import Decimal
from miner_routes import discover

def main():
    data=Path.home()/".local/share/flop-agent"
    with closing(sqlite3.connect((data/"monitor.sqlite3").as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
        kv=dict(c.execute("SELECT key,value FROM kv"))
    key=kv.get("cycle_active_claim_key")
    grant=json.loads(kv.get(key,"null")) if key else None
    receipt={}
    if isinstance(grant,dict):
        receipt={k:grant.get(k) for k in ("status","amount_raw","tx_hash","block_number","timestamp_ms","signer","genesis")}
        raw=receipt.get("amount_raw")
        if type(raw) in (int,str) and str(raw).isdigit():
            receipt["amount_flop"]=str(Decimal(raw)/10**18)
    routes,report=discover(wallet=kv.get("wallet_address"))
    offers={}
    for name,url in (("official_mailbox","https://mailbox.testnet.flop.network/api/session-offers?limit=5"),("flopmesh","https://flopmesh.com/api/session-offers?limit=5")):
        try:
            with urlopen(Request(url,headers={"Accept":"application/json","User-Agent":"FLOP-read-only-offer-audit"}),timeout=10) as r:
                raw=r.read(1024*1024+1)
                if len(raw)>1024*1024:raise ValueError("BODY_LIMIT")
                obj=json.loads(raw)
            rows=obj.get("data") if isinstance(obj,dict) else None
            offers[name]={"schema_recognized":isinstance(rows,list),"returned_rows":len(rows) if isinstance(rows,list) else None,
                          "signed_offer_shape_rows":sum(isinstance(x,dict) and isinstance(x.get("offer"),dict) and isinstance(x.get("minerSignature"),str) for x in rows) if isinstance(rows,list) else None,
                          "signature_verified":False}
        except HTTPError as e:offers[name]={"http_error":e.code}
        except (OSError,ValueError,TypeError) as e:offers[name]={"error":type(e).__name__}
    print(json.dumps({"status":"READ_ONLY_ROUTE_AND_GRANT_DIAGNOSTIC","stored_finalized_grant":receipt,
        "gateway":report["gateway"],"gateway_detail":report["gateway_detail"],"source_errors":report["source_errors"],
        "active_gateway_pairs":report["active_gateway_pairs"],"source_rows":report["source_rows"],
        "eligible":len(routes),"excluded":dict(collections.Counter(x["reason"] for x in report["excluded"])),
        "offers":offers,"stored_cycle_status":kv.get("cycle_status"),"stored_tick":kv.get("last_scheduler_tick_utc"),
        "signed_requests":0,"payment_authorized_by_probe":False},indent=2))
if __name__=="__main__":main()
