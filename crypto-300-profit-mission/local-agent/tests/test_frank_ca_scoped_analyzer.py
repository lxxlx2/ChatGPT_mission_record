"""CA overview and holder drills must stay scoped with source-end history available."""

from base64 import b64encode
from copy import deepcopy
from unittest.mock import Mock

import pytest

from mission_agent.meme.cluster import ACQUISITION_FUNDING_SCOPE, RPCError, RPCJobBudgetExceeded, WalletClusterAnalyzer
from test_meme_owner_account_history import A, B, MINT, T1, T2, TB, TZ, analyzer
from test_meme_holder_ranks import account, key, P
from test_meme_wallet_cluster import snapshot_analyzer
from mission_agent.meme.historical_accounts import canonical_token_account
from mission_agent.meme.holder_ranks import TOKEN_2022_PROGRAM, b58decode32


def test_overview_publishes_narrative_early_without_history_or_independent_holder_reads(monkeypatch):
    events = []
    story = {
        "status": "PARTIAL",
        "story_summary": {"status": "OBSERVED_SOURCE", "items": [{"text": "Project story"}]},
        "evidence": [{"source_url": "https://example.org/story"}],
        "official_recognition": "NO_VERIFIABLE_CLAIM",
    }
    review, rpc = analyzer(
        monkeypatch,
        query_scope="overview",
        exhaust_history=True,
        read_launch_identity=True,
        read_launch_flow=True,
        read_pool_vaults=True,
        audit_holder_binary=True,
        independent_rpc=Mock(side_effect=AssertionError("overview must not reread owners")),
        progress_callback=lambda stage, details: events.append((stage, details)),
    )
    snap_narrative = Mock(return_value=story)
    review.narrative_snapshot = snap_narrative
    review.launch_snapshot = lambda profile: {
        "pump": {"status": "VERIFIED_CHAIN_STATE", "creator": A, "bonding_curve": T1}
    }
    from mission_agent.meme import launch_flow

    collect_launch = Mock(side_effect=AssertionError("overview must not scan opening history"))
    monkeypatch.setattr(launch_flow, "collect_launch_flow", collect_launch)
    review.pool_vault_snapshot = Mock(side_effect=AssertionError("overview must not discover pool vaults"))
    review.special_role_snapshot = Mock(side_effect=AssertionError("overview must not discover all holder roles"))
    report = review.analyze()

    stages = [stage for stage, _ in events]
    detail = dict(events)
    assert stages.index("BASE_READY") < stages.index("NARRATIVE_READY") < stages.index("HOLDERS_READY")
    assert detail["NARRATIVE_READY"]["narrative"]["official_recognition"] == "NO_VERIFIABLE_CLAIM"
    assert detail["NARRATIVE_READY"]["narrative"]["evidence"] == story["evidence"]
    assert detail["HOLDERS_READY"]["top_accounts_resolved"] == 2
    assert detail["HOLDERS_READY"]["raw_top10_resolved_pct"] is None
    assert "LAUNCH_FLOW_READY" not in stages and "launch_flow" not in report
    assert "GLOBAL_OWNER_TOP10_PCT" not in report["metrics"]
    assert report["holder_rankings"]["status"] == "NOT_REQUESTED"
    assert {row["owner"] for row in report["holders"]} == {A, B}
    assert report["query_scope"] == "overview"
    assert report["narrative"] == story
    assert report["coverage"]["history_scan_mode"] == "ON_DEMAND"
    assert report["coverage"]["history_windows"] == []
    assert report["metrics"]["LARGEST_PROBABLE_CONTROL_CLUSTER_PCT"] == "UNRESOLVED"
    assert {"WALLET_HISTORY_ON_DEMAND", "HOLDER_ENUMERATION_ON_DEMAND",
            "LAUNCH_FLOW_ON_DEMAND"} <= set(report["coverage"]["gaps"])
    assert rpc.requests == [] and rpc.history == []
    collect_launch.assert_not_called()
    review.pool_vault_snapshot.assert_not_called()
    review.special_role_snapshot.assert_not_called()
    review.independent_rpc.assert_not_called()


def test_overview_holder_failure_keeps_market_and_mint_identity(monkeypatch):
    overview, rpc = analyzer(monkeypatch, query_scope="overview")
    market = {"status": "OK", "price_usd": "0.002"}
    overview.market_snapshot = Mock(return_value=market)
    overview.holders = Mock(side_effect=RPCError("RPC_RATE_LIMITED"))
    result = overview.analyze()

    assert result["market"] == market and result["token_profile"]["status"] == "OK"
    assert result["holders"] == []
    assert result["holder_rankings"]["status"] == "NOT_REQUESTED"
    assert rpc.requests == [] and rpc.history == []


def test_full_request_reads_opening_and_all_existing_holder_evidence(monkeypatch):
    from mission_agent.meme import launch_flow

    full, rpc = analyzer(monkeypatch, read_launch_identity=True, read_launch_flow=True, exhaust_history=True)
    launch = {"pump": {"status": "VERIFIED_CHAIN_STATE", "creator": A, "bonding_curve": T1}}
    full.launch_snapshot = Mock(return_value=launch)
    flow = {"status": "OK", "dev": {"creator": A}, "summary": {"first_buyers": {"count": 70}}}
    collect = Mock(return_value=flow)
    monkeypatch.setattr(launch_flow, "collect_launch_flow", collect)
    result = full.analyze()

    assert result["launch_flow"] == flow
    assert result["quick_check"]["first_buyers"]["count"] == 70
    assert collect.call_args.args == (MINT, rpc)
    assert collect.call_args.kwargs["launch"] == launch
    assert collect.call_args.kwargs["current_balances"] == {A: 150, B: 850}
    assert result["holder_rankings"]["status"] == "COMPLETE_SNAPSHOT"
    assert any(method == "getProgramAccounts" for method, _ in rpc.requests)
    assert {T1, T2, TZ} <= {address for address, _ in rpc.history}
    assert result["coverage"]["history_scan_mode"] == "SOURCE_END"


