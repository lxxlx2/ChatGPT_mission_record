from datetime import datetime, timezone
import io
import json
from types import SimpleNamespace
import urllib.error
from urllib.parse import parse_qs, urlsplit

from mission_agent.meme.ca_market_series import CAMarketSeries, report_pool
from mission_agent.meme.holder_ranks import _b58
from mission_agent.meme.narrative import extract_page_claim
from mission_agent.mission_control.server import ClusterJobManager, Handler

MINT, PEER, POOL, OTHER, ACTOR = [_b58(bytes([n])*32) for n in range(1,6)]
SIG = _b58(bytes([3])*64)
JOB = "a"*32
AS_OF = 1796000500
PROFILE = {"status":"OK","is_initialized":True}
REVERSED = {"pair_address":POOL,"base_address":PEER,"quote_address":MINT}
MARKET = {"chain":"solana","mint":MINT,"pool_candidates":[REVERSED]}


def candles(*, base=PEER, quote=MINT):
    return {"meta":{"base":{"address":base},"quote":{"address":quote}},
            "data":{"type":"ohlcv_request_response","attributes":{"ohlcv_list":[
                [AS_OF-100,2,3,1,2.7,80],[AS_OF-400,1,2,1,2,50],
            ]}}}


def event(index, *, receive=True, wallet=ACTOR, pool=POOL, change=None):
    left,right=(PEER,MINT) if receive else (MINT,PEER)
    return {"type":"trade","id":f"solana_event_{index}","attributes":{
        "pool_address":pool,"from_token_address":left,"to_token_address":right,
        "tx_hash":SIG,"tx_from_address":wallet,"kind":"provider-direction-is-ignored",
        "block_timestamp":datetime.fromtimestamp(AS_OF-5,timezone.utc).isoformat(),
        "from_token_amount":"9","to_token_amount":"3","price_from_in_usd":"1.6","price_to_in_usd":"2.1",
        **(change or {}),
    }}


def test_reverse_pool_binds_only_exact_peers_and_candles_use_exact_mint():
    assert report_pool(MINT,PROFILE,MARKET,POOL)==PEER
    assert report_pool(MINT,PROFILE,MARKET,OTHER) is None
    assert report_pool(MINT,{"status":"OK"},MARKET,POOL) is None
    assert report_pool(MINT,PROFILE,{**MARKET,"chain":"eth"},POOL) is None
    assert report_pool(MINT,PROFILE,{**MARKET,"pool_candidates":[REVERSED,{**REVERSED,"base_address":OTHER}]},POOL) is None
    urls=[]
    def source(req,timeout):
        urls.append(req.full_url)
        return io.BytesIO(json.dumps(candles() if "/ohlcv/" in req.full_url else {"data":[
            event(1),event(1),event(2,receive=False,wallet=None),event(3,pool=OTHER),
            event(4),event(4,change={"to_token_amount":"7"}),
        ]}).encode())
    series=CAMarketSeries(open_url=source,clock=lambda:AS_OF,monotonic=lambda:0)
    result=series.read(MINT,POOL,PEER,"5m")
    q=parse_qs(urlsplit(urls[0]).query)
    assert q["token"]==[MINT] and q["currency"]==["usd"] and q["aggregate"]==["5"]
    trades_url=urlsplit(urls[1])
    assert trades_url.path.endswith(f"/pools/{POOL}/trades")
    assert parse_qs(trades_url.query)=={"token":[MINT]}
    assert result["chart"]["rows"]==[[AS_OF-400,"1","2","1","2","50"],[AS_OF-100,"2","3","1","2.7","80"]]
    trades=result["trades"]
    assert [(r["side"],r["quantity"],r["price_usd"]) for r in trades["rows"]]==[
        ("SELL","9","1.6"),("BUY","3","2.1")]
    assert trades["rows"][0]["wallet"] is None
    assert trades["coverage"]["unusable_rows"]==2
    assert trades["coverage"]["scope"]=="FIRST_PAGE_LAST_24H_ONLY"
    assert series.read(MINT,POOL,PEER,"5m")["chart"]["cache"]=="FRESH"
    changed=series.read(MINT,POOL,PEER,"1h")
    assert changed["trades"]["cache"]=="FRESH" and len(urls)==3


