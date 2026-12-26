"""Select the latest observation without crossing a request's CA or job boundary."""
import json
import math


def _full_or_legacy(manager, path, mint, legacy_only):
    try:
        report = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(report, dict) or report.get("mint") != mint:
        return None
    key = report.get("ca_job_id")
    if key is None:
        report.pop("execution_quote_30_usdc", None)
        return report
    if legacy_only:
        return None
    # A crash between writing latest.json and publishing its DONE marker
    # must not turn a partial job into a recoverable report.
    saved = manager._saved_job_report(key)
    if saved and saved["mint"] == mint and saved.get("query_scope", "full") == "full":
        return saved
    return None


def select_report(manager, mint, *, legacy_only):
    root = manager.report_root / mint
    full = _full_or_legacy(manager, root / "latest.json", mint, legacy_only)
    if legacy_only:
        return full
    try:
        pointer = (root / "latest-overview-job.txt").read_text()
    except (OSError, UnicodeError):
        return full
    base = manager._saved_job_report_with_digest(pointer)
    if not base or base[0]["mint"] != mint or base[0].get("query_scope") != "overview":
        return full
    # Compare the roots, not the completion time of a slow child from an
    # earlier overview. On a tie preserve the more detailed full analysis.
    when = (full or {}).get("observed_at")
    if type(when) in (float, int) and math.isfinite(when) and when >= base[0]["observed_at"]:
        return full
    opening = manager._opening_for_overview(*base)
    if opening:
        return opening
    holders = manager._scoped_child(*base, "holders")
    return holders[0] if holders else base[0]