@pytest.mark.parametrize("rank_status", ["COMPLETE_SNAPSHOT", "UNAVAILABLE"])
def test_opening_scope_only_reads_bound_launch_and_mint_ranks(monkeypatch, rank_status):
    from mission_agent.meme import launch_flow

    overview, _ = analyzer(monkeypatch, query_scope="overview", read_launch_identity=True)
    overview.launch_snapshot = lambda profile: {
        "pump": {"status": "VERIFIED_CHAIN_STATE", "creator": A, "bonding_curve": T1}
    }
    base = overview.analyze()
    base["ca_job_id"] = "a" * 32
    base["collection_checkpoint"] = {"resume_count": 3}
    original = deepcopy(base)

    opening, rpc = analyzer(monkeypatch, query_scope="opening", opening_base=base)
    opening._holder_ranks = Mock(return_value={
        "requested": True, "status": rank_status, "supply_raw":"25",
        "owners": [{"owner": A, "raw": "25", "role":"ORDINARY"}],
        "metrics": {"GLOBAL_OWNER_TOP10_PCT": "100.0000"} if rank_status == "COMPLETE_SNAPSHOT" else {},
    })
    for method in ("_identity_and_narrative", "_prepare_owner_account_history", "_scan_owner_history",
                   "_scan_funding", "holders", "market_snapshot"):
        setattr(opening, method, Mock(side_effect=AssertionError(method)))

    collect = Mock(return_value={
        "status": "OK", "summary": {"first_buyers": {"count": 7}, "snipers": {"count": 2}},
    })
    monkeypatch.setattr(launch_flow, "collect_launch_flow", collect)
    report = opening.analyze()

    assert report["query_scope"] == "opening"
    assert report["coverage"]["scope"] == "CA_OPENING_ONLY"
    assert report["pool_vaults"]["status"] == "NOT_REQUESTED"
    assert report["special_address_roles"]["status"] == "NOT_REQUESTED"
    assert report["coverage"]["snapshot_observed_at"] == base["observed_at"]
    assert report["coverage"]["history_windows"] == []
    assert "collection_checkpoint" not in report and "ca_job_id" not in report
    assert report["coverage"]["gaps"].count("HOLDER_ENUMERATION_INCOMPLETE") == (rank_status == "UNAVAILABLE")
    assert report["quick_check"]["first_buyers"]["count"] == 7
    assert report["quick_check"]["snipers"]["count"] == 2
    assert collect.call_args.kwargs["launch"] == base["launch_identity"]
    assert collect.call_args.kwargs["prefetch_page_transactions"] is False
    assert collect.call_args.kwargs["prefetch_slot_transactions"] is True
    assert (collect.call_args.kwargs["current_balances"] == {A: 25}) == (rank_status == "COMPLETE_SNAPSHOT")
    if rank_status == "COMPLETE_SNAPSHOT":
        policy = "GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"
        assert report["holder_rankings"]["role_sufficient_top10"]["prefix"][policy] == {
            "owners_scanned": 1, "excluded_owners": [], "blocker": None,
        }
        assert report["metrics"][policy] == "100.0000"
    else:
        assert "role_sufficient_top10" not in report["holder_rankings"]
    assert report["market"] == base["market"] and report["narrative"] == base["narrative"]
    assert base == original
    assert rpc.requests == [] and rpc.history == []


def test_opening_scope_requires_exact_completed_overview_and_is_saved_separately(tmp_path, monkeypatch):
    from mission_agent.mission_control import server

    class FixtureAnalyzer:
        def __init__(self, mint, **kwargs):
            self.mint = mint
            self.kwargs = kwargs

        def analyze(self):
            scope = self.kwargs["query_scope"]
            if scope == "opening":
                base = self.kwargs["opening_base"]
                assert base["query_scope"] == "overview" and base["mint"] == self.mint
                assert self.kwargs["audit_holder_binary"] and self.kwargs["read_pool_vaults"]
            return {"schema_version": 2, "source": "SOLANA_FINALIZED_JSON_RPC", "mint": self.mint,
                    "observed_at": 200, "coverage": {}, "holders": [],
                    "metrics": {}, "assessment": {}, "token_profile": {}, "limitations": []}

    monkeypatch.delenv("MISSION_EVIDENCE_EXPORT_ENABLED", raising=False)
    monkeypatch.setattr(server, "WalletClusterAnalyzer", FixtureAnalyzer)
    manager = server.ClusterJobManager(tmp_path, parallel_ca_scopes=True)
    try:
        with pytest.raises(ValueError, match="INVALID_CA_OVERVIEW_BASE"):
            manager.submit(MINT, scope="opening")
        overview = manager.submit(MINT, scope="overview")["job_id"]
        manager.jobs[overview]["future"].result(timeout=5)
        with pytest.raises(ValueError, match="INVALID_CA_OVERVIEW_BASE"):
            manager.submit(B, scope="opening", base_job_id=overview)
        with pytest.raises(ValueError, match="INVALID_CA_BASE_SCOPE"):
            manager.submit(MINT, scope="opening", base_job_id=overview, owner=A)
        opening = manager.submit(MINT, scope="opening", base_job_id=overview)["job_id"]
        manager.jobs[opening]["future"].result(timeout=5)
        assert manager.get(opening)["status"] == "DONE"
        report = manager.latest(MINT, opening)
        assert report["query_scope"] == "opening" and report["base_job_id"] == overview
        assert manager.latest(MINT)["ca_job_id"] == opening
        assert manager.latest(MINT, overview)["ca_job_id"] == overview
        newer = manager.submit(MINT, scope="overview")["job_id"]
        manager.jobs[newer]["future"].result(timeout=5)
        assert manager.latest(MINT)["ca_job_id"] == newer
        # A stale pointer to an opening from the previous base must be ignored.
        (manager.report_root / MINT / f"opening-{newer}.txt").write_text(opening)
        assert manager.latest(MINT)["ca_job_id"] == newer
        assert "opening" in manager._scope_executors
    finally:
        manager.shutdown()