def test_stale_keeps_original_clock_and_never_returns_other_pool_data():
    now=[AS_OF]
    urls=[]
    def source(req,timeout):
        url=req.full_url
        urls.append(url)
        if now[0] > AS_OF:
            raise urllib.error.HTTPError(url,429,"rate limit",{},None)
        return io.BytesIO(json.dumps(candles() if "/ohlcv/" in url else {"data":[]}).encode())
    client=CAMarketSeries(open_url=source,clock=lambda:now[0],monotonic=lambda:now[0])
    original=client.read(MINT,POOL,PEER,"5m")
    now[0]+=62
    refresh=client.read(MINT,POOL,PEER,"5m")
    assert refresh["chart"]["status"]==refresh["trades"]["status"]=="STALE"
    assert refresh["chart"]["observed_at"]==original["chart"]["observed_at"]==AS_OF
    assert len(urls)==3
    unseen=client.read(MINT,OTHER,PEER,"5m")
    assert unseen["chart"]["status"]=="UNAVAILABLE" and unseen["chart"]["rows"]==[]
    assert len(urls)==3


def test_mismatched_source_and_bad_candles_do_not_hide_other_sections():
    def source(req,timeout):
        return io.BytesIO(json.dumps(candles(base=OTHER) if "/ohlcv/" in req.full_url else {"data":[event(1)]}).encode())
    client=CAMarketSeries(open_url=source,clock=lambda:AS_OF,monotonic=lambda:0)
    out=client.read(MINT,POOL,PEER,"5m")
    assert out["chart"]["status"]=="UNAVAILABLE"
    assert out["trades"]["status"]=="OK" and len(out["trades"]["rows"])==1


def test_older_candles_page_uses_its_boundary_cache_and_never_reloads_trades():
    requests=[]
    def source(request, timeout):
        url=urlsplit(request.full_url)
        params=parse_qs(url.query)
        requests.append((url.path,params))
        if url.path.endswith("/trades"):
            return io.BytesIO(b'{"data":[]}')
        response=candles()
        cutoff=params.get("before_timestamp",[None])[0]
        if cutoff is not None:
            older=int(cutoff)
            response["data"]["attributes"]["ohlcv_list"]=(
                [[older,2,3,1,2,80],[older+1,2,3,1,2,95]]
                if older==AS_OF-401 else []
            )
        return io.BytesIO(json.dumps(response).encode())

    client=CAMarketSeries(open_url=source,clock=lambda:AS_OF,monotonic=lambda:0)
    latest=client.read(MINT,POOL,PEER,"5m")
    assert latest["chart"]["coverage"]["next_before"]==AS_OF-400
    older=client.read(MINT,POOL,PEER,"5m",before=AS_OF-400)
    assert older["before"]==AS_OF-400 and "trades" not in older
    assert [row[0] for row in older["chart"]["rows"]]==[AS_OF-401]
    assert requests[2][1]["before_timestamp"]==[str(AS_OF-401)]
    assert client.read(MINT,POOL,PEER,"5m",before=AS_OF-400)["chart"]["cache"]=="FRESH"
    last=client.read(MINT,POOL,PEER,"5m",before=AS_OF-401)
    assert last["chart"]["coverage"]["next_before"] is None
    assert sum(path.endswith("/trades") for path,_ in requests)==1


