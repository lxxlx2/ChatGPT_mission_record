"""Exercise both holder sources through the real CA worker, entirely offline."""
from contextlib import closing
from copy import deepcopy
import hashlib
import socket

import pytest

from mission_agent.meme.cluster import RPCError, WalletClusterAnalyzer
from mission_agent.meme.holder_ranks import INDEXED_HOLDER_METHOD as INDEXED
from mission_agent.meme.job_checkpoint import JobCheckpoint
from mission_agent.mission_control import server
from test_frank_full_reuse import MINT, full, save, service
from test_meme_holder_ranks import account, key, profile


GPA = "getProgramAccounts"
SLOT = 712
SAMPLE = {"token_account": key(91), "owner": key(51), "raw": "613"}


def overview(jobs, letter="a"):
    return save(jobs, letter * 32, "overview", 100, token_profile=profile(), holders=[SAMPLE],
                supply_raw="1000", decimals=0, coverage={"snapshot_slots": {"supply": SLOT}})


def page(cursor=False, slot=SLOT):
    raw = 387 if cursor else 613
    return {"mint": MINT, "slot": slot, "sortBy": "balance_desc", "pageKey": None if cursor else "next",
            "holders": [{"holder": key(92 if cursor else 91), "owner": key(52 if cursor else 51),
                         "balanceRaw": str(raw)}]}


def fallback(slot=SLOT):
    rows = [account(91, 51, 613), account(92, 52, 387)]
    for row in rows:
        row["account"]["data"]["parsed"]["info"]["mint"] = MINT
    return {"context": {"slot": slot}, "value": rows}


@pytest.fixture
def sources(monkeypatch):
    # This fixture models two reads (index and GPA) from one provider.
    # The independent public fallback is exercised below with a third reply.
    monkeypatch.setenv("SOLANA_RPC_PUBLIC_FALLBACK", "0")
    calls, replies = [], {INDEXED: [], GPA: []}

    def read(self, method, params, *, ttl=0):
        calls.append((method, deepcopy(params)))
        if method in replies:
            result = replies[method].pop(0)
            if isinstance(result, str):
                raise RPCError(result)
            return result
        if method == "getTokenSupply":
            return {"context": {"slot": SLOT}, "value": {"amount": "1000", "decimals": 0}}
        if method == "getTokenLargestAccounts":
            return {"context": {"slot": SLOT}, "value": [{"address": key(91), "amount": "613", "decimals": 0}]}
        if method == "getMultipleAccounts":
            values = [fallback()["value"][0]["account"] if addr == key(91) else None for addr in params[0]]
            return {"context": {"slot": params[1].get("minContextSlot", SLOT)}, "value": values}
        if method == "getSignaturesForAddress":
            return []
        pytest.fail(f"unexpected method {method}")

    monkeypatch.setattr(socket.socket, "connect", lambda *_: pytest.fail("external connection"))
    monkeypatch.setattr(server.SolanaReadOnlyRPC, "call", read)
    monkeypatch.setattr(WalletClusterAnalyzer, "token_profile", lambda _: dict(profile(), decimals=0))
    monkeypatch.setattr(WalletClusterAnalyzer, "launch_snapshot", lambda *_: {})
    monkeypatch.setattr(WalletClusterAnalyzer, "market_snapshot", lambda _: {"status": "UNAVAILABLE"})
    monkeypatch.setattr(WalletClusterAnalyzer, "narrative_snapshot", lambda *_: {})
    # Independent vault and contract checks are outside this source adapter.
    monkeypatch.setattr(WalletClusterAnalyzer, "special_role_snapshot", lambda *_: {})
    monkeypatch.setattr(WalletClusterAnalyzer, "pool_vault_snapshot", lambda *_: {})
    return calls, replies