def test_wallet_scope_reuses_parent_and_scans_only_selected_accounts_to_source_end(monkeypatch):
    base_analyzer, _ = analyzer(monkeypatch, query_scope="full", exhaust_history=True)
    base = base_analyzer.analyze()
    original = deepcopy(base)
    wallet, rpc = analyzer(
        monkeypatch,
        query_scope="wallet",
        focus_owner=A,
        wallet_base=base,
        exhaust_history=True,
    )
    wallet.token_profile = Mock(side_effect=AssertionError("wallet must reuse the bound report"))
    wallet.market_snapshot = Mock(side_effect=AssertionError("wallet must reuse the bound report"))
    wallet.holders = Mock(side_effect=AssertionError("wallet must reuse the bound report"))
    report = wallet.analyze()

    assert base == original
    assert report["query_scope"] == "wallet"
    assert report["focus_owner"] == A
    assert report["wallet_detail"]["owner"] == A
    assert report["wallet_detail"]["deep_scanned"] is True
    assert report["wallet_detail"]["raw"] == "150"
    assert report["wallet_detail"]["balance_observed_at"] == base["observed_at"]
    assert report["wallet_detail"]["first_acquisition"]["signature"] == "oldest"
    requested_addresses = {address for address, _ in rpc.history}
    assert {T1, T2, TZ} <= requested_addresses
    ata=canonical_token_account(A,MINT,P)
    assert requested_addresses <= {T1, T2, TZ, ata}
    assert report["wallet_detail"]["funding"]["status"] == "ACQUISITION_TRANSACTION_UNAVAILABLE"
    assert report["wallet_detail"]["canonical_ata_history"]["address"]==ata
    assert report["wallet_detail"]["canonical_ata_history"]["history_complete"] is False
    assert TB not in requested_addresses
    assert all(window["owner"] == A for window in report["coverage"]["history_windows"])
    assert len(report["coverage"]["owner_account_history"]) == 1
    assert report["coverage"]["snapshot_observed_at"] == base["observed_at"]
    wallet.token_profile.assert_not_called()


def test_wallet_scope_can_drill_a_visible_sample_without_claiming_full_balance(monkeypatch):
    overview, _ = analyzer(monkeypatch, query_scope="overview", exhaust_history=True)
    base = overview.analyze()
    wallet, rpc = analyzer(monkeypatch, query_scope="wallet", focus_owner=A,
                           wallet_base=base, exhaust_history=True)
    report = wallet.analyze()

    assert report["wallet_detail"]["deep_scanned"] is True
    assert report["wallet_detail"]["first_acquisition"]["signature"] == "shared"
    assert report["wallet_detail"]["raw"] is None
    assert report["wallet_detail"]["sample_balance"] == {
        "raw": "100", "slot": 100, "account_count": 1, "supply_pct": "10.0000",
    }
    assert report["coverage"]["owner_account_history"][0]["account_source_status"] == "OBSERVED_TOP20_ACCOUNTS"
    ata=canonical_token_account(A,MINT,P)
    assert {address for address, _ in rpc.history} <= {T1, ata}
    assert report["wallet_detail"]["canonical_ata_history"]["address"]==ata
    assert rpc.requests == []


def test_wallet_scope_rejects_wrong_mint_snapshot():
    with pytest.raises(ValueError, match="WALLET_SCOPE_REQUIRES_BOUND_REPORT"):
        WalletClusterAnalyzer(MINT, rpc=Mock(), query_scope="wallet", focus_owner=A, wallet_base={"mint": B})


def test_narrative_failure_does_not_discard_available_base_evidence(monkeypatch):
    events = []
    review, _ = analyzer(
        monkeypatch, query_scope="overview", progress_callback=lambda stage, details: events.append((stage, details))
    )
    review.narrative_snapshot = Mock(side_effect=ValueError("untrusted source body"))
    report = review.analyze()
    assert report["narrative"]["reason"] == "NARRATIVE_SOURCE_UNAVAILABLE"
    assert report["narrative"]["official_recognition"] == "UNVERIFIED"
    assert dict(events)["NARRATIVE_READY"]["narrative"]["status"] == "UNAVAILABLE"
    assert report["holder_rankings"]["status"] == "NOT_REQUESTED"
    assert report["holders"]


def test_wallet_scope_can_read_small_ranked_owner_without_expanding_other_wallets(monkeypatch):
    small_owner, small_account = key(303), key(5)
    records = [account(1, 301, 100), account(2, 301, 50), account(3, 301, 0),
               account(4, 302, 849), account(5, 303, 1)]
    full, _ = analyzer(monkeypatch, records=records, query_scope="full", exhaust_history=True)
    base = full.analyze()
    assert small_owner not in {r["owner"] for r in base["holders"]}
    assert small_owner in {r["owner"] for r in base["holder_rankings"]["owners"]}

    wallet, rpc = analyzer(monkeypatch, records=records, query_scope="wallet", focus_owner=small_owner,
                           wallet_base=base, windows={small_account: ["opening"]}, times={"opening": 100},
                           exhaust_history=True)
    out = wallet.analyze()

    assert out["wallet_detail"]["raw"] == "1"
    assert out["wallet_detail"]["first_acquisition"]["signature"] == "opening"
    ata=canonical_token_account(small_owner,MINT,P)
    assert {address for address, _ in rpc.history} == {small_account, ata}
    assert out["wallet_detail"]["canonical_ata_history"]["address"]==ata
    assert all(window["owner"] == small_owner for window in out["coverage"]["history_windows"])


@pytest.mark.parametrize("reason", ["SNAPSHOT_SLOT_UNRECONCILED", "SUPPLY_UNAVAILABLE", "SUPPLY_SUM_MISMATCH"])
def test_partial_mint_observations_allow_scoped_drill_without_certifying_total(monkeypatch, reason):
    owner, address = key(303), key(5)
    records = [account(1, 301, 100), account(2, 301, 50), account(3, 301, 0),
               account(4, 302, 849), account(5, 303, 1)]
    full, _ = analyzer(monkeypatch, records=records, query_scope="full", exhaust_history=True)
    base = full.analyze()
    assert owner not in {r["owner"] for r in base["holders"]}
    ranks = base["holder_rankings"]
    ranks.update(status="INCOMPLETE_EVIDENCE", reason=reason, supply_slot=99)
    wallet, rpc = analyzer(monkeypatch, records=records, query_scope="wallet", focus_owner=owner,
                           wallet_base=base, windows={address: ["opening"]}, times={"opening": 100},
                           exhaust_history=True)
    report = wallet.analyze()
    detail = report["wallet_detail"]
    assert detail["sample_balance"] == {"raw":"1", "source":"OBSERVED_MINT_ACCOUNTS",
                                        "slot":ranks["snapshot_slot"], "supply_pct":None}
    assert detail["raw"] is None and detail["supply_pct"] is None
    assert detail["first_acquisition"]["signature"] == "opening"
    assert {a for a, _ in rpc.history} == {address, canonical_token_account(owner, MINT, P)}
    assert all(w["owner"] == owner for w in report["coverage"]["history_windows"])


