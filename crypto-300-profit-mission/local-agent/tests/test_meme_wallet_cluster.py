from decimal import Decimal
import pytest

from mission_agent.frank.parser import DEX_PROGRAMS
from mission_agent.meme.cluster import Holder, RPCError, RpcCache, WalletClusterAnalyzer


class DummyRPC:
    endpoint="test"
    calls=0
    cache_hits=0


def holders():
    return [
        Holder("ta1","A",200,0,"ORDINARY","test"),
        Holder("ta2","B",150,0,"ORDINARY","test"),
        Holder("ta3","C",100,0,"LP","test"),
        Holder("ta4","D",80,0,"ORDINARY","test"),
    ]


def analyzer():
    a=WalletClusterAnalyzer("Mint",rpc=DummyRPC(),deep_holders=4,material_pct=Decimal("1"))
    # Sample balances and supply agree. A later owner-metadata read does not
    # establish a fully consistent role snapshot, nor change those balances.
    a._snapshot_slots={"supply":100,"largest_accounts":100,"account_batches":[100,101]}
    a.holders=lambda:(1000,0,holders())
    a.token_profile=lambda:{
        "status":"OK","mint_authority":None,"freeze_authority":None,
        "metadata_update_authority":"UNAVAILABLE","metadata_update_authority_status":"UNAVAILABLE",
        "token_program":"SPL Token",
    }
    a.market_snapshot=lambda:{"status":"UNAVAILABLE","source":"DEXSCREENER_API","reason":"FIXTURE_DISABLED"}
    a._scan_funding=lambda *a,**k:None
    return a


def test_direct_transfer_is_relation_not_control():
    a=analyzer()
    def scan(h,mapping,top_owners):
        if h.owner=="A":a._edge("A","B","DIRECT_TOKEN_TRANSFER","tx1")
        return {"block_time":100,"signature":"first-"+h.owner}
    a._scan_holder=scan
    out=a.analyze()
    assert out["confirmed_relation_groups"][0]["supply_pct"]=="35.0000"
    assert out["probable_control_clusters"]==[]


def test_common_funder_plus_sync_can_form_probable_control_cluster():
    a=analyzer();a.registry={"normalization_complete":False,"addresses":{"F":{"role":"EOA","source":"fixture"}}}
    def scan(h,mapping,top_owners):
        if h.owner=="A":
            a.funding.append({"owner":"A","source":"F","lamports":"1","signature":"fa","block_time":90})
            a.trades.append({"owner":"A","signature":"a1","block_time":100,"direction":"BUY","quote_asset":"SOL","quote_amount_raw":"100","quote_decimals":9,"program_ids":["DEX"],"signers":["A"]})
        if h.owner=="B":
            a.funding.append({"owner":"B","source":"F","lamports":"1","signature":"fb","block_time":90})
            a.trades.append({"owner":"B","signature":"b1","block_time":101,"direction":"BUY","quote_asset":"SOL","quote_amount_raw":"100","quote_decimals":9,"program_ids":["DEX"],"signers":["B"]})
        return {"block_time":100,"signature":"first-"+h.owner}
    a._scan_holder=scan
    out=a.analyze()
    assert out["probable_control_clusters"]
    assert set(out["probable_control_clusters"][0]["wallets"])=={"A","B"}
    types={e["type"] for e in out["probable_control_clusters"][0]["evidence"]}
    assert "COMMON_FUNDER_EOA" in types
    assert "SYNC_BUY" in types


def test_one_publicly_identified_eoa_batch_is_one_control_evidence_mechanism():
    a=analyzer();a.registry={"addresses":{"F":{"role":"EOA","source":"fixture"}}}
    def scan(holder,*args):
        if holder.owner in {"A","B"}:
            a.funding.append({"owner":holder.owner,"source":"F","lamports":"1",
                              "signature":"same-funding-tx","block_time":90})
    a._scan_holder=scan
    out=a.analyze()
    types={e["type"] for e in out["edges"]}
    assert {"COMMON_FUNDER_EOA","BATCH_FUNDING"} <= types
    assert not out["probable_control_clusters"]


def test_special_lp_is_excluded_but_raw_top10_keeps_it():
    a=analyzer();a.registry={"normalization_complete":True,"addresses":{}};a._scan_holder=lambda *args:100
    out=a.analyze()
    assert out["metrics"]["RAW_TOP10_PCT"]=="53.0000"
    assert out["metrics"]["EX_LP_TOP10_PCT"]=="UNRESOLVED"
    assert out["metrics"]["EX_SPECIAL_TOP10_PCT"]=="UNRESOLVED"
    assert out["metrics"]["KNOWN_EX_LP_TOP10_PCT"]=="43.0000"
    assert out["metrics"]["KNOWN_EX_SPECIAL_TOP10_PCT"]=="43.0000"


def test_execution_cluster_does_not_become_control_without_strong_evidence():
    a=analyzer()
    def scan(h,mapping,top_owners):
        if h.owner=="A":
            a.trades.append({"owner":"A","signature":"a1","block_time":100,"direction":"BUY","quote_asset":"SOL","quote_amount_raw":"100","quote_decimals":9,"program_ids":["DEX"],"signers":["A"]})
        if h.owner=="B":
            a.trades.append({"owner":"B","signature":"b1","block_time":100,"direction":"BUY","quote_asset":"SOL","quote_amount_raw":"100","quote_decimals":9,"program_ids":["DEX"],"signers":["B"]})
        return {"block_time":100,"signature":"first-"+h.owner}
    a._scan_holder=scan
    out=a.analyze()
    assert out["probable_execution_clusters"]
    assert out["probable_control_clusters"]==[]


