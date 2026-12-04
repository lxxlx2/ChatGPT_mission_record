"""Exercise the Mint reader and report projections with newly constructed evidence."""
from copy import deepcopy
from threading import Lock

import pytest

from mission_agent.meme.cluster import WalletClusterAnalyzer, saved_report_permissions
from mission_agent.meme.holder_ranks import LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM, _b58
from mission_agent.mission_control.server import ClusterJobManager

MINT = _b58(bytes(range(16, 48)))
AUTHORITY = _b58(bytes(range(64, 96)))
CLOSE = "mintCloseAuthority"
NONTRANSFER = {"extension": "nonTransferable"}
OPAQUE = {"extension": "unparseableExtension"}
OMITTED = object()


def close(value):
    return {"extension": CLOSE, "state": {"closeAuthority": value}}


def mint_value(extensions, *, program=TOKEN_2022_PROGRAM, space=310, mint_authority=None, supply="8937002"):
    info = {"decimals": 5, "supply": supply, "isInitialized": True,
            "mintAuthority": mint_authority, "freezeAuthority": None}
    if extensions is not OMITTED:
        info["extensions"] = extensions
    return {"owner": program, "executable": False,
            "data": {"space": space, "parsed": {"type": "mint", "info": info}}}


def analyzer_for(value, scope="overview"):
    class LocalMintReader:
        endpoint = "fixture"
        calls = 0
        cache_hits = 0

        def call(self, method, params, ttl):
            assert (method, params) == ("getAccountInfo", [MINT, {"encoding": "jsonParsed", "commitment": "finalized"}])
            self.calls += 1
            return {"context": {"slot": 73601}, "value": value}

    return WalletClusterAnalyzer(MINT, rpc=LocalMintReader(), query_scope=scope)


@pytest.mark.parametrize(("extensions", "expected", "reason"), [
    ([close(AUTHORITY)], "RISK", "MINT_CLOSE_AUTHORITY_ACTIVE"),
    ([close(None)], "PASS", "MINT_CLOSE_AUTHORITY_REVOKED"),
    ([{"extension": CLOSE, "state": {}}], "UNRESOLVED", "MINT_CLOSE_AUTHORITY_UNVERIFIED"),
    ([{"extension": CLOSE, "state": {"unrelated": {"closeAuthority": None}}}], "UNRESOLVED", "MINT_CLOSE_AUTHORITY_UNVERIFIED"),
    ([close("")], "UNRESOLVED", "MINT_CLOSE_AUTHORITY_UNVERIFIED"),
    ([close("bad")], "UNRESOLVED", "MINT_CLOSE_AUTHORITY_UNVERIFIED"),
    ([close({"key": AUTHORITY})], "UNRESOLVED", "MINT_CLOSE_AUTHORITY_UNVERIFIED"),
    ([{"extension": "transferHook", "state": {"unrelated": {"authority": None, "programId": None}}}],
     "UNRESOLVED", "TRANSFER_HOOK_CONFIG_INCOMPLETE"),
    ([NONTRANSFER], "RISK", "NON_TRANSFERABLE"),
    ([OPAQUE], "UNRESOLVED", "EXTENSION_UNPARSEABLE"),
    ([{"extension": "nonTransferableAccount"}], "UNRESOLVED", "EXTENSION_NOT_ASSESSED"),
    ([{"extension": "futureTransferHook", "state": {"authority": None, "programId": None}}], "UNRESOLVED", "EXTENSION_NOT_ASSESSED"),
    ([{}], "UNRESOLVED", "EXTENSION_UNPARSEABLE"),
    ([None], "UNRESOLVED", "EXTENSION_UNPARSEABLE"),
    (OMITTED, "UNRESOLVED", "EXTENSION_LIST_UNVERIFIED"),
    ([], "UNRESOLVED", "EXTENSION_LIST_UNVERIFIED"),
    ({"partial": True}, "UNRESOLVED", "EXTENSION_LIST_UNVERIFIED"),
])
def test_new_mint_states(extensions, expected, reason):
    profile = analyzer_for(mint_value(extensions)).token_profile()
    assert profile["status"] == "OK" and profile["supply_raw"] == "8937002"
    assert profile["chain_permission_status"] == expected
    assert [row["reason"] for row in profile["sensitive_extension_details"]] == [reason]


@pytest.mark.parametrize("program,extensions,space", [
    (LEGACY_TOKEN_PROGRAM, OMITTED, 82), (TOKEN_2022_PROGRAM, OMITTED, 82),
    (TOKEN_2022_PROGRAM, [{"extension": "metadataPointer", "state": {"authority": AUTHORITY}}], 234),
    (TOKEN_2022_PROGRAM, [{"extension": "tokenMetadata", "state": {"mint": MINT, "updateAuthority": AUTHORITY}}], 316),
])
def test_base_or_metadata_only_has_no_transfer_control(program, extensions, space):
    profile = analyzer_for(mint_value(extensions, program=program, space=space)).token_profile()
    assert profile["chain_permission_status"] == "PASS"
    assert not profile["sensitive_extension_details"]
    assert profile["mint_close_authority_excluded"] is True


