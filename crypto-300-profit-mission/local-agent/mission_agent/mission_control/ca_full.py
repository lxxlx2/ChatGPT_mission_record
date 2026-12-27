"""Resolve manual full diligence for one immutable parent, never for a mint alone."""
import sqlite3
from urllib.parse import parse_qs

from ..meme.job_checkpoint import CheckpointError, JobCheckpoint
from ..signals.runtime_io import read_confined_file_bytes, valid_epoch_seconds
from .ca_latest import _linked, valid_parent
from .ca_saved import done_marker


_INVALID = "CA_JOB_NOT_RESUMABLE"


def _pointer(base_id, preset):
    return f"full-{base_id}-{preset}.txt"


def remember(manager, write, job):
    # Written only at submission, never on worker completion. A late worker
    # cannot redirect either the original parent or a more recent submission.
    path = manager.checkpoint_root / _pointer(job["base_job_id"], job["preset"])
    write(path, job["job_id"])


def _archived_identity(manager, key, mint):
    """A committed report can outlive its journal. Do not infer a missing preset."""
    marker = done_marker(manager, key)
    if not marker or marker["mint"] != mint:
        return None
    saved = manager._saved_job_report_with_digest(key)
    if not saved or saved[0].get("query_scope") != "full":
        return None
    report = saved[0]
    provenance = report.get("collection_checkpoint")
    context = report.get("assessment_history_context")
    if not isinstance(provenance, dict) or not isinstance(context, dict):
        return None
    started = provenance.get("source_epoch_started_at")
    if not valid_epoch_seconds(started):
        return None
    return dict(job_id=key, mint=mint, query_scope="full", preset=context.get("current_preset"),
                created_at=marker.get("job_created_at", started), started_at=started,
                base_job_id=report.get("base_job_id"), base_report_sha256=report.get("base_report_sha256"),
                status="DONE")


def _legacy_identities(manager, mint):
    root = manager.checkpoint_root
    seen = set()
    if root.exists():
        for path in root.iterdir():
            if path.suffix != ".sqlite" or not manager._valid_job_id(path.stem):
                continue
            # Inspect just the metadata. An unrelated corrupt journal cannot
            # disable all other tokens. Indexed tasks never use this fallback.
            try:
                meta = JobCheckpoint.read_identity(root, path.stem)
            except (OSError, CheckpointError, sqlite3.Error, ValueError, TypeError):
                continue
            seen.add(path.stem)
            yield meta
    for path in (manager.report_root / "_jobs").glob("*.done.json"):
        key = path.name.removesuffix(".done.json")
        if key not in seen and manager._valid_job_id(key):
            archived = _archived_identity(manager, key, mint)
            if archived:
                yield archived


def _identity(manager, mint, parent, preset):
    """Before the parent index existed, checkpoints already carried the link."""
    root = manager.checkpoint_root
    try:
        raw = read_confined_file_bytes(root, (), _pointer(parent, preset), max_bytes=32)
    except FileNotFoundError:
        candidates = [meta for meta in _legacy_identities(manager, mint)
                      if meta.get("query_scope") == "full" and meta.get("base_job_id") == parent
                      and meta.get("preset") == preset]
        if not all(valid_epoch_seconds(row.get("created_at")) for row in candidates):
            raise ValueError(_INVALID)
        candidates.sort(key=lambda row: row["created_at"], reverse=True)
        if len(candidates) > 1 and candidates[0]["created_at"] == candidates[1]["created_at"]:
            raise ValueError(_INVALID)
        return candidates[0] if candidates else None
    key = raw.decode("ascii")
    try:
        return JobCheckpoint.read_identity(root, key)
    except FileNotFoundError:
        archive = _archived_identity(manager, key, mint)
        if archive:
            return archive
        raise ValueError(_INVALID) from None


def _matches(item, query):
    return (all(item.get(k) == v for k, v in query.items())
            and "focus_owner" not in item and "wallet_pnl_version" not in item)


def resolve(manager, base, query, preset, expected=None):
    """Call with the publication lock held. This lookup never queues a job."""
    try:
        meta = _identity(manager, base["mint"], query["base_job_id"], preset)
    except (OSError, CheckpointError, sqlite3.Error, ValueError, TypeError, OverflowError):
        raise ValueError(_INVALID) from None
    if meta is None:
        if expected is not None:
            raise ValueError(_INVALID)
        return None
    key = meta["job_id"]
    if (not valid_epoch_seconds(meta.get("created_at"))
            or meta.get("mint") != base["mint"] or meta.get("preset") != preset or not _matches(meta, query)
            or expected is not None and key != expected):
        raise ValueError(_INVALID)
    current = manager.jobs.get(key)
    if current and current["status"] in ("QUEUED", "RUNNING"):
        if not _matches(current, query) or current["mint"] != base["mint"] or current["preset"] != preset:
            raise ValueError(_INVALID)
        return manager._public_job(current)

    # A committed original is a historical read. It needs no current provider
    # or key. Even a crash between writing DONE and closing SQLite is safe.
    marker = done_marker(manager, key)
    if marker:
        saved = manager._saved_job_report_with_digest(key)
        if not saved or marker["report_sha256"] != saved[1]:
            raise ValueError(_INVALID)
        report = saved[0]
        provenance = report.get("collection_checkpoint")
        context = report.get("assessment_history_context")
        if (not _matches(report, query) or not _linked(report, base, query["base_report_sha256"])
                or marker.get("job_created_at", meta["created_at"]) != meta["created_at"]
                or not isinstance(context, dict) or context.get("current_preset") != preset
                or not isinstance(provenance, dict) or not valid_epoch_seconds(meta.get("started_at"))
                or provenance.get("source_epoch_started_at") != meta["started_at"]):
            raise ValueError(_INVALID)
        return {**manager._restored_job(report), "preset": preset, "created_at": meta["created_at"]}

    path = manager.report_root / "_jobs" / f"{key}.done.json"
    if path.exists() or path.is_symlink() or meta.get("status") not in {"QUEUED", "RUNNING", "ERROR", "PAUSED"}:
        raise ValueError(_INVALID)
    # A partial job must pass the normal replay, lease and binding checks.
    # Its source epoch and wire reservations live in this same checkpoint.
    paused = manager._paused_job(key)
    if (not paused or not _matches(paused, query) or paused["mint"] != base["mint"]
            or paused["preset"] != preset):
        raise ValueError(_INVALID)
    return paused


def lookup(manager, raw_query):
    params = parse_qs(raw_query, keep_blank_values=True, max_num_fields=2)
    if set(params) != {"mint", "base_job_id"} or any(len(v) != 1 for v in params.values()):
        raise ValueError("INVALID_CA_BASE_SCOPE")
    mint = manager.validate_mint(params["mint"][0])
    parent = params["base_job_id"][0]
    with manager.lock:
        saved = manager._saved_job_report_with_digest(parent)
        if not saved or saved[0]["mint"] != mint or not valid_parent(manager, saved[0], "full"):
            raise ValueError("INVALID_CA_OVERVIEW_BASE")
        query = dict(query_scope="full", base_job_id=parent, base_report_sha256=saved[1])
        return {"job": resolve(manager, saved[0], query, "standard"), "base_report_sha256": saved[1]}