def test_strict_special_metrics_are_unresolved_until_normalization_is_declared_complete():
    a=analyzer();a._scan_holder=lambda *args:100
    out=a.analyze()
    assert out["metrics"]["EX_SPECIAL_TOP10_PCT"]=="UNRESOLVED"
    assert out["metrics"]["DEV_LINKED_CLUSTER_PCT"]=="UNRESOLVED"
    assert out["metrics"]["KNOWN_EX_SPECIAL_TOP10_PCT"]=="43.0000"


def test_unknown_common_funder_is_not_promoted_to_probable_control():
    a=analyzer()
    def scan(h,mapping,top_owners):
        if h.owner in {"A","B"}:
            a.funding.append({"owner":h.owner,"source":"UNKNOWN","lamports":"1","signature":"f-"+h.owner,"block_time":90})
            a.trades.append({"owner":h.owner,"signature":"t-"+h.owner,"block_time":100,"direction":"BUY","quote_asset":"SOL","quote_amount_raw":"100","quote_decimals":9,"program_ids":["DEX"],"signers":[h.owner]})
        return {"block_time":100,"signature":"first-"+h.owner}
    a._scan_holder=scan
    out=a.analyze()
    assert out["probable_control_clusters"]==[]
    assert "COMMON_FUNDER_UNRESOLVED" in {e["type"] for e in out["edges"]}


def test_rpc_cache_rejects_tampered_body(tmp_path):
    cache=RpcCache(tmp_path/"cache.sqlite")
    cache.put("getTokenSupply",["M"],{"value":{"amount":"100"}},60,100)
    assert cache.get("getTokenSupply",["M"],101)=={"value":{"amount":"100"}}
    cache.db.execute("update rpc_cache set body='{}'")
    cache.db.commit()
    assert cache.get("getTokenSupply",["M"],101) is None
    cache.close()


def test_public_dex_program_is_shared_infrastructure_not_execution_evidence():
    a=analyzer()
    jupiter=next(iter(DEX_PROGRAMS))
    def scan(h,mapping,top_owners):
        if h.owner=="A":
            a.trades.append({"owner":"A","signature":"a1","block_time":100,"direction":"BUY","quote_asset":"SOL","quote_amount_raw":"100","quote_decimals":9,"program_ids":[jupiter],"signers":["A"]})
        if h.owner=="B":
            a.trades.append({"owner":"B","signature":"b1","block_time":101,"direction":"BUY","quote_asset":"SOL","quote_amount_raw":"200","quote_decimals":9,"program_ids":[jupiter],"signers":["B"]})
        return {"block_time":100,"signature":"first-"+h.owner}
    a._scan_holder=scan
    out=a.analyze()
    assert out["probable_execution_clusters"]==[]
    edge_types={e["type"] for e in out["edges"]}
    assert "SAME_EXECUTION_PROGRAM" not in edge_types
    assert "SHARED_INFRA" in edge_types
    assert out["metrics"]["UNRESOLVED_MATERIAL_HOLDER_PCT"]=="43.0000"


def test_funding_scan_skips_public_rpc_null_transaction_instead_of_failing():
    class NullTxRPC:
        endpoint="test";calls=0;cache_hits=0
        def call(self,method,params,ttl=0):
            if method=="getSignaturesForAddress":
                return [{"signature":"missing"}]
            if method=="getTransaction":
                return None
            raise AssertionError(method)
    a=WalletClusterAnalyzer("Mint",rpc=NullTxRPC())
    h=Holder("ta","A",100,0,"ORDINARY","test")
    a._scan_funding(h,{"block_time":100,"signature":"first"},{"A","B"})
    assert a.funding==[]
    assert a.tx_errors==[{"signature":"missing","phase":"funding","error":"UNAVAILABLE_ON_PUBLIC_RPC"}]


def test_dev_linked_cluster_includes_probable_control_wallets():
    a=analyzer()
    a.registry={"normalization_complete":True,"addresses":{"F":{"role":"EOA","source":"fixture"}}}
    a.holders=lambda:(1000,0,[
        Holder("ta1","A",200,0,"DEV","fixture"),
        Holder("ta2","B",150,0,"ORDINARY","fixture"),
        Holder("ta3","C",100,0,"LP","fixture"),
        Holder("ta4","D",80,0,"ORDINARY","fixture"),
    ])
    def scan(h,mapping,top_owners):
        if h.owner=="A":
            a.funding.append({"owner":"A","source":"F","lamports":"1","signature":"fa","block_time":90})
            a.trades.append({"owner":"A","signature":"a1","block_time":100,"direction":"BUY","quote_asset":"SOL","quote_amount_raw":"100","quote_decimals":9,"program_ids":[],"signers":["A"]})
        if h.owner=="B":
            a.funding.append({"owner":"B","source":"F","lamports":"1","signature":"fb","block_time":90})
            a.trades.append({"owner":"B","signature":"b1","block_time":101,"direction":"BUY","quote_asset":"SOL","quote_amount_raw":"200","quote_decimals":9,"program_ids":[],"signers":["B"]})
        return {"block_time":100,"signature":"first-"+h.owner}
    a._scan_holder=scan
    out=a.analyze()
    assert set(out["probable_control_clusters"][0]["wallets"])=={"A","B"}
    assert out["metrics"]["DEV_LINKED_CLUSTER_PCT"]=="UNRESOLVED"
    assert out["probable_control_clusters"][0]["supply_pct"]=="35.0000"


