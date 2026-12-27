"""Exercise the wallet worker with saved parent reports and a throttled, offline transport."""
from contextlib import closing
import json
from urllib.error import HTTPError

import pytest

from mission_agent.meme.historical_accounts import canonical_token_account
from mission_agent.meme.job_checkpoint import JobCheckpoint
from test_frank_ca_rpc_rotation import MINT, NEW, OLD, manager_for
from test_frank_ca_scoped_resume import offline_rpc, response
from test_frank_report_selection import save
from test_meme_holder_ranks import P, account, key


BALANCE = "getTokenAccountsByOwner"
HISTORY = "getSignaturesForAddress"


@pytest.mark.parametrize("interrupted", [BALANCE, HISTORY])
def test_wallet_throttling_preserves_parent_and_only_retries_missing_suffix(tmp_path, monkeypatch, interrupted):
    owner, address = key(301), key(21)
    ata = canonical_token_account(owner, MINT, P)
    current = account(21, 301, 137)
    current["account"]["data"]["parsed"]["info"]["mint"] = MINT
    balance_params = [owner, {"mint": MINT}, {"encoding": "jsonParsed", "commitment": "finalized"}]
    wire = []

    def transport(request, **_):
        body = json.loads(request.data)
        method, params = body["method"], body["params"]
        wire.append((request.full_url, method, params))
        if request.full_url == OLD and method == interrupted:
            raise HTTPError(request.full_url, 429, "fixture", {}, None)
        if method == BALANCE:
            return response({"context": {"slot": 145}, "value": [current]})
        assert method == HISTORY
        return response([])

    offline_rpc(monkeypatch, transport)
    args = dict(scope="wallet", owner=owner, base_job_id="a"*32)
    first = manager_for(tmp_path, OLD, monkeypatch)
    try:
        parent, digest = save(first, args["base_job_id"], "overview", 101,
                              token_profile={"status": "OK", "program_id": P},
                              supply_raw="200", decimals=0,
                              holders=[dict(owner=owner, token_account=address, raw="123", role="ORDINARY")])
        job_id = first.submit(MINT, **args)["job_id"]
        first.jobs[job_id]["future"].result(timeout=10)
        paused = first.get(job_id)
        assert paused["status"] == "PAUSED" and paused["resume_available"]
        assert first.latest(MINT, job_id) is None
        successful = [(OLD, BALANCE, balance_params)] if interrupted == HISTORY else []
        prefix = len(successful)
        assert wire[:prefix] == successful
        failed_params = wire[prefix][2]
        assert wire[prefix:] == [(OLD, interrupted, failed_params)] * 6
        with closing(JobCheckpoint(first.checkpoint_root, job_id, readonly=True)) as cp:
            assert len(cp.entries) == prefix + 1 and cp.entries[-1]["outcome"] == "ERROR"
            assert cp.entries[-1]["response"]["code"] == "HTTP_429"
            saved_prefix = list(cp.entries)[:prefix]
            assert OLD not in str(cp.meta) + str(cp.entries[-1])
        # A newer report for this CA must not replace the paused job's parent.
        save(first, "b"*32, "overview", 150)
    finally:
        first.shutdown()

    second = manager_for(tmp_path, NEW, monkeypatch)
    try:
        assert second.get(job_id)["resume_available"]
        assert second.resume(job_id, MINT)["job_id"] == job_id
        second.jobs[job_id]["future"].result(timeout=10)
        assert second.get(job_id)["status"] == "DONE"
        report = second.latest(MINT, job_id)
        assert (report["base_job_id"], report["base_report_sha256"]) == (parent, digest)
        assert report["focus_owner"] == owner and report["coverage"]["snapshot_observed_at"] == 101
        assert second.latest(MINT)["ca_job_id"] == "b"*32
        with closing(JobCheckpoint(second.checkpoint_root, job_id, readonly=True)) as cp:
            assert list(cp.entries)[:prefix] == saved_prefix
            assert cp.db.execute("SELECT count(*) FROM source_errors").fetchone()[0] == 1
        checkpoint = report["collection_checkpoint"]
        assert checkpoint["replayed_logical_reads"] == prefix and checkpoint["resume_count"] == 1
        assert checkpoint["reserved_wire_attempts"] == len(wire)
        suffix = wire[prefix + 6:]
        assert suffix[0] == (NEW, interrupted, failed_params)
        if interrupted == BALANCE:
            assert suffix[0] == (NEW, BALANCE, balance_params)
            history = suffix[1:]
        else:
            history = suffix
        assert len(history) == 2 and {params[0] for _, _, params in history} == {address, ata}
        assert all(url == NEW and method == HISTORY for url, method, _ in history)
        pnl = report["wallet_detail"]["pnl"]
        assert pnl["balance"]["raw"] == "137" and pnl["balance"]["slot"] == 145
        assert not pnl["coverage"]["incomplete_history"]
        assert all(pnl[field] is None for field in ("avg_cost", "realized", "unrealized"))
        reused = second.submit(MINT, **args)
        assert reused["status"] == "DONE" and reused["job_id"] == job_id
    finally:
        second.shutdown()