def test_unusable_trade_page_is_unavailable_but_provider_empty_page_is_valid():
    trades = [[event(1, pool=OTHER)]]

    def source(req, timeout):
        payload = candles() if "/ohlcv/" in req.full_url else {"data": trades[0]}
        return io.BytesIO(json.dumps(payload).encode())

    client = CAMarketSeries(open_url=source, clock=lambda: AS_OF, monotonic=lambda: 0)
    result = client.read(MINT, POOL, PEER, "5m")
    assert result["chart"]["status"] == "OK"
    assert result["trades"]["status"] == "UNAVAILABLE"
    assert result["trades"]["reason"] == "SOURCE_UNAVAILABLE_OR_MISMATCH"
    trades[0] = []
    empty = client.read(MINT, POOL, PEER, "5m")["trades"]
    assert empty["status"] == "OK"
    assert empty["rows"] == [] and empty["coverage"]["provider_rows"] == 0


def test_unusable_trade_refresh_does_not_replace_verified_same_pool_cache():
    now = [AS_OF]
    trades = [[event(1)]]

    def source(req, timeout):
        payload = candles() if "/ohlcv/" in req.full_url else {"data": trades[0]}
        return io.BytesIO(json.dumps(payload).encode())

    client = CAMarketSeries(open_url=source, clock=lambda: now[0], monotonic=lambda: now[0])
    original = client.read(MINT, POOL, PEER, "5m")["trades"]
    now[0] += 62
    trades[0] = [event(1), event(1, change={"to_token_amount": "7"})]
    refresh = client.read(MINT, POOL, PEER, "5m")["trades"]
    assert refresh["status"] == "STALE"
    assert refresh["observed_at"] == AS_OF and refresh["rows"] == original["rows"]


def test_dashboard_read_is_bound_to_report_scope_and_same_origin(tmp_path):
    jobs=ClusterJobManager(tmp_path)
    seen=[]
    def read(*args, **kwargs):
        seen.append((args, kwargs))
        return {"pool":args[1]}
    jobs.ca_market_series=SimpleNamespace(read_trades=read)
    saved={"mint":MINT,"ca_job_id":JOB,"query_scope":"overview","token_profile":PROFILE,"market":MARKET}
    jobs.latest=lambda *args,**kwargs:saved
    handler=Handler.__new__(Handler)
    handler._allowed_host=lambda:True
    handler._research_origin=lambda:False
    handler._json=lambda value,code=200:(value,code)
    handler.state=SimpleNamespace(cluster_jobs=jobs)
    handler.path=f"/api/cluster-market-trades?job_id={JOB}&mint={MINT}&pool={POOL}"
    assert handler.do_GET()[1]==403
    handler._research_origin=lambda:True
    assert handler.do_GET()==({"job_id":JOB,"pool":POOL},200)
    assert seen==[((MINT,POOL,PEER),{"refresh":False})]
    base_path=handler.path
    handler.path+="&before=1796000000"
    assert handler.do_GET()[1]==400 and len(seen)==1
    handler.path=base_path+"&refresh=1"
    assert handler.do_GET()[1]==200
    assert seen[-1]==((MINT,POOL,PEER),{"refresh":True})
    handler.path=base_path+"&before=not-a-timestamp"
    assert handler.do_GET()[1]==400
    handler.path=base_path
    handler.path=handler.path.replace(POOL,OTHER)
    assert handler.do_GET()[1]==404
    handler.path=handler.path.replace(OTHER,POOL)
    saved["ca_job_id"]="b"*32
    assert handler.do_GET()[1]==404
    saved["ca_job_id"]=JOB
    saved["query_scope"]="wallet"
    assert handler.do_GET()[1]==404
    handler.path+="&period=1h"
    assert handler.do_GET()[1]==400 and len(seen)==2


def test_chinese_source_is_not_discarded_or_labeled_as_claim():
    raw='<html lang="zh-CN"><title>项目主页</title><p>社区用公开网页训练人工智能模型，内容由项目团队自行说明。</p></html>'.encode()
    result=extract_page_claim(raw,"https://project.example.org/",MINT,AS_OF)
    assert "训练人工智能模型" in result["excerpt"]
    assert result["classification"]=="THIRD_PARTY_CLAIM" and not result["exact_ca_mentioned"]
    assert result["official_recognition"]=="UNVERIFIED"


