"""Manual, local CA task directory. Never starts a collector or opens a remote source."""
import threading

from ..signals.runtime_io import valid_epoch_seconds


def _token_name(record):
    identity = record.get("launch_identity")
    metadata = identity.get("metadata") if isinstance(identity, dict) else None
    if isinstance(metadata, dict) and metadata.get("status") != "VERIFIED_CHAIN_STATE":
        metadata = None
    for source in (metadata, record.get("market")):
        if isinstance(source, dict) and source.get("mint") == record["mint"]:
            for field in ("name", "symbol"):
                label = source.get(field)
                if isinstance(label, str) and label.strip():
                    return label.strip()[:120]
    return ""


def _entry(key, record, status):
    when = record.get("observed_at") if status == "DONE" else record.get("created_at")
    if not valid_epoch_seconds(when):
        return None
    row = {"id": key, "mint": record["mint"], "status": status,
           "observed_at": when, "name": _token_name(record)}
    for src, dst in (("query_scope", "scope"), ("base_job_id", "baseJobId"),
                     ("base_report_sha256", "baseReportSha256"), ("focus_owner", "owner")):
        if src in record:
            if not isinstance(record[src], str):
                return None
            row[dst] = record[src]
    return row


def _stamp(path):
    stat = path.lstat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class TaskDirectory:
    """Cache only navigation fields. Actual reads always recheck identity and digest."""

    def __init__(self):
        self.lock = threading.Lock()
        self.saved = {}

    def _committed(self, manager, folder, key):
        def stamp():
            return _stamp(folder / (key + ".done.json")), _stamp(folder / (key + ".json"))

        try:
            before = stamp()
            cached = self.saved.get(key)
            if cached and before == cached[0]:
                return cached[1]
            report = manager._saved_job_report(key)
            if report is not None and before == stamp():
                row = _entry(key, report, "DONE")
                if row is not None:
                    self.saved[key] = before, row
                return row
        except (OSError, ValueError, OverflowError):
            pass
        return None

    def read(self, manager):
        with self.lock:
            folder = manager.report_root / "_jobs"
            checkpoints = manager.checkpoint_root
            if folder.is_symlink() or checkpoints.is_symlink():
                raise ValueError("INVALID_CA_DIRECTORY")
            committed = {p.name.removesuffix(".done.json") for p in folder.glob("*.done.json")
                         if manager._valid_job_id(p.name.removesuffix(".done.json"))}
            entries, unavailable = [], 0
            for key in sorted(committed):
                row = self._committed(manager, folder, key)
                if row is None:
                    unavailable += 1
                else:
                    entries.append(row)
            # DONE markers win over stale RUNNING metadata left by a power loss.
            # Status is looked up again on selection. It never authorizes a POST.
            for path in checkpoints.glob("*.sqlite"):
                key = path.stem
                if key in committed or not manager._valid_job_id(key):
                    continue
                job = manager.get(key)
                if not job or job.get("status") == "DONE":
                    unavailable += 1
                    continue
                row = _entry(key, job, job["status"])
                if row:
                    entries.append(row)
                else:
                    unavailable += 1
            self.saved = {key: item for key, item in self.saved.items() if key in committed}
            entries.sort(key=lambda item: (item["observed_at"], item["id"]), reverse=True)
            return {"rows": entries, "unavailable": unavailable}