def test_full_report_exposes_bounded_holder_acquisition_and_conservative_conclusion():
    a=analyzer()
    a.token_profile=lambda:{
        "status":"OK","mint_authority":None,"freeze_authority":None,
        "metadata_update_authority":"UNAVAILABLE","metadata_update_authority_status":"UNAVAILABLE",
        "token_program":"SPL Token",
    }
    a.market_snapshot=lambda:{
        "status":"OK","source":"DEXSCREENER_API","price_usd":"0.001","market_cap_usd":"1000000",
        "main_pair":{"liquidity_usd":"100000","volume":{"h24":"2000000"}},
    }
    def scan(h,mapping,top_owners):
        if h.owner=="A":
            a.trades.append({
                "owner":"A","signature":"buy-a","block_time":100,"direction":"BUY",
                "quote_asset":"SOL","quote_amount_raw":"12000000000","quote_decimals":9,
                "token_amount_raw":"1000000","token_decimals":0,"program_ids":[],"signers":["A"],
            })
            return {
                "block_time":100,"signature":"buy-a","type":"MARKET_BUY",
                "quote_asset":"SOL","quote_amount_raw":"12000000000","quote_decimals":9,
                "token_amount_raw":"1000000","token_decimals":0,"program_ids":[],
            }
        return None
    a._scan_holder=scan
    out=a.analyze()
    assert out["schema_version"]==2
    assert out["holders"][0]["first_acquisition"]["type"]=="MARKET_BUY"
    assert out["holders"][0]["first_acquisition"]["quote_quantity"]=="12"
    assert out["assessment"]["chain_permission_status"]=="PASS"
    assert out["assessment"]["cluster_status"]=="WALLET_CLUSTER_UNRESOLVED"
    assert out["assessment"]["trading_status"]=="WATCH / WALLET_CLUSTER_UNRESOLVED"


def token2022_profile(extension):
    class RPC:
        endpoint="test";calls=0;cache_hits=0
        def call(self,*args,**kwargs):
            return {"context":{"slot":100}, "value":{
                "executable":False,
                "owner":"TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
                "data":{"parsed":{"type":"mint","info":{
                    "mintAuthority":None,"freezeAuthority":None,"decimals":6,
                    "supply":"1000000","isInitialized":True,"extensions":[extension],
                }}},
            }}
    return WalletClusterAnalyzer("Mint",rpc=RPC(),deep_holders=1).token_profile()


def test_token2022_zero_transfer_fee_with_revoked_authorities_is_inactive_not_risk():
    profile=token2022_profile({
        "extension":"transferFeeConfig",
        "state":{
            "transferFeeConfigAuthority":None,
            "withdrawWithheldAuthority":None,
            "olderTransferFee":{"transferFeeBasisPoints":0,"maximumFee":0},
            "newerTransferFee":{"transferFeeBasisPoints":0,"maximumFee":0},
        },
    })
    assert profile["sensitive_extension_details"][0]["status"]=="INACTIVE"
    assert profile["active_extension_risks"]==[]
    assert profile["risk_flags"]==[]
    a=analyzer();a.token_profile=lambda:profile
    out=a.analyze()
    assert out["assessment"]["chain_permission_status"]=="PASS"


def test_token2022_nonzero_transfer_fee_is_active_risk_even_when_authority_revoked():
    profile=token2022_profile({
        "extension":"transferFeeConfig",
        "state":{
            "transferFeeConfigAuthority":None,
            "withdrawWithheldAuthority":None,
            "olderTransferFee":{"transferFeeBasisPoints":25,"maximumFee":100},
            "newerTransferFee":{"transferFeeBasisPoints":25,"maximumFee":100},
        },
    })
    detail=profile["sensitive_extension_details"][0]
    assert detail["status"]=="ACTIVE_RISK"
    assert "TRANSFER_FEE_ACTIVE_OR_MUTABLE"==detail["reason"]
    assert profile["active_extension_risks"]


def test_token2022_disabled_hook_and_active_delegate_are_distinguished():
    hook=token2022_profile({
        "extension":"transferHook","state":{"authority":None,"programId":None}
    })
    assert hook["sensitive_extension_details"][0]["status"]=="INACTIVE"
    delegate=token2022_profile({
        "extension":"permanentDelegate","state":{"delegate":"So11111111111111111111111111111111111111112"}
    })
    assert delegate["sensitive_extension_details"][0]["status"]=="ACTIVE_RISK"


def test_token2022_transfer_fee_missing_required_fields_stays_unresolved():
    profile=token2022_profile({
        "extension":"transferFeeConfig",
        "state":{"transferFeeConfigAuthority":None},
    })
    detail=profile["sensitive_extension_details"][0]
    assert detail["status"]=="UNRESOLVED"
    assert detail["reason"]=="TRANSFER_FEE_CONFIG_INCOMPLETE"
    a=analyzer();a.token_profile=lambda:profile
    out=a.analyze()
    assert out["assessment"]["chain_permission_status"]=="UNRESOLVED"


def test_token2022_single_older_schedule_with_duplicate_aliases_is_not_complete():
    profile=token2022_profile({
        "extension":"transferFeeConfig",
        "state":{
            "transferFeeConfigAuthority":None,
            "withdrawWithheldAuthority":None,
            "olderTransferFee":{
                "transferFeeBasisPoints":0,
                "basisPoints":0,
                "maximumFee":0,
                "maxFee":0,
            },
        },
    })
    detail=profile["sensitive_extension_details"][0]
    assert detail["status"]=="UNRESOLVED"
    assert detail["reason"]=="TRANSFER_FEE_CONFIG_INCOMPLETE"
    a=analyzer();a.token_profile=lambda:profile
    assert a.analyze()["assessment"]["chain_permission_status"]=="UNRESOLVED"