def test_wallet_funding_reuses_bound_buy_beyond_eight_pages_without_owner_reads(monkeypatch):
    from mission_agent.meme import cluster
    from mission_agent.signals.classifier import classify
    from mission_agent.signals.policy import USDC
    from test_frank_fm import tx

    overview, _ = analyzer(monkeypatch, query_scope="overview", exhaust_history=True)
    base = overview.analyze()
    wallet, rpc = analyzer(monkeypatch, query_scope="wallet", focus_owner=A, wallet_base=base,
                           exhaust_history=True, history_per_holder=1)
    monkeypatch.setattr(cluster, "classify", classify)
    ata = canonical_token_account(A, MINT, P)
    signatures = [f"fixture-{i}" for i in range(11)]
    stored = {}
    for i, signature in enumerate(signatures):
        doc = tx()
        doc.update(slot=100-i, blockTime=1790760000-i)
        doc["transaction"]["signatures"] = [signature]
        keys = doc["transaction"]["message"]["accountKeys"]
        keys[0]["pubkey"] = A
        keys[1]["pubkey"] = T1
        doc["transaction"]["message"]["instructions"][0]["parsed"]["info"]["authority"] = A
        doc["meta"]["postBalances"][0] = doc["meta"]["preBalances"][0] - doc["meta"]["fee"]
        for field in ("preTokenBalances", "postTokenBalances"):
            base_token, quote_token = doc["meta"][field]
            base_token.update(mint=MINT if i in (1, 9, 10) else B, owner=A)
            quote_token.update(mint=USDC, owner=A)
        if i == 10:
            # An even earlier returned body has the wrong signed identity.
            doc["transaction"]["signatures"] = ["some-other-signature"]
        stored[signature] = doc

    def transport(method, params, *, ttl):
        if method == "getSignaturesForAddress":
            address, options = params
            rpc.history.append((address, options))
            assert address in (T1, ata)
            if address == ata:
                return []
            cursor = options.get("before")
            offset = signatures.index(cursor) + 1 if cursor else 0
            return [{"signature": signature, "slot": stored[signature]["slot"]}
                    for signature in signatures[offset:offset + options["limit"]]]
        assert method == "getTransaction"
        rpc.transactions.append(params[0])
        return stored[params[0]]

    rpc.call = transport
    report = wallet.analyze()
    assert rpc.transactions == signatures
    assert report["coverage"]["funding_scope"] == ACQUISITION_FUNDING_SCOPE
    assert report["coverage"]["funding_history_pages"] == 0
    account_window = next(window for window in report["coverage"]["history_windows"] if window["address"] == T1)
    assert account_window["signature_count"] == 11
    assert account_window["stop_reason"] == "PROVIDER_EMPTY_PAGE"
    detail = report["wallet_detail"]
    assert detail["first_acquisition"]["signature"] == signatures[9]
    assert detail["funding"] == {
        "scope": ACQUISITION_FUNDING_SCOPE, "status": "ACQUISITION_TRANSACTION_VERIFIED",
        "unverified_transactions": 0, "evidence": [{
            "source": A, "signature": signatures[9], "slot": 91, "block_time": 1790759991,
            "asset": USDC, "amount_raw": "500000", "decimals": 6, "amount_basis": "WALLET_NET_OUTFLOW",
        }],
    }
    assert report["funding_evidence"] == report["funding_transfers"] == []


@pytest.mark.parametrize("how,quote", [
    ("wrong_pool", "0.004"), ("missing_price", None), ("zero_price", "0"),
    ("rate_limited", None), ("request_cap", None), ("first_good", "0.009"),
])
def test_overview_uses_next_valid_reverse_pool_with_bounded_reads(monkeypatch, how, quote):
    import urllib.error

    from mission_agent.meme.market_parity import GeckoTerminalMarketClient
    from test_meme_market_parity import POOL, QUOTE, Reply, payload

    second, third = key(703), key(704)
    calls = []
    def open_url(request, timeout):
        pool = request.full_url.rpartition("/")[2]
        calls.append(pool)
        raw = payload(reverse=True)
        if pool == POOL and how == "rate_limited":
            raise urllib.error.HTTPError(request.full_url, 429, "fixture", {}, None)
        if pool == POOL and how != "wrong_pool":
            raw["data"]["attributes"]["quote_token_price_usd"] = quote
        elif pool == POOL:
            raw["data"]["attributes"]["address"] = third
        else:
            raw["data"]["id"] = "solana_" + pool
            raw["data"]["attributes"]["address"] = pool
            raw["data"]["attributes"]["quote_token_price_usd"] = (
                None if how == "request_cap" and pool == second else "0.007"
            )
        return Reply(raw)

    events = []
    review, rpc = analyzer(
        monkeypatch, query_scope="overview",
        independent_market_client=GeckoTerminalMarketClient(open_url=open_url, clock=lambda: 200),
        progress_callback=lambda stage, detail: events.append((stage, detail)),
    )
    candidate = lambda p: {"pair_address": p, "base_address": QUOTE, "quote_address": MINT,
                           "target_name": "Fixture " + p[-4:]}
    review.market_snapshot = lambda: {
        "status": "UNAVAILABLE", "reason": "NO_BASE_TOKEN_PAIR", "mint": MINT,
        "chain": "solana", "pool_candidates": [candidate(POOL), candidate(POOL), candidate(second), candidate(third)],
    }
    review.launch_snapshot = lambda profile: {}
    result = review.analyze()
    market = result["market"]
    expected = POOL if how == "first_good" else None if how in {"rate_limited", "request_cap"} else second
    expected_calls = [POOL] if how in {"rate_limited", "first_good"} else [POOL, second]
    assert calls == expected_calls
    assert market.get("reverse_market", {}).get("pool_address") == expected
    if expected:
        assert market["reverse_market"]["price_usd"] == ("0.009" if expected == POOL else "0.007")
        assert market["reverse_market"]["target_orientation"] == "QUOTE"
        assert market["name"] == candidate(expected)["target_name"]
    assert dict(events)["BASE_READY"]["market"] == market
    assert rpc.requests == [] and rpc.history == []