@pytest.mark.parametrize("primary,backup,retry", [
    ("HTTP_429", "HTTP_429", INDEXED),
    ("RPC_RATE_LIMITED", "HTTP_503", INDEXED),
    ("TimeoutError", "RPC_-32601", INDEXED),
    ("RPC_-32601", "HTTP_429", GPA),
    ("RPC_-32601", "URLError", GPA),
])
def test_full_holder_failure_resume_only_unfinished_reads(service, sources, primary, backup, retry):
    start, queued = service
    calls, replies = sources
    jobs = start()
    parent = overview(jobs)
    original = jobs.report_root / "_jobs" / (parent[0] + ".json")
    job = full(jobs, parent)["job_id"]
    replies[INDEXED].append(primary)
    replies[GPA].append(backup)
    jobs._run(job)
    assert jobs.get(job)["status"] == "PAUSED"
    assert jobs.get(job)["resume_available"] and not jobs.latest(MINT, job)
    assert jobs.latest(MINT, parent[0])["holders"] == [SAMPLE]
    assert [m for m, _ in calls] == ["getTokenSupply", "getTokenLargestAccounts",
                                     "getMultipleAccounts", "getMultipleAccounts", INDEXED, GPA]
    prefix = len(calls)
    with closing(JobCheckpoint(jobs.checkpoint_root, job, readonly=True)) as cp:
        before = cp.meta["started_at"]
        preserved = [cp.entries[i] for i in range(4)]
    replies[retry].extend([page(), page(True)] if retry == INDEXED else [fallback()])
    restarted = start("rotated")
    assert full(restarted, parent)["job_id"] == job
    assert full(restarted, parent)["job_id"] == job
    restarted._run(job)
    result = restarted.latest(MINT, job)
    assert restarted.get(job)["status"] == "DONE"
    assert result["observed_at"] == before
    assert result["base_report_sha256"] == hashlib.sha256(original.read_bytes()).hexdigest() == parent[1]
    ranks = result["holder_rankings"]
    assert ranks["status"] == "COMPLETE_SNAPSHOT" and ranks["snapshot_slot"] == SLOT
    assert [(r["owner"], r["raw"]) for r in ranks["owners"]] == [(key(51), "613"), (key(52), "387")]
    assert calls[prefix] == calls[4 if retry == INDEXED else 5]
    assert [m for m, _ in calls[prefix:] if m in (INDEXED, GPA)] == (
        [INDEXED, INDEXED] if retry == INDEXED else [GPA])
    assert [m for m, _ in calls].count("getTokenSupply") == 1
    with closing(JobCheckpoint(restarted.checkpoint_root, job, readonly=True)) as cp:
        assert [cp.entries[i] for i in range(4)] == preserved
        assert cp.db.execute("select count(*) from source_errors").fetchone()[0] == 2
    assert full(start("another"), parent)["status"] == "DONE"
    assert queued == [job, job]


@pytest.mark.parametrize("backup,expected", [(fallback(), "COMPLETE_SNAPSHOT"),
                                               ("RPC_-32601", "UNAVAILABLE")])
def test_supported_fallback_and_permanent_unavailability_are_reusable(service, sources, backup, expected):
    start, queued = service
    calls, replies = sources
    jobs = start()
    parent = overview(jobs)
    replies[INDEXED].append("HTTP_429" if isinstance(backup, dict) else "RPC_-32601")
    replies[GPA].append(backup)
    job = full(jobs, parent)["job_id"]
    jobs._run(job)
    assert jobs.get(job)["status"] == "DONE"
    assert jobs.latest(MINT, job)["holder_rankings"]["status"] == expected
    assert full(start("new"), parent)["job_id"] == job
    assert queued == [job]
    assert [m for m, _ in calls if m in replies] == [INDEXED, GPA]


def test_paginated_child_keeps_first_page_while_resuming_another_failure(service, sources):
    start, _ = service
    calls, replies = sources
    jobs = start()
    parent = overview(jobs)
    replies[INDEXED].extend(["HTTP_429", page(), "HTTP_503", page(True)])
    replies[GPA].append("HTTP_429")
    job = jobs.submit(MINT, scope="holders", base_job_id=parent[0])["job_id"]
    for i in range(3):
        if i:
            jobs = start(f"new{i}")
            jobs.resume(job, MINT)
        jobs._run(job)
        if i != 2:
            assert jobs.get(job)["status"] == "PAUSED"
            assert jobs.latest(MINT, parent[0])["holders"] == [SAMPLE]
    assert [m for m, _ in calls if m in replies] == [INDEXED, GPA, INDEXED, INDEXED, INDEXED]
    assert calls[2] == calls[0] and calls[3] == calls[4]
    assert calls[4][1]["pageKey"] == "next"
    result = jobs.latest(MINT, job)
    assert result["holder_rankings"]["total_raw"] == "1000"
    assert result["holder_rankings"]["source_page_count"] == 2