def test_overview_uses_only_verified_reverse_target_field_and_ignores_wallet_symbol(monkeypatch):
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    selected=[]
    reverse={"status":"OK","source":"GECKOTERMINAL_PUBLIC_API","mint":MINT,"pool_address":POOL,
             "quote_address":PEER,"price_usd":"0.002","response_sha256":"a"*64}
    analyzer=WalletClusterAnalyzer(MINT,rpc=object(),special_registry={},query_scope="overview",
        independent_market_client=SimpleNamespace(pool_snapshot=lambda *args:selected.append(args) or reverse))
    emitted=[]
    monkeypatch.setattr(analyzer,"token_profile", lambda: PROFILE)
    monkeypatch.setattr(analyzer,"launch_snapshot",lambda *args:{})
    monkeypatch.setattr(analyzer,"market_snapshot",lambda:{**MARKET,"reason":"NO_BASE_TOKEN_PAIR",
        "pool_candidates":[{**REVERSED,"target_name":"Token fixture"}]})
    monkeypatch.setattr(analyzer,"narrative_snapshot",lambda *args:{})
    monkeypatch.setattr(analyzer,"_progress",lambda *args,**kwargs:emitted.append((args,kwargs)))
    market=analyzer._identity_and_narrative()[2]
    assert selected==[(MINT,POOL,PEER)]
    assert market["reverse_market"]["price_usd"]=="0.002" and market["name"]=="Token fixture"
    assert emitted[0][0]==("BASE_READY",) and emitted[0][1]["market"]==market
    monkeypatch.setattr(analyzer,"token_profile", lambda: {"status":"UNAVAILABLE","reason":"MINT_ACCOUNT_TYPE_UNVERIFIED"})
    market_calls=[]
    monkeypatch.setattr(analyzer,"market_snapshot",lambda:market_calls.append(True))
    assert analyzer._identity_and_narrative()[2]["status"]=="UNAVAILABLE"
    assert market_calls==[]


def test_explicit_market_refresh_uses_source_boundary_and_preserves_prior_observation():
    now = [AS_OF]
    calls = []
    throttle = [False]

    def source(request, timeout):
        calls.append(request.full_url)
        if throttle[0]:
            raise urllib.error.HTTPError(request.full_url, 429, "fixture throttle", {}, None)
        payload = candles() if "/ohlcv/" in request.full_url else {"data": [event(1)]}
        return io.BytesIO(json.dumps(payload).encode())

    client = CAMarketSeries(open_url=source, clock=lambda: now[0], monotonic=lambda: now[0])
    first = client.read(MINT, POOL, PEER, "5m")
    assert len(calls) == 2 and all(first[k]["source_attempted"] for k in ("chart", "trades"))
    now[0] += 1
    warm = client.read(MINT, POOL, PEER, "5m")
    assert len(calls) == 2
    assert all(warm[k]["cache"] == "FRESH" and warm[k]["source_attempted"] is False for k in ("chart", "trades"))
    assert warm["chart"]["observed_at"] == AS_OF
    refreshed = client.read(MINT, POOL, PEER, "5m", refresh=True)
    assert len(calls) == 4 and refreshed["chart"]["observed_at"] == AS_OF + 1
    assert all(refreshed[k]["source_attempted"] for k in ("chart", "trades"))
    throttle[0] = True
    now[0] += 1
    blocked = client.read(MINT, POOL, PEER, "5m", refresh=True)
    assert len(calls) == 5
    assert blocked["chart"]["source_attempted"] is True and blocked["chart"]["reason"] == "HTTP_429"
    assert blocked["trades"]["source_attempted"] is False and blocked["trades"]["reason"] == "RATE_LIMIT"
    assert all(blocked[k]["status"] == "STALE" and blocked[k]["observed_at"] == AS_OF + 1
               for k in ("chart", "trades"))
    assert blocked["chart"]["rows"] == refreshed["chart"]["rows"]
    assert blocked["trades"]["rows"] == refreshed["trades"]["rows"]
    unseen = client.read(MINT, OTHER, PEER, "5m", refresh=True)
    assert all(unseen[k]["status"] == "UNAVAILABLE" and not unseen[k]["source_attempted"]
               for k in ("chart", "trades"))
    assert len(calls) == 5


