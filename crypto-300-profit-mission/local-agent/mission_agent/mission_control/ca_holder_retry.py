"""Manual recovery of a first-page holder interruption in an immutable legacy full report."""
from contextlib import closing
import sqlite3

from ..meme.holder_ranks import INDEXED_HOLDER_METHOD, valid_enumeration_query
from ..meme.job_checkpoint import JobCheckpoint, CheckpointError, _TRANSIENT, _interrupted_index
from ..signals.runtime_io import read_confined_file_bytes


def recovery_plan(manager, report):
    """Only a recorded failed holder read may authorize the separate child."""
    if report.get("query_scope") != "full" or not isinstance(report.get("holder_rankings"), dict):
        return None
    ranks = report["holder_rankings"]
    if ranks.get("status") != "UNAVAILABLE" or ranks.get("owners") or ranks.get("accounts"):
        return None
    try:
        with closing(JobCheckpoint(manager.checkpoint_root, report["ca_job_id"], readonly=True)) as cp:
            meta = cp.meta
            if (meta["status"] != "DONE" or meta["query_scope"] != "full"
                    or meta["started_at"] != report["collection_checkpoint"]["source_epoch_started_at"]
                    or any(meta.get(k) != report.get(k) for k in ("mint", "base_job_id", "base_report_sha256"))):
                return None
            for index in range(len(cp.entries)):
                item = cp.entries[index]
                req = item["request"]
                if req["channel"] != "rpc" or req["operation"] != "getProgramAccounts":
                    continue
                params = req["args"][0]
                if not valid_enumeration_query(params):
                    continue
                cfg = params[1]
                slot = cfg.get("minContextSlot")
                profile = report["token_profile"]
                supply_at_slot = (slot == report["coverage"]["snapshot_slots"].get("supply") or (
                    profile.get("status") == "OK" and slot == profile.get("slot")
                    and profile.get("supply_raw") == report.get("supply_raw")
                    and profile.get("decimals") == report.get("decimals")))
                if (item["outcome"] != "ERROR" or not slot or not supply_at_slot
                        or report["token_profile"]["program_id"] != params[0]
                        or cfg["filters"][-1]["memcmp"]["bytes"] != report["mint"]):
                    return None
                retry_index = _interrupted_index(cp.entries, index, params)
                if item["response"]["code"] not in _TRANSIENT and not retry_index:
                    return None
                # A pre-index report can now request the original bank. Do
                # not repeat a permanent index error or an indexed page.
                previous = cp.entries[index - 1] if index else None
                indexed = bool(previous and previous["request"]["operation"] == INDEXED_HOLDER_METHOD)
                if indexed and previous["outcome"] != "ERROR":
                    return None
                return {"requested_slot": slot, "try_index": retry_index or not indexed}
    except (OSError, sqlite3.Error, CheckpointError, TypeError, ValueError, KeyError, IndexError, AttributeError):
        return None


def pointer(parent_id):
    return f"recover-holders-{parent_id}.txt"


def existing_child(manager, query, mint):
    """Reopening the full report after a restart continues this exact pending child."""
    try:
        raw = read_confined_file_bytes(manager.checkpoint_root, (), pointer(query["base_job_id"]), max_bytes=32)
    except FileNotFoundError:
        return None
    key = raw.decode("ascii")
    job = manager.jobs.get(key)
    if not job or job["status"] not in {"QUEUED", "RUNNING"}:
        saved = manager._saved_job_report(key)
        job = manager._restored_job(saved) if saved else manager._paused_job(key)
    else:
        job = manager._public_job(job)
    if (not job or job.get("mint") != mint or job.get("preset", "standard") != "standard"
            or any(job.get(k) != v for k, v in query.items())):
        raise ValueError("CA_JOB_NOT_RESUMABLE")
    if job["status"] in {"QUEUED", "RUNNING", "DONE"}:
        return job
    return manager._resume_locked(key, mint)
