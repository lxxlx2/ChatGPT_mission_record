"""Read-only fresh official Faucet schema and local stored policy comparison."""
import json, sqlite3
from contextlib import closing
from pathlib import Path
from urllib.request import Request,urlopen
from datetime import datetime,timezone
from faucet import supported_refill_policy, GENESIS

def read(url):
    with urlopen(Request(url,headers={"User-Agent":"flop-agent-policy-review","Cache-Control":"no-cache"}),timeout=20) as r:
        return json.load(r)

def main():
    errors={}; docs={}
    for name in ("chain","limits"):
        try:docs[name]=read("https://faucet.flop.network/"+name)
        except (OSError,ValueError) as e:errors[name]=type(e).__name__
    chain=docs.get("chain",{}); limits=docs.get("limits",{})
    agent=limits.get("faucet",{}).get("agent",{})
    binding=limits.get("claimService",{})
    fields=("grantFlop","starterFlop","refillFlop","rolling24HourCapFlop","minimumRefillSpendFlop","refillSpendMultiplier","cooldownSeconds","rolloverRequiresSpend","payerAttributionSupported")
    stamp=limits.get("asOf")
    age=None
    try:age=(datetime.now(timezone.utc)-datetime.fromisoformat(stamp.replace("Z","+00:00"))).total_seconds()
    except (TypeError,ValueError,AttributeError):pass
    data=Path.home()/".local/share/flop-agent/monitor.sqlite3"
    with closing(sqlite3.connect(data.as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
        kv=dict(c.execute("SELECT key,value FROM kv"))
    print(json.dumps({"status":"READ_ONLY_POLICY_DIAGNOSTIC","errors":errors,"as_of":stamp,"age_seconds":age,
        "stale":limits.get("stale"),"genesis_matches":chain.get("genesisHash")==GENESIS and binding.get("genesisHash")==GENESIS,
        "signing_held":limits.get("signingHeld"),"queue":agent.get("queue"),"indexer_ready":binding.get("indexerReady"),
        "limits_agent":{k:agent.get(k) for k in fields},"chain_agent":{k:chain.get("agentClaims",{}).get(k) for k in fields},
        "chain_async_claims":chain.get("asyncClaims"),"recognized_policy":supported_refill_policy(chain,agent) if not errors else None,
        "stored":{k:kv.get(k) for k in ("last_scheduler_tick_utc","faucet_limits_asof","faucet_policy_supported","faucet_rolling_cap_flop","faucet_minimum_spend_flop","faucet_refill_multiplier","faucet_claim_gate","faucet_refill_eligible","faucet_claim_status","cycle_status")},
        "claim_requests_sent":0,"changes_to_gate":False},indent=2))
if __name__=="__main__":main()