def test_token2022_transfer_fee_invalid_numeric_fields_stay_unresolved():
    profile=token2022_profile({
        "extension":"transferFeeConfig",
        "state":{
            "transferFeeConfigAuthority":None,
            "withdrawWithheldAuthority":None,
            "olderTransferFee":{"transferFeeBasisPoints":"invalid","maximumFee":"invalid"},
            "newerTransferFee":{"transferFeeBasisPoints":"invalid","maximumFee":"invalid"},
        },
    })
    detail=profile["sensitive_extension_details"][0]
    assert detail["status"]=="UNRESOLVED"
    assert detail["reason"]=="TRANSFER_FEE_CONFIG_INVALID"
    a=analyzer();a.token_profile=lambda:profile
    assert a.analyze()["assessment"]["chain_permission_status"]=="UNRESOLVED"


def test_token2022_transfer_hook_missing_program_id_stays_unresolved():
    profile=token2022_profile({
        "extension":"transferHook",
        "state":{"authority":None},
    })
    detail=profile["sensitive_extension_details"][0]
    assert detail["status"]=="UNRESOLVED"
    assert detail["reason"]=="TRANSFER_HOOK_CONFIG_INCOMPLETE"
    a=analyzer();a.token_profile=lambda:profile
    assert a.analyze()["assessment"]["chain_permission_status"]=="UNRESOLVED"


def test_token2022_sensitive_but_unresolved_config_is_not_upgraded_to_active_risk():
    profile=token2022_profile({
        "extension":"confidentialTransferMint",
        "state":{"autoApproveNewAccounts":False},
    })
    detail=profile["sensitive_extension_details"][0]
    assert detail["status"]=="UNRESOLVED"
    assert profile["active_extension_risks"]==[]
    a=analyzer();a.token_profile=lambda:profile
    out=a.analyze()
    assert out["assessment"]["chain_permission_status"]=="UNRESOLVED"
    assert out["assessment"]["trading_status"]=="WATCH / CHAIN_PERMISSION_UNRESOLVED"


def test_adaptive_scan_deepens_suspicious_counterpart_beyond_initial_prefix():
    a=analyzer()
    a.material_pct=Decimal("20")
    a.deep_holders=2
    a.history_per_holder=12
    a.funding_lookback=8
    a.adaptive_history_per_holder=30
    a.adaptive_funding_lookback=12
    calls=[]
    progress=[]
    a.progress_callback=lambda stage,details:progress.append((stage,dict(details)))
    def scan(h,mapping,top_owners,history_limit=None):
        calls.append((h.owner,history_limit))
        if h.owner=="A" and history_limit==12:
            a._edge("A","D","DIRECT_TOKEN_TRANSFER","tx-adaptive")
        return {"block_time":100,"signature":"first-"+h.owner}
    a._scan_holder=scan
    a._scan_funding=lambda *args,**kwargs:None
    out=a.analyze()
    assert ("A",12) in calls and ("B",12) in calls
    assert ("A",30) in calls
    assert ("D",30) in calls
    assert ("B",30) not in calls
    assert out["coverage"]["scan_mode"]=="ADAPTIVE"
    assert out["coverage"]["adaptive_deepened_owners"]==["A","D"]
    stages=[x[0] for x in progress]
    assert "BASE_READY" in stages
    assert "HOLDERS_READY" in stages
    assert "ADAPTIVE_DEEPEN" in stages
    assert "FINALIZING" in stages

def test_adaptive_scan_deepens_material_unresolved_owner_outside_initial_prefix():
    rows=[
        Holder("ta1","A",200,0,"ORDINARY","test"),
        Holder("ta2","B",150,0,"ORDINARY","test"),
        Holder("ta3","C",100,0,"ORDINARY","test"),
        Holder("ta4","D",80,0,"ORDINARY","test"),
        Holder("ta5","E",70,0,"ORDINARY","test"),
        Holder("ta6","F",60,0,"ORDINARY","test"),
        Holder("ta7","G",50,0,"UNRESOLVED","test"),
    ]
    a=analyzer()
    a.holders=lambda:(1000,0,rows)
    a.deep_holders=2
    a.history_per_holder=12
    a.funding_lookback=8
    a.adaptive_history_per_holder=30
    a.adaptive_funding_lookback=12
    calls=[]
    a._scan_holder=lambda h,m,t,history_limit=None:(calls.append((h.owner,history_limit)) or {"block_time":100,"signature":"first-"+h.owner})
    a._scan_funding=lambda *args,**kwargs:None
    out=a.analyze()
    assert ("G",12) not in calls
    assert ("G",30) in calls
    assert "G" in out["coverage"]["adaptive_deepened_owners"]


