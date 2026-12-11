import hashlib
import json

import pytest

from mission_agent.mission_control.server import ClusterJobManager


MINT = "C" * 44
OWNER = "A" * 44
PARENT = "1" * 32
WALLET = "2" * 32


def persist(root, job, **fields):
    report = {
        "ca_job_id": job, "schema_version": 2, "source": "SOLANA_FINALIZED_JSON_RPC",
        "mint": MINT, "observed_at": 20, "coverage": {}, "holders": [{"owner": OWNER}],
        "metrics": {}, "assessment": {}, "token_profile": {}, "limitations": [], **fields,
    }
    raw = json.dumps(report).encode()
    jobs = root / "_jobs"
    jobs.mkdir(exist_ok=True)
    (jobs / f"{job}.json").write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    marker = {"version": 1, "status": "DONE", "ca_job_id": job, "mint": report["mint"], "report_sha256": digest}
    (jobs / f"{job}.done.json").write_text(json.dumps(marker))
    return digest


@pytest.mark.parametrize("defect", [None, "missing_marker", "changed_bytes", "wrong_owner", "wrong_parent",
                                    "wrong_snapshot", "old_version", "wrong_scope", "wrong_mint", "bad_pointer"])
def test_only_exact_committed_wallet_snapshot_survives_restart(tmp_path, monkeypatch, defect):
    manager = ClusterJobManager(tmp_path)
    root = manager.report_root
    digest = persist(root, PARENT, query_scope="opening")
    query = {"focus_owner": OWNER, "base_job_id": PARENT, "base_report_sha256": digest,
             "wallet_pnl_version": 3, "query_scope": "wallet"}
    mismatches = {
        "wrong_owner": {"focus_owner": "B" * 44}, "wrong_parent": {"base_job_id": "9" * 32},
        "wrong_snapshot": {"base_report_sha256": "a" * 64}, "old_version": {"wallet_pnl_version": 2},
        "wrong_scope": {"query_scope": "full"}, "wrong_mint": {"mint": "D" * 44},
    }
    persist(root, WALLET, **{**query, **mismatches.get(defect, {})})
    folder = root / MINT
    folder.mkdir()
    (folder / f"wallet-{PARENT}-{OWNER}.txt").write_text(".." if defect == "bad_pointer" else WALLET)
    if defect == "missing_marker":
        (root / "_jobs" / f"{WALLET}.done.json").unlink()
    if defect == "changed_bytes":
        with (root / "_jobs" / f"{WALLET}.json").open("ab") as report:
            report.write(b" ")
    queued = []
    monkeypatch.setattr(manager, "_queue_job_locked", queued.append)
    result = manager.submit(MINT, scope="wallet", base_job_id=PARENT, owner=OWNER)
    if defect is None:
        assert result["job_id"] == WALLET
        assert result["status"] == "DONE"
        assert result["restored_from_saved_report"] is True
        assert result["base_report_sha256"] == digest
        assert not queued
    else:
        assert result["job_id"] != WALLET and result["status"] == "QUEUED"
        assert queued[0]["job_id"] == result["job_id"]