def test_market_refresh_http_parameter_is_explicit_and_disallowed_for_historical_pages(tmp_path):
    jobs = ClusterJobManager(tmp_path)
    calls = []
    jobs.ca_market_series = SimpleNamespace(read_trades=lambda *args, **kw: calls.append((args, kw)) or {})
    jobs.latest = lambda *_a, **_k: {"mint": MINT, "ca_job_id": JOB, "query_scope": "overview",
                                    "token_profile": PROFILE, "market": MARKET}
    handler = Handler.__new__(Handler)
    handler._allowed_host = handler._research_origin = lambda: True
    handler._json = lambda value, code=200: code
    handler.state = SimpleNamespace(cluster_jobs=jobs)
    base = f"/api/cluster-market-trades?job_id={JOB}&mint={MINT}&pool={POOL}"
    try:
        for suffix in ("&refresh=0", "&refresh=", "&refresh=1&refresh=1", "&refresh=1&before=1796000000"):
            handler.path = base + suffix
            assert handler.do_GET() == 400
        assert calls == []
        handler.path = base + "&refresh=1"
        assert handler.do_GET() == 200
        assert calls == [((MINT, POOL, PEER), {"refresh": True})]
    finally:
        jobs.shutdown()


def test_explicit_trade_read_uses_only_trades_endpoint_and_preserves_full_provider_page():
    calls = []

    def source(req, timeout):
        calls.append(urlsplit(req.full_url))
        return io.BytesIO(json.dumps({"data": [
            event(index, change={"volume_in_usd": "1000.002333"} if index == 0 else
                  {"volume_in_usd": "-5"} if index == 1 else None)
            for index in range(300)
        ]}).encode())

    series = CAMarketSeries(open_url=source, clock=lambda: AS_OF, monotonic=lambda: 0)
    result = series.read_trades(MINT, POOL, PEER)
    assert "chart" not in result and "period" not in result
    assert len(calls) == 1 and calls[0].path.endswith(f"/pools/{POOL}/trades")
    assert parse_qs(calls[0].query) == {"token": [MINT]}
    trades = result["trades"]
    assert trades["status"] == "OK" and len(trades["rows"]) == 300
    amount_by_id = {row["id"]: row["usd_amount"] for row in trades["rows"]}
    assert amount_by_id["solana_event_0"] == "1000.002333"
    assert amount_by_id["solana_event_1"] is None
    assert amount_by_id["solana_event_2"] is None
    assert trades["coverage"]["has_more"] is True
    assert series.read_trades(MINT, POOL, PEER)["trades"]["cache"] == "FRESH"
    assert len(calls) == 1


def test_trade_route_rejects_legacy_period_and_unbound_or_cross_origin_requests(tmp_path):
    jobs = ClusterJobManager(tmp_path)
    called = []
    jobs.ca_market_series = SimpleNamespace(
        read_trades=lambda *args, **kwargs: called.append((args, kwargs)) or {"pool": args[1]})
    report = {"mint": MINT, "ca_job_id": JOB, "query_scope": "overview",
              "token_profile": PROFILE, "market": MARKET}
    jobs.latest = lambda *args, **kwargs: report
    handler = Handler.__new__(Handler)
    handler._allowed_host = lambda: True
    handler._research_origin = lambda: False
    handler._json = lambda body, status=200: (body, status)
    handler.state = SimpleNamespace(cluster_jobs=jobs)
    path = f"/api/cluster-market-trades?job_id={JOB}&mint={MINT}&pool={POOL}"
    handler.path = path
    assert handler.do_GET()[1] == 403
    handler._research_origin = lambda: True
    assert handler.do_GET() == ({"job_id": JOB, "pool": POOL}, 200)
    handler.path = path + "&refresh=1"
    assert handler.do_GET()[1] == 200
    assert called == [((MINT, POOL, PEER), {"refresh": False}),
                      ((MINT, POOL, PEER), {"refresh": True})]
    for extra in ("&period=5m", "&before=8", "&refresh=false", "&pool=" + OTHER):
        handler.path = path + extra
        assert handler.do_GET()[1] == 400
    handler.path = path.replace(POOL, OTHER)
    assert handler.do_GET()[1] == 404
    handler.path = path
    report["query_scope"] = "wallet"
    assert handler.do_GET()[1] == 404
    assert len(called) == 2