@pytest.mark.parametrize("amounts,role,supply,selected", [
    ([100], "ORDINARY", 10000, True),
    ([99], "ORDINARY", 10000, False),
    ([60, 40], "ORDINARY", 10000, True),
    ([1000], "LP", 10000, False),
    ([1000], "CEX", 10000, False),
    ([100], "ORDINARY", 0, False),
])
def test_material_ordinary_owner_history_uses_owner_balance_not_risk_label(amounts,role,supply,selected):
    a=analyzer();a.deep_holders=1
    a.history_per_holder=12;a.adaptive_history_per_holder=30
    rows=[Holder("prefix","PREFIX",200,0,"ORDINARY","fixture")]
    rows += [Holder("target-"+str(i),"TARGET",raw,0,role,"fixture") for i,raw in enumerate(amounts)]
    a.holders=lambda:(supply,0,rows)
    calls=[]
    a._scan_holder=lambda h,m,t,history_limit=None:calls.append((h.owner,history_limit))
    out=a.analyze()
    assert (("TARGET",30) in calls) is selected
    assert ("TARGET" in out["coverage"]["adaptive_deepened_owners"]) is selected
    target=next(h for h in out["holders"] if h["owner"]=="TARGET")
    assert target["deep_scanned"] is selected
    assert target["role"]==role
    assert target["first_acquisition"]["status"]==("UNRESOLVED" if selected else "NOT_SCANNED")
    assert out["edges"]==[] and out["probable_control_clusters"]==[]
    assert out["analysis_completeness"]["status"]=="INCOMPLETE_EVIDENCE"



def test_cex_batch_with_synchronized_buys_is_not_control_cluster():
    a=analyzer()
    a.registry={"normalization_complete":False,
                "addresses":{"HOT":{"role":"CEX","source":"review-fixture"}}}
    def scan(holder,*args):
        if holder.owner in {"A","B"}:
            a.funding.append({"owner":holder.owner,"source":"HOT",
                              "lamports":"5000000","signature":"cex-batch-tx",
                              "block_time":80})
            a.trades.append({"owner":holder.owner,"signature":"buy-"+holder.owner,
                             "block_time":100 if holder.owner=="A" else 101,
                             "direction":"BUY","quote_asset":"SOL",
                             "quote_amount_raw":"100","quote_decimals":9,
                             "program_ids":["DEX"],"signers":[holder.owner]})
        return {"block_time":100,"signature":"first-"+holder.owner}
    a._scan_holder=scan
    report=a.analyze()
    assert report["probable_control_clusters"]==[]
    assert any(x["type"]=="COMMON_FUNDER_CEX" for x in report["shared_infrastructure_exclusions"])
    assert not any(x["type"]=="BATCH_FUNDING" for x in report["edges"])


def test_rpc_secret_never_emitted_in_report():
    a=analyzer()
    secret="SECRET123"
    url="https://example.com/rpc?api-key="+secret
    class AuthRPC:
        endpoint=url
        endpoints=[url,"https://fallback.example.net"]
        endpoint_calls={url:3}
        endpoint_failures={url:1}
        calls=3
        cache_hits=0
    a.rpc=AuthRPC()
    a._scan_holder=lambda *args:None
    report=a.analyze()
    import json
    serialized=json.dumps(report)
    assert secret not in serialized
    assert url not in serialized
    assert report["rpc_endpoint"]=="PRIMARY"
    assert report["coverage"]["rpc_endpoint_calls"]=={"PRIMARY":3}
    assert report["coverage"]["rpc_endpoint_failures"]=={"PRIMARY":1}


def test_rpc_secret_stays_out_of_persisted_latest_and_loader(tmp_path):
    from mission_agent.mission_control.server import ClusterJobManager, _atomic_write_text
    import json
    mint="So11111111111111111111111111111111111111112"
    secret="SECRET123"
    a=analyzer()
    a.mint=mint
    url="https://rpc.example.com/?api-key="+secret
    class AuthRPC:
        endpoint=url
        endpoints=[url]
        endpoint_calls={url:1}
        endpoint_failures={url:0}
        calls=1
        cache_hits=0
    a.rpc=AuthRPC()
    a._scan_holder=lambda *args:None
    report=a.analyze()
    manager=ClusterJobManager(tmp_path/"root")
    report_path=manager.report_root/mint/"latest.json"
    report_path.parent.mkdir(parents=True,exist_ok=True)
    _atomic_write_text(report_path,json.dumps(report,sort_keys=True))
    persisted=report_path.read_text()
    api_payload=json.dumps(manager.latest(mint),sort_keys=True)
    assert secret not in persisted
    assert secret not in api_payload
    assert url not in persisted
    assert url not in api_payload


def test_unknown_batch_with_sync_buy_keeps_cluster_unresolved():
    a=analyzer()
    a.registry={"normalization_complete":True,"addresses":{}}
    def scan(holder,*args):
        if holder.owner in {"A","B"}:
            a.funding.append({"owner":holder.owner,"source":"UNKNOWN",
                              "lamports":"5000000","signature":"same-tx","block_time":80})
            a.trades.append({"owner":holder.owner,"signature":"buy-"+holder.owner,
                             "block_time":100 if holder.owner=="A" else 101,
                             "direction":"BUY","quote_asset":"SOL",
                             "quote_amount_raw":"10","quote_decimals":9,
                             "program_ids":[],"signers":[holder.owner]})
        return {"block_time":100,"signature":"first-"+holder.owner}
    a._scan_holder=scan
    report=a.analyze()
    assert not report["probable_control_clusters"]
    assert report["assessment"]["cluster_status"]=="WALLET_CLUSTER_UNRESOLVED"
    assert "COMMON_FUNDER_UNRESOLVED" in {e["type"] for e in report["edges"]}


def test_authenticated_rpc_endpoint_validator_excludes_unsafe_urls():
    import pytest
    from mission_agent.meme.cluster import SolanaReadOnlyRPC
    for url in (
        "api.example.com/?api-key=SECRET123",
        "http://api.example.com/?api-key=SECRET123",
        "https://api.example.com/ with-space",
        "https://user:SECRET123@api.example.com/rpc",
    ):
        with pytest.raises(ValueError,match="RPC_ENDPOINT_INVALID") as exc:
            SolanaReadOnlyRPC(url,fallback_endpoints=[])
        assert "SECRET123" not in str(exc.value)


