"""Read one committed CA report. An explicit task never uses a mint-level fallback."""
import hashlib
import json
import os
import math
import re

from ..signals.runtime_io import parse_unique_json, read_confined_file_bytes


DISPLAY_VERSION = 1


class SavedReport(dict):
    """Keep reader-owned byte identity out of the serialized evidence."""

    def __init__(self, fields, digest, display_version=None):
        super().__init__(fields)
        self.digest = digest
        self.display_version = display_version


def _read(path):
    # Report sizes vary with holder count. Use the saved file's size, not a row
    # budget. Reject replacement by a link or growth while reading.
    return read_confined_file_bytes(path.parent.parent, [path.parent.name], path.name,
                                    max_bytes=path.lstat().st_size)


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("NONFINITE_CA_NUMBER")
    return number


def _decode(raw):
    return parse_unique_json(raw, reject_nonfinite=True, parse_float=_finite)


def read_json(path):
    return _decode(_read(path))


def valid_network(record):
    # Older Solana reports rely solely on the finalized RPC source tag.
    return (record.get("chain", "solana") in ("solana", "Solana", "SOLANA")
            and record.get("network", "mainnet") in ("mainnet", "mainnet-beta", "solana-mainnet"))


def done_marker(manager, job_id):
    if not manager._valid_job_id(job_id):
        return None
    try:
        marker = read_json(manager.report_root / "_jobs" / f"{job_id}.done.json")
        digest = marker.get("report_sha256")
        if (type(marker.get("version")) is int and marker["version"] == 1
                and marker.get("status") == "DONE" and marker.get("ca_job_id") == job_id
                and valid_network(marker)
                and manager.validate_mint(marker.get("mint")) == marker.get("mint")
                and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)):
            return marker
    except (OSError, ValueError, OverflowError):
        return None
    return None


def read_committed_report(manager, job_id):
    marker = done_marker(manager, job_id)
    if marker is None:
        return None
    try:
        raw = _read(manager.report_root / "_jobs" / f"{job_id}.json")
        digest = marker["report_sha256"]
        if hashlib.sha256(raw).hexdigest() != digest:
            return None
        report = _decode(raw)
        if not valid_network(report) or not manager._valid_completed_report(report, job_id, marker["mint"]):
            return None
        report.pop("execution_quote_30_usdc", None)
        return SavedReport(report, digest, marker.get("ca_display_version")), digest
    except (OSError, ValueError, OverflowError):
        return None


def commit_report(write, out, by_job, job_id, marker, full_payload):
    """Keep the old full pointer readable until the DONE marker is durable."""
    # The projection is part of the report bytes covered by report_sha256.
    marker = dict(marker, ca_display_version=DISPLAY_VERSION)
    done = by_job / f"{job_id}.done.json"
    if full_payload is None:
        write(done, json.dumps(marker, sort_keys=True))
        return
    latest = out / "latest.json"
    backup = out / f".previous-{job_id}"
    # Atomic writers replace the inode, so this costs no second report copy.
    # On a process exit before DONE, read_full_index can still use this link.
    had_previous = latest.is_file() and not latest.is_symlink()
    if had_previous and not backup.exists():
        os.link(latest, backup, follow_symlinks=False)
    if backup.is_symlink():
        raise ValueError("INVALID_CA_PREVIOUS_INDEX")
    try:
        write(latest, full_payload)
    except Exception:
        if had_previous and backup.samefile(latest):
            backup.unlink()
        raise
    try:
        write(done, json.dumps(marker, sort_keys=True))
    except Exception:
        if had_previous:
            os.replace(backup, latest)
        else:
            latest.unlink(missing_ok=True)
        raise
    backup.unlink(missing_ok=True)


def _read_index(path):
    raw = _read(path)
    report = _decode(raw)
    if isinstance(report, dict) and "ca_job_id" not in report:
        return SavedReport(report, hashlib.sha256(raw).hexdigest())
    return report


def read_full_index(manager, mint):
    folder = manager.report_root / mint
    report = _read_index(folder / "latest.json")
    key = report.get("ca_job_id")
    # An interrupted publication has a new by-ID body but no DONE marker.
    # Explicit by-ID reads never use another report, even in this interval.
    if (report.get("mint") == mint and manager._valid_job_id(key)
            and not (manager.report_root / "_jobs" / f"{key}.done.json").exists()
            and (folder / f".previous-{key}").is_file()):
        return _read_index(folder / f".previous-{key}")
    return report