@pytest.mark.parametrize("supply", ["0", "987654"])
def test_retained_close_permission_independent_of_outstanding_supply(supply):
    profile = analyzer_for(mint_value([close(AUTHORITY)], supply=supply)).token_profile()
    assert profile["active_extension_risks"][0]["reason"] == "MINT_CLOSE_AUTHORITY_ACTIVE"
    assert profile["supply_raw"] == supply and profile["mint_close_authority_excluded"] is False


@pytest.mark.parametrize("extensions,expected", [
    ([close(None)], True), ([OPAQUE], False), (OMITTED, False),
    ([close(None), OPAQUE], False), ([NONTRANSFER], True),
])
def test_supply_bracket_requires_known_absence_or_revocation(extensions, expected):
    profile = analyzer_for(mint_value(extensions)).token_profile()
    assert profile["mint_close_authority_excluded"] is expected


@pytest.mark.parametrize("scope", ["overview", "full"])
@pytest.mark.parametrize("value,expected,active,gaps", [
    (None, "UNRESOLVED", set(), set()),
    (mint_value([close(None)]), "PASS", set(), set()),
    (mint_value([NONTRANSFER, close(AUTHORITY), OPAQUE]), "RISK", {"NON_TRANSFERABLE", "MINT_CLOSE_AUTHORITY_ACTIVE"}, {"EXTENSION_UNPARSEABLE"}),
    (mint_value([{"extension": "opaqueNewControl"}], mint_authority=AUTHORITY),
     "RISK", set(), {"EXTENSION_NOT_ASSESSED"}),
])
def test_reader_preview_and_final_report_agree(scope, value, expected, active, gaps):
    analyzer = analyzer_for(value, scope)
    manager = object.__new__(ClusterJobManager)
    manager.lock = Lock()
    manager.jobs = {"fresh-job": {"mint": MINT, "status": "RUNNING"}}
    analyzer.progress_callback = lambda stage, details: manager._set_progress("fresh-job", stage, details)
    # Exercise the real Mint read, progress events and final assessment. Every
    # other source is explicitly local and any extra RPC call fails the test.
    analyzer.launch_snapshot = lambda profile: {}
    analyzer.market_snapshot = lambda: {}
    analyzer.narrative_snapshot = lambda market: {}
    analyzer.holders = lambda: (8937002, 5, [])
    analyzer.pool_vault_snapshot = lambda market: {}
    report = analyzer.analyze()
    preview = manager.jobs["fresh-job"]["preview"]
    profile = report["token_profile"]
    assessment = report["assessment"]
    assert analyzer.rpc.calls == 1
    assert preview["chain_permission_status"] == profile["chain_permission_status"] == assessment["chain_permission_status"] == expected
    assert preview["token_program"] == profile.get("token_program")
    for rows in (preview["active_extension_risks"], profile.get("active_extension_risks", []), assessment["active_extension_risks"]):
        assert {row["reason"] for row in rows} == active
    for rows in (preview["unresolved_extension_risks"], profile.get("unresolved_sensitive_extensions", []), assessment["unresolved_extension_risks"]):
        assert {row["reason"] for row in rows} == gaps


@pytest.mark.parametrize("names,details,expected,active,gaps", [
    ([CLOSE], [], "UNRESOLVED", set(), {"MINT_CLOSE_AUTHORITY_UNVERIFIED"}),
    ([CLOSE, "nonTransferable", "unparseableExtension"], [], "RISK", {"NON_TRANSFERABLE"}, {"MINT_CLOSE_AUTHORITY_UNVERIFIED", "EXTENSION_UNPARSEABLE"}),
    ([], [], "UNRESOLVED", set(), {"EXTENSION_LIST_UNVERIFIED"}),
    (["metadataPointer"], [], "PASS", set(), set()),
    (["metadataPointer"], 7, "UNRESOLVED", set(), {"EXTENSION_LIST_UNVERIFIED"}),
    (None, [{"name": CLOSE, "config": {"state": {"closeAuthority": AUTHORITY}}}],
     "RISK", {"MINT_CLOSE_AUTHORITY_ACTIVE"}, {"EXTENSION_LIST_UNVERIFIED"}),
])
def test_saved_reports_recover_only_recorded_facts(names, details, expected, active, gaps):
    report = {"mint": MINT, "assessment": {"chain_permission_status": "PASS", "cluster_status": "KEEP"},
              "token_profile": {"token_program": "SPL Token-2022", "status": "OK", "extensions": names,
                                "mint_authority": None, "freeze_authority": None,
                                "sensitive_extension_details": details}}
    original = deepcopy(report)
    view = saved_report_permissions(report)
    assert report == original
    assert view["assessment"]["cluster_status"] == "KEEP"
    assert view["assessment"]["chain_permission_status"] == view["token_profile"]["chain_permission_status"] == expected
    assert {r["reason"] for r in view["assessment"]["active_extension_risks"]} == active
    assert {r["reason"] for r in view["assessment"]["unresolved_extension_risks"]} == gaps
    assert saved_report_permissions(view) == view