@pytest.mark.parametrize("preset", ["standard", "quick"])
def test_full_job_retains_verified_quote_side_market(monkeypatch, tmp_path, preset):
    from mission_agent.mission_control import server
    from test_meme_holder_ranks import profile
    from test_meme_market_parity import POOL, QUOTE, Reply, payload

    second_pool = key(703)
    candidates = [{"pair_address": pool, "base_address": QUOTE, "quote_address": MINT}
                  for pool in (POOL, second_pool)]
    market = {
        "status": "UNAVAILABLE", "reason": "NO_BASE_TOKEN_PAIR", "chain": "solana",
        "source": "DEXSCREENER_API", "mint": MINT, "pool_candidates": candidates,
    }
    requests = []

    def open_pool(request, timeout):
        pool = request.full_url.rsplit("/", 1)[1]
        requests.append(pool)
        assert pool in (POOL, second_pool)
        response = payload(reverse=True)["data"]
        response["id"] = "solana_" + pool
        response["attributes"]["address"] = pool
        response["attributes"]["quote_token_price_usd"] = None if pool == POOL else "0.007"
        return Reply({"data": response})

    class MarketAnalyzer(WalletClusterAnalyzer):
        def token_profile(self):
            return profile()

        def launch_snapshot(self, profile):
            return {}

        def narrative_snapshot(self, market):
            return {}

        def analyze(self):
            token_profile, _, market, _ = self._identity_and_narrative()
            # The manager still checkpoints and persists the real market result.
            return {
                "schema_version": 2, "source": "SOLANA_FINALIZED_JSON_RPC", "mint": MINT,
                "observed_at": 200, "market": market, "token_profile": token_profile,
                "coverage": {}, "holders": [], "metrics": {}, "assessment": {}, "limitations": [],
            }

    monkeypatch.delenv("MISSION_EVIDENCE_EXPORT_ENABLED", raising=False)
    monkeypatch.setattr(server, "WalletClusterAnalyzer", MarketAnalyzer)
    monkeypatch.setattr(server, "markdown", lambda report: "")
    monkeypatch.setattr(server.SolanaReadOnlyRPC, "call",
                        Mock(side_effect=AssertionError("market fixture must not request RPC")))
    manager = server.ClusterJobManager(tmp_path)
    try:
        manager.market_client.token_snapshot = Mock(return_value=market)
        manager.independent_market_client.open_url = open_pool

        def run(scope, **kwargs):
            job = manager.submit(MINT, scope=scope, **kwargs)
            job_id = job["job_id"]
            manager.jobs[job_id]["future"].result(timeout=5)
            assert manager.get(job_id)["status"] == "DONE"
            return manager.latest(MINT, job_id=job_id)

        base = run("overview") if preset == "standard" else None
        options = {"base_job_id": base["ca_job_id"]} if base else {}
        full = run("full", preset=preset, **options)
        reverse = full["market"]["reverse_market"]
        assert (reverse["pool_address"], reverse["mint"], reverse["quote_address"]) == (second_pool, MINT, QUOTE)
        assert reverse["target_orientation"] == "QUOTE" and reverse["price_usd"] == "0.007"
        assert requests == [POOL, second_pool] * (2 if base else 1)
        if base:
            assert base["market"]["reverse_market"]["pool_address"] == reverse["pool_address"]
            assert full["base_job_id"] == base["ca_job_id"]
        else:
            assert "comparison" not in full["market"]
    finally:
        manager.shutdown()


@pytest.mark.parametrize("gap", [None, "unclassified", "unavailable"])
def test_wallet_pnl_reads_exact_mint_accounts_and_reconciles_two_sided_swaps(monkeypatch, gap):
    from mission_agent.market.sol_usd import WSOL
    from mission_agent.meme import cluster

    overview, _ = analyzer(monkeypatch, query_scope="overview")
    base = overview.analyze()
    base["market"] = {
        "status": "OK", "source": "DEXSCREENER_API", "chain": "solana", "mint": MINT,
        "observed_at": 103, "main_pair": {"base_address": MINT, "quote_address": WSOL, "price_native": "2"},
    }
    times = {"buy": 101, "sell": 102}
    wallet, rpc = analyzer(monkeypatch, query_scope="wallet", focus_owner=A, wallet_base=base,
                           collect_wallet_pnl=True, exhaust_history=True, windows={T2: ["sell", "buy"]}, times=times)
    assert all(row["token_account"] != T2 for row in base["holders"])
    wallet.market_client = Mock()
    previous_call = rpc.call
    reads = []
    rpc.last_read_finished_at = lambda: 104

    def amount(raw):
        return {"accountIndex": 1, "owner": A, "mint": MINT, "programId": P,
                "uiTokenAmount": {"amount": str(raw), "decimals": 0}}

    def local_rpc(method, params, *, ttl=0):
        reads.append((method, params))
        if method == "getTokenAccountsByOwner":
            assert params == [A, {"mint": MINT}, {"encoding": "jsonParsed", "commitment": "finalized"}]
            return {"context": {"slot": 103}, "value": [account(2, 301, 1)]}
        if method == "getTransaction":
            sig = params[0]
            if sig == "sell" and gap == "unavailable":
                return None
            before, after = (0, 2) if sig == "buy" else (2, 1)
            return {"slot": times[sig], "blockTime": times[sig],
                    "transaction": {"signatures": [sig], "message": {"accountKeys": [
                        {"pubkey": A, "signer": True}, {"pubkey": T2, "signer": False}], "instructions": []}},
                    "meta": {"err": None, "preTokenBalances": [amount(before)], "postTokenBalances": [amount(after)]}}
        return previous_call(method, params, ttl=ttl)

    def classified(signature, *_):
        buy = signature == "buy"
        if not buy and gap == "unclassified":
            return {"classification": "UNKNOWN_NEEDS_REVIEW", "trade": None}
        paid = "2000000000"
        return {"classification": "ACTIVE_TRADE", "trade": {
            "mint": MINT, "direction": "BUY" if buy else "SELL", "token_amount_raw": "2" if buy else "1",
            "token_decimals": 0, "quote_asset": "SOL", "quote_amount_raw": paid, "quote_decimals": 9,
            "quote_legs": [{"asset": "SOL", "decimals": 9, "raw_delta": "-" + paid if buy else paid}],
            "route_intermediate_evidence_status": "NO_INTERMEDIATE_TRANSFER_OBSERVED",
        }}

    rpc.call = local_rpc
    monkeypatch.setattr(cluster, "classify", classified)
    result = wallet.analyze()["wallet_detail"]["pnl"]
    assert [row["side"] for row in result["transactions"]] == (["BUY"] if gap else ["BUY", "SELL"])
    assert result["coverage"] == {
        "state": "PARTIAL" if gap else "COMPLETE",
        "scope": "OBSERVED_MINT_ACCOUNT_WINDOWS_AND_CANONICAL_ATA",
        "lifetime_wallet_history_complete": False,
        "closed_noncanonical_account_set": "NOT_ENUMERATED",
        "reference_mark_max_skew_seconds": 300,
        "incomplete_history": False,
        "unclassified_target_movements": int(gap == "unclassified"),
        "unavailable_transactions": int(gap == "unavailable"),
    }
    amounts = [result[field] for field in ("avg_cost", "realized", "unrealized")]
    assert amounts == [None] * 3 if gap else [row["value"] for row in amounts] == ["1"] * 3
    assert result["balance"]["raw"] == "1"
    assert reads[0][0] == "getTokenAccountsByOwner"
    assert {method for method, _ in reads} == {"getTokenAccountsByOwner", "getSignaturesForAddress", "getTransaction"}
    assert {params[0] for method, params in reads if method == "getSignaturesForAddress"} == {
        T1, T2, canonical_token_account(A, MINT, P),
    }
    wallet.market_client.token_snapshot.assert_not_called()