def test_no_repeat_of_permanent_backup_after_second_interruption(service, sources):
    start, _ = service
    calls, replies = sources
    jobs = start()
    parent = overview(jobs)
    replies[INDEXED].extend(["HTTP_503", "HTTP_429", page(), page(True)])
    replies[GPA].append("RPC_-32601")
    for i in range(3):
        manager = start(str(i))
        job = full(manager, parent)["job_id"]
        manager._run(job)
        assert manager.get(job)["status"] == ("PAUSED" if i < 2 else "DONE")
    assert [m for m, _ in calls if m in replies] == [INDEXED, GPA, INDEXED, INDEXED, INDEXED]
    assert manager.latest(MINT, job)["holder_rankings"]["snapshot_slot"] == SLOT


def test_overview_largest_receipt_anchors_without_supply_and_prevents_stale_shares(service, sources):
    start, _ = service
    calls, replies = sources
    jobs = start()
    receipt = dict(source="SOLANA_FINALIZED_GET_TOKEN_LARGEST_ACCOUNTS", mint=MINT, slot=SLOT, decimals=0,
                   accounts=[dict(token_account=key(91), raw="613")])
    parent = save(jobs, "d"*32, "overview", 115, token_profile=profile(), holders=[SAMPLE],
                  supply_raw="0", decimals=0, largest_account_sample=receipt,
                  coverage={"snapshot_slots": {"largest_accounts": SLOT}})
    replies[INDEXED].extend(["HTTP_503", page(), page(True)])
    replies[GPA].append("HTTP_429")
    job = jobs.submit(MINT, scope="holders", base_job_id=parent[0])["job_id"]
    jobs._run(job)
    assert calls[0][0] == INDEXED and calls[0][1]["slot"] == SLOT
    assert jobs.get(job)["status"] == "PAUSED"
    second = start("new")
    second.resume(job, MINT)
    second._run(job)
    report = second.latest(MINT, job)
    assert report["largest_account_sample"] == receipt
    assert report["holders"] == [SAMPLE]
    ranks = report["holder_rankings"]
    assert ranks["reason"] == "SUPPLY_UNAVAILABLE" and ranks["top20_reconciled"] is True
    assert all(row["supply_pct"] == "UNRESOLVED" for row in ranks["owners"])
    assert [r["raw"] for r in ranks["owners"]] == ["613", "387"]


def legacy(jobs, replies, monkeypatch, error="HTTP_429"):
    """Build an old DONE with an actual failed source receipt followed by successful history."""
    from mission_agent.meme.job_checkpoint import CheckpointRPC

    def old(self, method, params, *, ttl=0):
        return self.checkpoint.invoke("rpc", method, [params], {"ttl": ttl},
                                      lambda: self.rpc.call(method, params, ttl=ttl))

    parent = overview(jobs)
    replies[INDEXED].append("RPC_-32601")
    replies[GPA].append(error)
    key_id = full(jobs, parent)["job_id"]
    with monkeypatch.context() as old_code:
        old_code.setattr(CheckpointRPC, "call", old)
        jobs._run(key_id)
    report, digest = jobs._saved_job_report_with_digest(key_id)
    assert report["holder_rankings"]["status"] == "UNAVAILABLE"
    return parent, report, digest