def test_material_holder_threshold_aggregates_accounts_by_owner():
    a=analyzer()
    a.registry={"normalization_complete":True,"addresses":{}}
    a.holders=lambda:(1000,0,[
        Holder("ta1","A",6,0,"ORDINARY","test"),
        Holder("ta2","A",6,0,"ORDINARY","test"),
        Holder("ta3","B",5,0,"ORDINARY","test"),
    ])
    a._scan_holder=lambda *args:None
    out=a.analyze()
    assert out["metrics"]["UNRESOLVED_MATERIAL_HOLDER_PCT"]=="1.2000"
    assert out["assessment"]["cluster_status"]=="WALLET_CLUSTER_UNRESOLVED"


def test_adaptive_only_owner_has_scanned_status_even_without_acquisition():
    a=analyzer()
    a.deep_holders=1
    a.history_per_holder=12
    a.adaptive_history_per_holder=30
    a.holders=lambda:(1000,0,[
        Holder("ta1","A",200,0,"ORDINARY","test"),
        Holder("ta2","B",150,0,"UNRESOLVED","test"),
    ])
    a._scan_holder=lambda *args,**kwargs:None
    out=a.analyze()
    assert out["coverage"]["adaptive_deepened_owners"]==["A","B"]
    assert out["holders"][1]["deep_scanned"] is True
    assert out["holders"][1]["first_acquisition"]["status"]=="UNRESOLVED"
    assert out["coverage"]["owners_scanned"]==2


def test_adaptive_only_owner_is_marked_scanned_when_acquisition_found():
    a=analyzer()
    a.deep_holders=1
    a.history_per_holder=12
    a.adaptive_history_per_holder=30
    a.holders=lambda:(1000,0,[
        Holder("ta1","A",200,0,"ORDINARY","test"),
        Holder("ta2","B",150,0,"UNRESOLVED","test"),
    ])
    a._scan_holder=lambda *args,**kwargs:{"block_time":100,"signature":"buy"}
    out=a.analyze()
    assert out["holders"][1]["deep_scanned"] is True
    assert out["holders"][1]["first_acquisition"]["status"]=="CONFIRMED_BOUNDED"


def test_non_boolean_normalization_does_not_publish_strict_metrics():
    for value in ("false","true",1,[True],{"verified":True}):
        a=analyzer()
        a.registry={"normalization_complete":value,"addresses":{}}
        a._scan_holder=lambda *args:None
        out=a.analyze()
        assert out["coverage"]["special_normalization_complete"] is False, value
        assert out["metrics"]["EX_SPECIAL_TOP10_PCT"]=="UNRESOLVED", value


def test_token_normalization_false_overrides_global_true():
    a=analyzer()
    a.registry={"normalization_complete":True,"tokens":{"Mint":{"normalization_complete":False}},"addresses":{}}
    a._scan_holder=lambda *args:None
    out=a.analyze()
    assert out["coverage"]["special_normalization_complete"] is False


def test_transaction_gap_prevents_clean_cluster_assessment():
    a=analyzer()
    a.registry={"normalization_complete":True,"addresses":{}}
    a.holders=lambda:(1000,0,[Holder("ta","A",5,0,"ORDINARY","test")])
    def scan(*args):
        a.tx_errors.append({"signature":"missing","error":"UNAVAILABLE_ON_PUBLIC_RPC"})
    a._scan_holder=scan
    out=a.analyze()
    assert out["assessment"]["cluster_status"]=="WALLET_CLUSTER_UNRESOLVED"
    assert "TRANSACTION_READ_GAPS" in out["coverage"]["gaps"]


def test_bounded_report_exposes_unscanned_owner_and_multi_account_scope():
    a=analyzer()
    a.deep_holders=1
    a.holders=lambda:(1000,0,[
        Holder("ta1","A",200,0,"ORDINARY","test"),
        Holder("ta2","A",100,0,"ORDINARY","test"),
        Holder("ta3","B",50,0,"ORDINARY","test"),
    ])
    a._scan_holder=lambda *args:None
    out=a.analyze()
    assert out["coverage"]["owners_resolved"]==2
    assert out["coverage"]["owners_scanned"]==1
    assert out["coverage"]["owners_not_scanned"]==["B"]
    assert "OWNER_HISTORY_NOT_SCANNED" in out["coverage"]["gaps"]
    assert "MULTIPLE_TOKEN_ACCOUNTS_PER_OWNER" in out["coverage"]["gaps"]
    assert out["coverage"]["scope"]=="BOUNDED_TOP20_ACCOUNTS"


def test_empty_holder_snapshot_cannot_claim_no_material_cluster():
    a=analyzer()
    a.registry={"normalization_complete":True,"addresses":{}}
    a.holders=lambda:(1000,0,[])
    out=a.analyze()
    assert out["assessment"]["cluster_status"]=="WALLET_CLUSTER_UNRESOLVED"
    assert "NO_RESOLVED_HOLDERS" in out["coverage"]["gaps"]


def test_low_materiality_sample_does_not_close_missing_holder_ranks():
    a=analyzer()
    a.registry={"normalization_complete":True,"addresses":{}}
    a.holders=lambda:(1000,0,[Holder("ta","A",5,0,"ORDINARY","test")])
    a._scan_holder=lambda *args:None
    out=a.analyze()
    assert out["assessment"]["cluster_status"]=="WALLET_CLUSTER_UNRESOLVED"
    assert "ELIGIBLE_OWNER_RANKS_INCOMPLETE" in out["coverage"]["gaps"]