@pytest.mark.parametrize("scope",["overview","full"])
@pytest.mark.parametrize("failure",["rate_limit","missing_context"])
def test_supply_failure_preserves_all_verified_holdings_without_percentages(scope,failure):
    a=snapshot_analyzer()
    a.query_scope=scope
    original=a.rpc.call
    def call(method,params,ttl=0):
        if method=="getTokenSupply" and failure=="rate_limit":
            a.rpc.methods.append(method)
            raise RPCError("HTTP_429")
        response=original(method,params,ttl)
        if method=="getTokenSupply":
            response.pop("context")
        return response
    a.rpc.call=call
    result=a.analyze()
    assert result["supply_raw"]=="0"
    assert "SUPPLY_UNAVAILABLE" in result["coverage"]["gaps"]
    assert [(row["raw"],row["supply_pct"]) for row in result["holders"]]==[("500",None),("500",None)]
    assert result["metrics"]["RAW_TOP10_PCT"] is None
    assert result["largest_account_sample"]["decimals"]==0
    assert a.rpc.methods==["getTokenSupply","getTokenLargestAccounts","getMultipleAccounts","getMultipleAccounts"]


@pytest.mark.parametrize("scope", ["overview", "full"])
@pytest.mark.parametrize("failure,expected", [
    ("HTTP_429", "RATE_LIMITED"),
    ("RPC_RATE_LIMITED", "RATE_LIMITED"),
    ("RPC_FAILED", "SOURCE_UNAVAILABLE"),
    ("invalid_shape", "SOURCE_UNAVAILABLE"),
    ("empty", None),
])
def test_largest_accounts_failure_preserves_other_report_fields(scope, failure, expected, monkeypatch):
    from mission_agent.meme import launch_flow

    review = snapshot_analyzer()
    review.query_scope = scope
    market = {"status": "OK", "price_usd": "0.002"}
    review.market_snapshot = Mock(return_value=market)
    flow = {"status": "OK", "summary": {"first_buyers": {"count": 3}}}
    collect = Mock(return_value=flow)
    monkeypatch.setattr(launch_flow, "collect_launch_flow", collect)
    review.read_launch_flow = scope == "full"
    review.read_launch_identity = scope == "full"
    review.launch_snapshot = Mock(return_value={})
    original = review.rpc.call

    def call(method, params, ttl=0):
        if method != "getTokenLargestAccounts":
            return original(method, params, ttl)
        review.rpc.methods.append(method)
        if failure in {"invalid_shape", "empty"}:
            return {"context": {"slot": 100}, "value": {} if failure == "invalid_shape" else []}
        raise RPCError(failure)

    review.rpc.call = call
    result = review.analyze()

    assert result["supply_raw"] == "1000"
    assert result["market"] == market
    assert result["token_profile"]["status"] == "OK"
    assert result["holders"] == [] and "largest_account_sample" not in result
    assert result["coverage"].get("largest_accounts_source_error") == expected
    assert ("LARGEST_ACCOUNTS_UNAVAILABLE" in result["coverage"]["gaps"]) == (expected is not None)
    assert result["metrics"]["RAW_TOP10_PCT"] == "UNRESOLVED"
    if expected:
        assert result["metrics"]["KNOWN_EX_LP_TOP10_PCT"] == "UNRESOLVED"
    if scope == "full":
        assert result["launch_flow"] == flow
        collect.assert_called_once()
    else:
        collect.assert_not_called()
    assert review.rpc.methods == ["getTokenSupply", "getTokenLargestAccounts"]


def test_largest_accounts_failure_keeps_independently_read_full_ranking():
    review = snapshot_analyzer()
    review._top = Mock(side_effect=RPCError("HTTP_429"))
    ranks = {"requested": True, "status": "COMPLETE_SNAPSHOT",
             "metrics": {"GLOBAL_OWNER_TOP10_PCT": "100.00"}}
    review._holder_ranks = Mock(return_value=ranks)
    result = review.analyze()
    assert result["coverage"]["largest_accounts_source_error"] == "RATE_LIMITED"
    assert result["holder_rankings"] == ranks
    assert result["metrics"]["GLOBAL_OWNER_TOP10_PCT"] == "100.00"