@pytest.mark.parametrize("slot", [SLOT, SLOT + 1001])
def test_legacy_holders_can_only_be_recovered_explicitly_under_the_exact_full(service, sources, monkeypatch, slot):
    start, queued = service
    calls, replies = sources
    jobs = start()
    parent, old, digest = legacy(jobs, replies, monkeypatch)
    old_id = old["ca_job_id"]
    original = jobs.checkpoint_root / (old_id + ".sqlite")
    raw = original.read_bytes()
    calls.clear()
    assert full(jobs, parent)["job_id"] == old_id and not calls
    request = dict(scope="holders", base_job_id=old_id, base_report_sha256=digest)
    with pytest.raises(ValueError):
        jobs.submit(MINT, scope="holders", base_job_id=old_id)
    with pytest.raises(ValueError):
        jobs.submit(MINT, **dict(request, base_report_sha256=parent[1]))
    replies[GPA].extend(["HTTP_429", fallback(slot)])
    child = jobs.submit(MINT, **request)["job_id"]
    assert jobs.submit(MINT, **request)["job_id"] == child
    jobs._run(child)
    assert jobs.get(child)["status"] == "PAUSED"
    assert jobs.latest(MINT, old_id) == old
    restarted = start("rotated")
    assert restarted.submit(MINT, **request)["job_id"] == child
    restarted._run(child)
    report = restarted.latest(MINT, child)
    assert report["base_job_id"] == old_id and report["base_report_sha256"] == digest
    assert report["holder_recovery"]["requested_slot"] == SLOT
    assert report["holder_rankings"]["snapshot_slot"] == slot
    if slot != SLOT:
        assert report["holder_rankings"]["status"] != "COMPLETE_SNAPSHOT"
        assert all(row["supply_pct"] == "UNRESOLVED" for row in report["holder_rankings"]["owners"])
        assert not report["holders"] and not report.get("supply_raw") and not report.get("market")
    else:
        assert report["holder_rankings"]["status"] == "COMPLETE_SNAPSHOT"
        assert report["holders"] == old["holders"]
    assert [m for m, _ in calls if m != "getMultipleAccounts"] == [GPA, GPA]
    assert calls[0] == calls[1] and calls[1][1][1]["minContextSlot"] == SLOT
    assert restarted.latest(MINT, old_id) == old and original.read_bytes() == raw
    assert full(restarted, parent)["job_id"] == old_id
    assert restarted.submit(MINT, **request)["job_id"] == child
    assert queued == [old_id, child, child]
    for scope in ("opening", "full", "holders"):
        with pytest.raises(ValueError):
            restarted.submit(MINT, scope=scope, base_job_id=child)


@pytest.mark.parametrize("failure", ["permanent", "no_journal", "damaged"])
def test_legacy_recovery_cannot_be_inferred_from_report_status_or_without_source_evidence(
        service, sources, monkeypatch, failure):
    start, queued = service
    calls, replies = sources
    jobs = start()
    parent, old, digest = legacy(jobs, replies, monkeypatch,
                                  "RPC_-32601" if failure == "permanent" else "HTTP_429")
    key_id = old["ca_job_id"]
    original = jobs.checkpoint_root / (key_id + ".sqlite")
    if failure == "no_journal":
        original.unlink()
    if failure == "damaged":
        original.write_bytes(b"not SQLite")
    calls.clear()
    with pytest.raises(ValueError):
        start("new").submit(MINT, scope="holders", base_job_id=key_id, base_report_sha256=digest)
    assert jobs.latest(MINT, key_id) == old and not calls and queued == [key_id]


def test_historical_holder_link_requires_parent_slot_and_is_terminal():
    from mission_agent.mission_control.ca_latest import _linked
    parent = dict(mint=MINT, query_scope="full", coverage={"snapshot_slots": {"supply": SLOT}},
                  ca_job_id="a"*32)
    recovery = dict(mint=MINT, query_scope="holders", ca_job_id="b"*32, base_job_id="a"*32,
                    base_report_sha256="e"*64, coverage={"scope": "CA_HOLDERS_ONLY"})
    for invalid in (None, True, {}, {"requested_slot": SLOT}, {"requested_slot": SLOT+1, "try_index": True}):
        assert not _linked(dict(recovery, holder_recovery=invalid), parent, "e"*64)
    recovery["holder_recovery"] = dict(requested_slot=SLOT, try_index=False)
    assert _linked(recovery, parent, "e"*64)
    child = dict(parent, base_job_id="b"*32, base_report_sha256="f"*64)
    assert not _linked(child, recovery, "f"*64)