def test_token_avatar_is_bound_to_verified_mint_and_source_without_extra_reads():
    from mission_agent.meme.market import DexScreenerMarketClient
    from mission_agent.meme.narrative import collect_origin
    from mission_agent.meme.token_avatar import report_token_avatar, token_image_url

    def pair(base, quote, liquidity, url):
        return {"chainId": "solana", "baseToken": {"address": base}, "quoteToken": {"address": quote},
                "liquidity": {"usd": liquidity}, "pairAddress": POOL, "info": {"imageUrl": url}}

    foreign = "https://cdn.dexscreener.com/cms/images/theOtherToken"
    image = "https://cdn.dexscreener.com/cms/images/targetToken?width=96&height=96"
    client = DexScreenerMarketClient()
    other_pair = pair(PEER, MINT, 10000, foreign)
    own_pair = pair(MINT, PEER, 200, image)
    reverse = client._snapshot_from_payload(MINT, [other_pair], AS_OF, None)
    market = client._snapshot_from_payload(MINT, [other_pair, own_pair], AS_OF, None)
    assert "token_avatar" not in reverse
    assert report_token_avatar(MINT, PROFILE, market) == {
        "mint": MINT, "url": image, "source": "DEXSCREENER_API"}
    assert report_token_avatar(OTHER, PROFILE, market) is None
    assert report_token_avatar(MINT, {}, market) is None

    calls = []
    cid = "bafkreiae3diu6wznn2vmmojusoq4iam6fdfrql4lswueqbzefocm5qhkmy"

    def already_fetched_source(url):
        calls.append(url)
        return {"status": "OK", "json": {"image": f"ipfs://{cid}/token.png"}, "response_sha256": "a"*64}

    metadata = {"status": "VERIFIED_CHAIN_STATE", "mint": MINT, "uri": f"ipfs://{cid}/metadata.json"}
    origin = collect_origin(MINT, metadata, reverse, fetch_json=already_fetched_source)
    assert len(calls) == 1 and calls[0].endswith("/metadata.json")
    assert report_token_avatar(MINT, PROFILE, reverse, {"origin": origin}) == {
        "mint": MINT, "url": f"https://{cid}.ipfs.4everland.io/token.png", "source": "CHAIN_METADATA_URI"}
    for invalid in (None, "javascript:alert(1)", "https://127.0.0.1/avatar", "https://private.example/avatar",
                    "http://cdn.dexscreener.com/cms/images/targetToken",
                    "https://cdn.dexscreener.com@other.example/cms/images/targetToken"):
        assert token_image_url(invalid) is None