def test_cross_slot_owner_sample_keeps_separately_reconciled_ranks():
    review = snapshot_analyzer(account_slot=102)
    ranks = {"requested": True, "status": "COMPLETE_SNAPSHOT", "snapshot_slot": 100,
             "supply_slot": 100, "metrics": {"GLOBAL_OWNER_TOP10_PCT": "100.00"}}
    review._holder_ranks = Mock(return_value=ranks)
    result = review.analyze()
    assert all(row["supply_pct"] is None for row in result["holders"])
    assert result["metrics"]["KNOWN_EX_LP_TOP10_PCT"] == "UNRESOLVED"
    assert result["metrics"]["RAW_TOP10_PCT"] == "100.00"
    assert result["metrics"]["GLOBAL_OWNER_TOP10_PCT"] == "100.00"


def test_largest_accounts_does_not_swallow_terminal_job_budget():
    review = snapshot_analyzer()
    review._top = Mock(side_effect=RPCJobBudgetExceeded("RPC_JOB_TIME_BUDGET_EXHAUSTED"))
    with pytest.raises(RPCJobBudgetExceeded, match="RPC_JOB_TIME_BUDGET_EXHAUSTED"):
        review.analyze()


def test_largest_account_sample_preserves_every_valid_provider_row_when_supply_is_unavailable():
    a=snapshot_analyzer()
    a.query_scope="overview"
    addresses=[key(number) for number in range(510,537)]
    def call(method,params,ttl=0):
        a.rpc.methods.append(method)
        if method=="getTokenSupply":
            raise RPCError("HTTP_429")
        if method=="getTokenLargestAccounts":
            return {"context":{"slot":101},"value":[
                {"address":address,"amount":str(100+index),"decimals":6} for index,address in enumerate(addresses)
            ]}
        assert method=="getMultipleAccounts" and params[0]==addresses
        return {"context":{"slot":101},"value":[None]*len(addresses)}
    a.rpc.call=call
    result=a.analyze()
    assert result["supply_raw"]=="0"
    assert result["decimals"]==result["largest_account_sample"]["decimals"]==6
    assert [row["token_account"] for row in result["largest_account_sample"]["accounts"]]==addresses
    assert a.rpc.methods==["getTokenSupply","getTokenLargestAccounts","getMultipleAccounts"]


@pytest.mark.parametrize(
    "program,state,extended,variant,conflict",
    [
        (P, 1, False, None, None),
        (TOKEN_2022_PROGRAM, 2, False, None, None),
        (TOKEN_2022_PROGRAM, 1, True, None, None),
        (P, 1, False, "wrong_mint", "TOKEN_ACCOUNT_CONTEXT_INVALID"),
        (P, 1, False, "wrong_program", "TOKEN_ACCOUNT_CONTEXT_INVALID"),
        (P, 0, False, None, "TOKEN_ACCOUNT_CONTEXT_INVALID"),
        (P, 1, False, "malformed_encoding", "TOKEN_ACCOUNT_CONTEXT_INVALID"),
        (P, 1, True, None, "TOKEN_ACCOUNT_CONTEXT_INVALID"),
        (TOKEN_2022_PROGRAM, 1, True, "wrong_marker", "TOKEN_ACCOUNT_CONTEXT_INVALID"),
        (TOKEN_2022_PROGRAM, 1, True, "truncated", "TOKEN_ACCOUNT_CONTEXT_INVALID"),
        (TOKEN_2022_PROGRAM, 1, True, "conflicting_amount", "TOKEN_ACCOUNT_SAME_SLOT_AMOUNT_CONFLICT"),
    ],
)
def test_overview_resolves_binary_holder_fallback_in_original_batch(program, state, extended, variant, conflict):
    review = snapshot_analyzer()
    review.query_scope = "overview"
    profile = review.token_profile()
    review.token_profile = lambda: {**profile, "program_id": program}
    original = review.rpc.call
    token_account, other_account = review._fixture_token_accounts
    owner, other_owner = key(702), key(703)
    raw = bytearray(165)
    raw[:32] = b58decode32(key(1001) if variant == "wrong_mint" else review.mint)
    raw[32:64] = b58decode32(owner)
    raw[64:72] = (499 if variant == "conflicting_amount" else 500).to_bytes(8, "little")
    raw[108] = state
    if extended:
        raw += bytes((1 if variant == "wrong_marker" else 2, 7, 0, 0, 0))  # ImmutableOwner TLV
    declared_space = len(raw)
    if variant == "truncated":
        raw.pop()
    data = "%" if variant == "malformed_encoding" else b64encode(raw).decode("ascii")
    encoded = {"owner": TOKEN_2022_PROGRAM if variant == "wrong_program" else program,
               "executable": False, "space": declared_space, "data": [data, "base64"]}

    def call(method, params, ttl=0):
        response = original(method, params, ttl)
        if method == "getMultipleAccounts" and params[0] == [token_account, other_account]:
            assert params[1] == {"encoding": "jsonParsed", "commitment": "finalized"}
            response["value"][0] = encoded
            response["value"][1]["owner"] = program
        return response

    review.rpc.call = call
    report = review.analyze()
    rows = {row["token_account"]: (row["owner"], row["raw"]) for row in report["holders"]}
    assert rows[other_account] == (other_owner, "500")
    if conflict:
        assert token_account not in rows
        assert report["coverage"]["top_account_context_errors"] == [
            {"reason": conflict, "token_account": token_account, "snapshot_slot": 100},
        ]
        assert "TOP_ACCOUNT_CONTEXT_CONFLICT" in report["coverage"]["gaps"]
    else:
        assert rows[token_account] == (owner, "500")
        assert "TOP_ACCOUNT_CONTEXT_CONFLICT" not in report["coverage"]["gaps"]
    assert review.rpc.methods == ["getTokenSupply", "getTokenLargestAccounts", "getMultipleAccounts", "getMultipleAccounts"]