def test_recovery_with_independently_verified_supply_keeps_only_new_snapshot():
    from mission_agent.meme.pool_holder_roles import recovered_holder_report
    base = dict(mint=MINT, supply_raw="120", market={"stale": True}, holders=[{"raw": "120"}],
                decimals=6, _holder_retry={"requested_slot": SLOT})
    ranks = dict(mint=MINT, source="SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS",
                 provider="SOLANA_PUBLIC_MAINNET", same_slot_mint=True, decimals=6,
                 snapshot_slot=SLOT+1, supply_slot=SLOT+1, supply_raw="100", total_raw="100",
                 status="COMPLETE_SNAPSHOT", owners=[dict(raw="100", supply_pct="100.0000")])
    child = recovered_holder_report(base, deepcopy(ranks), 100)
    assert child["supply_raw"] == "100" and child["holder_rankings"] == ranks
    assert child["coverage"]["snapshot_slots"] == {"supply": SLOT+1, "holder_rankings": SLOT+1}
    assert not child["holders"] and "market" not in child and base["supply_raw"] == "120"
    for change in (dict(mint=key(66)), dict(supply_slot=SLOT), dict(same_slot_mint=False), dict(total_raw="98")):
        child = recovered_holder_report(base, dict(deepcopy(ranks), **change), 100)
        assert child["holder_rankings"]["status"] == "INCOMPLETE_EVIDENCE"
        assert child["holder_rankings"]["owners"][0]["supply_pct"] == "UNRESOLVED"
        assert "supply_raw" not in child


def test_venue_opening_cannot_replace_sibling_or_mint_launch():
    from mission_agent.mission_control.ca_latest import _linked, child_pointer
    root = "e"*32
    parent = dict(mint=MINT, ca_job_id=root, query_scope="overview", coverage={})
    one, two = key(78), key(79)
    assert len({child_pointer("opening", root, x) for x in [None, one, two]}) == 3
    flow = dict(address=one, opening_scope="POOL", status="OK")
    report = dict(mint=MINT, base_job_id=root, base_report_sha256="b"*64, query_scope="opening",
                  coverage={}, opening_pool=one, launch_flow=flow)
    assert _linked(report, parent, "b"*64)
    for bad in (dict(opening_pool=two), dict(opening_pool=MINT), dict(launch_flow={}),
                dict(launch_flow=dict(flow, opening_scope="MINT"))):
        assert not _linked(dict(report, **bad), parent, "b"*64)


def test_public_gpa_failure_preserves_read_prefix_across_rotated_key(service, sources, monkeypatch):
    monkeypatch.setenv("SOLANA_RPC_PUBLIC_FALLBACK", "1")
    start, queued = service
    calls, replies = sources
    jobs = start()
    parent = overview(jobs)
    job = full(jobs, parent)["job_id"]
    replies[INDEXED].append("RPC_-32601")
    replies[GPA].extend(["HTTP_429", "HTTP_429"])
    jobs._run(job)
    assert jobs.get(job)["status"] == "PAUSED"
    assert jobs.get(job)["resume_available"] and not jobs.latest(MINT, job)
    assert [m for m, _ in calls][-4:] == [INDEXED, GPA, "getMultipleAccounts", GPA]
    assert calls[-3] == calls[-1]
    count = len(calls)
    replies[GPA].append(fallback())
    second = start("rotated")
    assert full(second, parent)["job_id"] == job
    second._run(job)
    assert second.get(job)["status"] == "DONE"
    assert calls[count] == calls[count-1]
    assert [m for m, _ in calls[count+1:]] == ["getMultipleAccounts"]*2 + ["getSignaturesForAddress"]*2
    ranks = second.latest(MINT, job)["holder_rankings"]
    assert ranks["provider"] == "SOLANA_PUBLIC_MAINNET" and ranks["status"] == "COMPLETE_SNAPSHOT"
    assert [r["raw"] for r in ranks["owners"]] == ["613", "387"]
    assert queued == [job, job]