def test_null_holder_transaction_is_a_visible_read_gap():
    class NullTxRPC:
        endpoint="test";calls=0;cache_hits=0
        def call(self,method,params,ttl=0):
            if method=="getSignaturesForAddress":return [{"signature":"missing"}]
            if method=="getTransaction":return None
            raise AssertionError(method)
    a=WalletClusterAnalyzer("Mint",rpc=NullTxRPC())
    assert a._scan_holder(Holder("ta","A",5,0,"ORDINARY","test"),{"ta":"A"},{"A"}) is None
    assert a.tx_errors==[{"signature":"missing","phase":"holder","error":"UNAVAILABLE_ON_PUBLIC_RPC"}]


def test_partial_top_account_resolution_prevents_clean_assessment():
    a=analyzer()
    a.registry={"normalization_complete":True,"addresses":{}}
    a.holders=lambda:(1000,0,[Holder("ta","A",5,0,"ORDINARY","test")])
    a._top_accounts_requested=2
    a._scan_holder=lambda *args:None
    out=a.analyze()
    assert "TOP_ACCOUNT_RESOLUTION_GAPS" in out["coverage"]["gaps"]
    assert out["assessment"]["cluster_status"]=="WALLET_CLUSTER_UNRESOLVED"


def test_known_exclusion_top10_aggregates_owner_before_ranking():
    a=analyzer()
    # A's two accounts occupy two raw ranks; owner K must still enter owner Top10.
    rows=[Holder("ta-a1","A",60,0,"ORDINARY","test"),Holder("ta-a2","A",60,0,"ORDINARY","test")]
    rows += [Holder("ta-"+str(i),"owner-"+str(i),50-i,0,"ORDINARY","test") for i in range(10)]
    a.holders=lambda:(10000,0,rows)
    a._scan_holder=lambda *args:None
    out=a.analyze()
    expected=120+sum(50-i for i in range(9))
    assert out["metrics"]["KNOWN_EX_LP_TOP10_PCT"]==f"{expected / 100:.4f}"
    assert out["metrics"]["KNOWN_EX_SPECIAL_TOP10_PCT"]==f"{expected / 100:.4f}"


def test_complete_supply_and_labels_still_require_snapshot_provenance():
    a=analyzer()
    a._snapshot_slots={}
    a.registry={"normalization_complete":True,"addresses":{}}
    a.holders=lambda:(1000,0,[Holder("ta-pool","POOL",500,0,"LP","test"),Holder("ta-a","A",500,0,"ORDINARY","test")])
    a._scan_holder=lambda *args:None
    out=a.analyze()
    assert out["coverage"]["eligible_owner_rank_complete"] is True
    assert out["metrics"]["EX_SPECIAL_TOP10_PCT"]=="UNRESOLVED"
    assert "SNAPSHOT_SLOT_UNRECONCILED" in out["coverage"]["gaps"]
    assert out["metrics"]["EX_LP_TOP10_PCT"]=="UNRESOLVED"


def test_labels_alone_cannot_prove_post_exclusion_holder_ranks():
    a=analyzer()
    a.registry={"normalization_complete":True,"addresses":{}}
    a._scan_holder=lambda *args:None
    out=a.analyze()
    assert out["coverage"]["special_normalization_complete"] is True
    assert out["coverage"]["eligible_owner_rank_complete"] is False
    for name in ("EX_LP_TOP10_PCT","EX_SPECIAL_TOP10_PCT","DEV_LINKED_CLUSTER_PCT","CLUSTER_ADJUSTED_TOP10_PCT"):
        assert out["metrics"][name]=="UNRESOLVED"
    assert "ELIGIBLE_OWNER_RANKS_INCOMPLETE" in out["coverage"]["gaps"]


def snapshot_analyzer(largest_slot=100,account_slot=100):
    from test_meme_holder_ranks import key, MINT
    pool_account,user_account,pool_owner,user_owner=map(key,(700,701,702,703))
    class SnapshotRPC(DummyRPC):
        def __init__(self):self.methods=[]
        def call(self,method,params,ttl=0):
            self.methods.append(method)
            slot=100
            if method=="getTokenSupply":value={"amount":"1000","decimals":0}
            elif method=="getTokenLargestAccounts":
                slot=largest_slot
                value=[{"address":address,"amount":"500","decimals":0} for address in (pool_account,user_account)]
            elif method=="getMultipleAccounts":
                slot=account_slot
                if params[0]==[pool_account,user_account]:
                    value=[{"owner":"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA","executable":False,"data":{"parsed":{"type":"account","info":{"mint":MINT,"owner":owner,"state":"initialized","tokenAmount":{"amount":"500","decimals":0}}}}} for owner in (pool_owner,user_owner)]
                else:value=[{"owner":"11111111111111111111111111111111"} for _ in params[0]]
            else:raise AssertionError(method)
            return {"context":{"slot":slot},"value":value}
    a=analyzer()
    a.mint=MINT
    a._fixture_token_accounts=[pool_account,user_account]
    a.token_profile=lambda:{"status":"OK","program_id":"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA","is_initialized":True,
        "mint_authority":None,"freeze_authority":None}
    a.rpc=SnapshotRPC()
    a.holders=WalletClusterAnalyzer.holders.__get__(a)
    a.registry={"normalization_complete":True,"addresses":{pool_owner:{"role":"LP","source":"fixture"}}}
    a._scan_holder=lambda *args:None
    return a


