"""Read-only local ledger diagnostic, not a new Faucet eligibility policy."""
import json,re,sqlite3
from contextlib import closing
from pathlib import Path
from decimal import Decimal
GENESIS="0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800"
H=re.compile(r"0x[0-9a-fA-F]{64}")
def amount(x):
    if type(x) not in (int,str) or not re.fullmatch(r"[0-9]{1,40}",str(x)):raise ValueError("BAD_RAW")
    return int(x)
def audit(data):
    with closing(sqlite3.connect((data/"monitor.sqlite3").as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
        kv=dict(c.execute("SELECT key,value FROM kv"))
        key=kv.get("cycle_active_claim_key")
        wallet=kv.get("wallet_address")
        if not key or not wallet:raise ValueError("ACTIVE_GRANT_UNKNOWN")
        g=json.loads(kv.get(key,"null"))
        if not g or g.get("status")!="CHAIN_FINALIZED":
            return {"status":"ACTIVE_GRANT_NOT_FINALIZED","official_eligibility":"UNVERIFIED"}
        if g.get("address")!=wallet or g.get("genesis")!=GENESIS:raise ValueError("GRANT_IDENTITY")
        gross=paid=count=missing=0; seen=set(); channels=set()
        for tx,rec in c.execute("SELECT chain_tx,cli_result FROM session_attempts WHERE chain_verified=1"):
            e=json.loads(rec or "{}").get("chain_evidence") or {}
            if e.get("grant_key")!=key:continue
            t=str(e.get("tx_hash","")).lower(); ch=str(e.get("channel","")).lower()
            if (e.get("finalized") is not True or e.get("genesis")!=GENESIS or e.get("wallet")!=wallet
                or not H.fullmatch(t) or t!=str(tx).lower() or not H.fullmatch(ch)
                or amount(e.get("block_number"))<=amount(g.get("block_number"))):
                raise ValueError("LEDGER_EVIDENCE_MISMATCH")
            if t in seen or ch in channels:raise ValueError("DUPLICATE_SETTLEMENT")
            seen.add(t);channels.add(ch)
            raw=amount(e.get("spent_raw"))
            if raw<=0:raise ValueError("INVALID_SPEND")
            gross+=raw;count+=1
            if e.get("miner_paid_raw") is None:missing+=1;continue
            net=amount(e["miner_paid_raw"])
            if not 0<net<=raw:raise ValueError("INVALID_MINER_PAID")
            paid+=net
        return {"status":"LOCAL_LEDGER_DIAGNOSTIC","verified_settlements":count,"gross_flop":str(Decimal(gross)/10**18),
                "observed_miner_paid_flop":str(Decimal(paid)/10**18),"missing_miner_paid_records":missing,
                "official_cumulative_refill_eligibility":"UNVERIFIED","changes_to_claim_gate":False}
if __name__=="__main__":
    print(json.dumps(audit(Path.home()/".local/share/flop-agent"),indent=2))