@pytest.mark.parametrize("binds_sample","valid wrong_vault stale_slot".split())
def test_overview_uses_existing_accounts_to_distinguish_pool_from_wallet(monkeypatch,binds_sample):
    from mission_agent.meme import pool_programs

    view=snapshot_analyzer()
    view.query_scope="overview"
    view.registry={}
    pool_vault,other_vault=view._fixture_token_accounts
    pool_owner=key(702)
    call=view.rpc.call

    def with_pool_metadata(method,params,ttl=0):
        response=call(method,params,ttl)
        if method=="getMultipleAccounts" and pool_owner in params[0]:
            response["value"][0]={"owner":pool_programs.PUMP}
            if binds_sample=="stale_slot": response["context"]["slot"]-=1
        return response

    view.rpc.call=with_pool_metadata
    monkeypatch.setattr(pool_programs,"decode_pool",lambda value,address:{
        "authority":address,"base_mint":view.mint,"quote_mint":key(80),
        "base_vault":other_vault if binds_sample=="wrong_vault" else pool_vault,
    })
    report=view.analyze()
    roles={row["owner"]:row["role"] for row in report["holders"]}
    assert (roles[pool_owner]=="AMM_POOL")== (binds_sample=="valid")
    assert roles[key(703)]=="ORDINARY"
    assert view.rpc.methods==["getTokenSupply","getTokenLargestAccounts","getMultipleAccounts","getMultipleAccounts"]


def test_holders_scope_returns_independent_rank_and_opening_reuses_it(monkeypatch):
    from mission_agent.meme import launch_flow
    overview,_=analyzer(monkeypatch,query_scope="overview")
    base=overview.analyze()
    holder_scope,rpc=analyzer(monkeypatch,query_scope="holders",opening_base=base)
    rank={"requested":True,"status":"COMPLETE_SNAPSHOT","supply_raw":"1000",
          "owners":[{"owner":A,"raw":"150","role":"ORDINARY"},{"owner":B,"raw":"850","role":"ORDINARY"}],
          "metrics":{"GLOBAL_OWNER_TOP10_PCT":"100.0000"}}
    holder_scope._holder_ranks=Mock(return_value=deepcopy(rank))
    never=Mock(side_effect=AssertionError("holder-only must not read opening"))
    monkeypatch.setattr(launch_flow,"collect_launch_flow",never)
    result=holder_scope.analyze()
    assert result["query_scope"]=="holders"
    assert result["coverage"]["scope"]=="CA_HOLDERS_ONLY"
    assert "LAUNCH_FLOW_ON_DEMAND" in result["coverage"]["gaps"]
    assert "HOLDER_ENUMERATION_ON_DEMAND" not in result["coverage"]["gaps"]
    assert result["holder_rankings"]["status"]=="COMPLETE_SNAPSHOT"
    assert "launch_flow" not in result and "quick_check" not in result
    assert rpc.requests==[] and rpc.history==[]
    never.assert_not_called()
    opening,_=analyzer(monkeypatch,query_scope="opening",opening_base=result)
    opening._holder_ranks=Mock(side_effect=AssertionError("opening from holders repeats enumeration"))
    flow={"status":"OK","summary":{"first_buyers":{"count":7}}}
    collect=Mock(return_value=flow)
    monkeypatch.setattr(launch_flow,"collect_launch_flow",collect)
    second=opening.analyze()
    assert second["holder_rankings"]==result["holder_rankings"]
    assert second["coverage"]["snapshot_observed_at"]==base["observed_at"]
    assert second["launch_flow"]==flow
    assert collect.call_args.kwargs["current_balances"]=={A:150,B:850}
    opening._holder_ranks.assert_not_called()


def test_holders_job_survives_failed_opening_and_is_reused_from_bound_overview(tmp_path,monkeypatch):
    from mission_agent.mission_control import server
    from mission_agent.meme.cluster import RPCJobBudgetExceeded
    seen=[]
    class FixtureAnalyzer:
        def __init__(self,mint,**kwargs):
            self.mint,self.kw=mint,kwargs
        def analyze(self):
            scope=self.kw["query_scope"]
            seen.append(scope)
            if scope in {"holders","opening"}:
                assert self.kw["audit_holder_binary"] and self.kw["read_pool_vaults"]
            if scope=="opening":
                assert self.kw["opening_base"]["query_scope"]=="holders"
                raise RPCJobBudgetExceeded("RPC_JOB_WIRE_BUDGET_EXHAUSTED")
            return {"schema_version":2,"source":"SOLANA_FINALIZED_JSON_RPC","mint":self.mint,
                    "observed_at":200,"coverage":{},"holders":[],"metrics":{},"assessment":{},
                    "token_profile":{},"limitations":[],
                    "holder_rankings":{"status":"COMPLETE_SNAPSHOT"} if scope=="holders" else {}}
    monkeypatch.delenv("MISSION_EVIDENCE_EXPORT_ENABLED",raising=False)
    monkeypatch.setattr(server,"WalletClusterAnalyzer",FixtureAnalyzer)
    m=server.ClusterJobManager(tmp_path,parallel_ca_scopes=True)
    try:
        overview=m.submit(MINT,scope="overview")["job_id"]
        m.jobs[overview]["future"].result(timeout=5)
        with pytest.raises(ValueError):
            m.submit(B,scope="holders",base_job_id=overview)
        holder=m.submit(MINT,scope="holders",base_job_id=overview)["job_id"]
        m.jobs[holder]["future"].result(timeout=5)
        assert m.get(holder)["status"]=="DONE"
        assert m.latest(MINT)["ca_job_id"]==holder
        assert m.latest(MINT,overview)["ca_job_id"]==overview
        restored=m.submit(MINT,scope="holders",base_job_id=overview)
        assert restored["job_id"]==holder and restored["status"]=="DONE"
        opening=m.submit(MINT,scope="opening",base_job_id=holder)["job_id"]
        m.jobs[opening]["future"].result(timeout=5)
        assert m.get(opening)["status"]=="ERROR"
        assert m.latest(MINT)["ca_job_id"]==holder
        assert m.latest(MINT,holder)["holder_rankings"]["status"]=="COMPLETE_SNAPSHOT"
        assert seen==["overview","holders","opening"]
        assert "holders" in m._scope_executors
    finally:
        m.shutdown()
    restored=server.ClusterJobManager(tmp_path,parallel_ca_scopes=True)
    try:
        assert restored.latest(MINT)["ca_job_id"]==holder
        assert restored.submit(MINT,scope="holders",base_job_id=overview)["job_id"]==holder
    finally:
        restored.shutdown()