def test_same_slot_full_supply_closes_exact_exclusion_metric_preconditions():
    a=snapshot_analyzer()
    out=a.analyze()
    assert out["coverage"]["snapshot_slots"]=={"supply":100,"largest_accounts":100,"account_batches":[100,100]}
    assert out["coverage"]["snapshot_consistent"] is True
    assert out["coverage"]["eligible_owner_rank_complete"] is True
    assert out["metrics"]["EX_SPECIAL_TOP10_PCT"]=="50.0000"
    assert a.rpc.methods==["getTokenSupply","getTokenLargestAccounts","getMultipleAccounts","getMultipleAccounts"]


def test_different_finalized_slots_keep_strict_metrics_unresolved():
    for largest,accounts in ((101,100),(100,102),(None,100),(True,100)):
        out=snapshot_analyzer(largest,accounts).analyze()
        assert out["coverage"]["snapshot_consistent"] is False
        assert out["metrics"]["EX_LP_TOP10_PCT"]=="UNRESOLVED"
        assert "SNAPSHOT_SLOT_UNRECONCILED" in out["coverage"]["gaps"]


@pytest.mark.parametrize("account_slot",[101,None,False])
def test_group_and_sample_shares_require_matching_balance_slot(account_slot):
    a=analyzer()
    a._snapshot_slots["account_batches"]=[account_slot,100]
    def scan(h,mapping,top_owners):
        if h.owner=="A":
            a._edge("A","B","DIRECT_TOKEN_TRANSFER","tx1")
            a._edge("A","B","REPEATED_SYNC_BEHAVIOR","tx2")
            a._edge("A","B","COMMON_SIGNER","tx3")
        return {"block_time":100,"signature":"first-"+h.owner}
    a._scan_holder=scan
    out=a.analyze()
    for section in ("confirmed_relation_groups","probable_control_clusters","probable_execution_clusters"):
        group=out[section][0]
        assert group["wallet_balances_raw"]=={"A":"200","B":"150"}
        assert group["combined_raw"]=="350"
        assert group["supply_pct"] is None
    assert out["holders"][0]["supply_pct"] is None
    from mission_agent.meme.cluster import markdown
    text=markdown(out)
    assert "None%" not in text and "UNRESOLVED%" not in text
    for key in ("LARGEST_CONFIRMED_RELATION_GROUP_PCT","LARGEST_PROBABLE_CONTROL_CLUSTER_PCT",
                "LARGEST_PROBABLE_EXECUTION_CLUSTER_PCT","KNOWN_EX_LP_TOP10_PCT",
                "KNOWN_EX_SPECIAL_TOP10_PCT","UNRESOLVED_MATERIAL_HOLDER_PCT","KNOWN_CLUSTER_ADJUSTED_TOP10_PCT"):
        assert out["metrics"][key]=="UNRESOLVED"


@pytest.mark.parametrize("largest_slot",[101,None,True])
def test_top_account_share_cannot_borrow_wallet_slot(largest_slot):
    a=snapshot_analyzer(largest_slot=largest_slot,account_slot=100)
    stages={}
    a._progress=lambda stage,**kw:stages.update({stage:kw})
    out=a.analyze()
    assert stages["HOLDERS_READY"]["raw_top10_resolved_pct"] is None
    assert out["metrics"]["RAW_TOP10_PCT"]=="UNRESOLVED"
    assert out["metrics"]["KNOWN_EX_LP_TOP10_PCT"]=="50.0000"
    assert out["holders"][0]["supply_pct"]=="50.0000"



def test_missing_owner_resolution_does_not_shrink_raw_account_top10():
    a=snapshot_analyzer()
    original=a.rpc.call
    def call(method,params,ttl=0):
        result=original(method,params,ttl)
        if method=="getMultipleAccounts" and params[0]==a._fixture_token_accounts:
            result["value"][0]=None
        return result
    a.rpc.call=call
    out=a.analyze()
    assert out["coverage"]["top_accounts_resolved"]==1
    assert out["metrics"]["RAW_TOP10_PCT"]=="100.00"
    assert "TOP_ACCOUNT_RESOLUTION_GAPS" in out["coverage"]["gaps"]
    assert out["metrics"]["EX_LP_TOP10_PCT"]=="UNRESOLVED"
    assert out["largest_account_sample"]=={
        "source":"SOLANA_FINALIZED_GET_TOKEN_LARGEST_ACCOUNTS","mint":a.mint,
        "slot":100,"decimals":0,
        "accounts":[{"token_account":address,"raw":"500"} for address in a._fixture_token_accounts],
    }


@pytest.mark.parametrize("scope",["overview","full"])
@pytest.mark.parametrize("metadata",["limited","short"])
def test_largest_accounts_remain_available_if_owner_metadata_is_incomplete(scope,metadata):
    a=snapshot_analyzer()
    a.query_scope=scope
    original=a.rpc.call
    def call(method,params,ttl=0):
        if method=="getMultipleAccounts" and metadata=="limited":
            a.rpc.methods.append(method)
            raise RPCError("HTTP_429")
        result=original(method,params,ttl)
        if method=="getMultipleAccounts":
            result["value"]=result["value"][1:]
        return result
    a.rpc.call=call
    result=a.analyze()
    assert result["holders"]==[]
    assert [row["token_account"] for row in result["largest_account_sample"]["accounts"]]==a._fixture_token_accounts
    assert result["metrics"]["RAW_TOP10_PCT"]=="100.00"
    assert "TOP_ACCOUNT_RESOLUTION_GAPS" in result["coverage"]["gaps"]
    assert a.rpc.methods==["getTokenSupply","getTokenLargestAccounts","getMultipleAccounts"]