def test_recent_trades_window_is_exact_and_public_continuation_not_full_coverage():
    def when(index, at):
        return event(index,change={"block_timestamp":datetime.fromtimestamp(at,timezone.utc).isoformat()})
    payload={"data":[when(1,AS_OF-86401),when(2,AS_OF-86400),when(3,AS_OF),
                     when(4,AS_OF+1),when(2,AS_OF-86400)],
             "meta":{"next_cursor":"opaque-provider-cursor"}}
    client=CAMarketSeries(open_url=lambda *_args,**_kw:io.BytesIO(json.dumps(payload).encode()),
                          clock=lambda:AS_OF,monotonic=lambda:0)
    result=client.read_trades(MINT,POOL,PEER)["trades"]
    assert result["status"]=="OK"
    assert [r["at"] for r in result["rows"]]==[AS_OF,AS_OF-86400]
    c=result["coverage"]
    assert (c["expired_rows"],c["future_rows"],c["duplicate_rows"],c["unusable_rows"])==(1,1,1,0)
    assert (c["window_start"],c["window_end"])==(AS_OF-86400,AS_OF)
    assert c["has_more"] is True and c["full_coverage_verified"] is False


def test_outside_window_cannot_make_conflicting_id_or_future_only_page_valid():
    from mission_agent.meme.ca_market_series import _parse_trades
    import pytest
    old=event(1,change={"block_timestamp":datetime.fromtimestamp(AS_OF-86401,timezone.utc).isoformat()})
    future=event(2,change={"block_timestamp":datetime.fromtimestamp(AS_OF+1,timezone.utc).isoformat()})
    for bad in [[old,event(1)],[future],[old,event(2,pool=OTHER)]]:
        with pytest.raises(ValueError,match="NO_VERIFIABLE_TRADE_ROWS"):
            _parse_trades({"data":bad},MINT,PEER,POOL,AS_OF)
    rows,coverage=_parse_trades({"data":[old]},MINT,PEER,POOL,AS_OF)
    assert not rows and coverage["expired_rows"]==1 and not coverage["full_coverage_verified"]


def test_overlapping_refresh_retains_older_verified_trade_rows_not_gaps():
    now=[AS_OF]
    def when(index,at):
        return event(index,change={"block_timestamp":datetime.fromtimestamp(at,timezone.utc).isoformat()})
    old=when(1,AS_OF-86400)
    retained=when(2,AS_OF-70)
    shared=when(3,AS_OF-10)
    payload=[{"data":[shared,retained,old]}]
    requests=[]
    def source(req,timeout):
        requests.append(req.full_url)
        return io.BytesIO(json.dumps(payload[0]).encode())
    client=CAMarketSeries(open_url=source,clock=lambda:now[0],monotonic=lambda:now[0])
    first=client.read_trades(MINT,POOL,PEER)["trades"]
    assert len(first["rows"])==3
    now[0]+=65
    payload[0]={"data":[when(4,AS_OF+60),shared]}
    updated=client.read_trades(MINT,POOL,PEER)["trades"]
    assert [r["id"] for r in updated["rows"]]==["solana_event_4","solana_event_3","solana_event_2"]
    assert updated["coverage"]["scope"]=="OVERLAPPING_OBSERVED_24H_PAGES"
    assert updated["coverage"]["retained_rows"]==1 and not updated["coverage"]["full_coverage_verified"]
    assert len(requests)==2
    now[0]+=65
    payload[0]={"data":[when(5,AS_OF+125)]}
    no_overlap=client.read_trades(MINT,POOL,PEER)["trades"]
    assert len(no_overlap["rows"])==1 and no_overlap["coverage"]["scope"]=="FIRST_PAGE_LAST_24H_ONLY"


def test_cross_snapshot_conflict_cannot_be_retained_as_verified():
    now=[AS_OF]
    data=[[event(1),event(2)]]
    client=CAMarketSeries(open_url=lambda *a,**k:io.BytesIO(json.dumps({"data":data[0]}).encode()),
                          clock=lambda:now[0],monotonic=lambda:now[0])
    client.read_trades(MINT,POOL,PEER)
    now[0]+=61
    data[0]=[event(1,change={"to_token_amount":"100"}),event(2),event(3)]
    later=client.read_trades(MINT,POOL,PEER)["trades"]
    assert {r["id"] for r in later["rows"]}=={"solana_event_2","solana_event_3"}
    assert later["coverage"]["cross_snapshot_conflicts"]==1
