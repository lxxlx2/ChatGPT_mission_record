"""Shared Scanner health vocabulary. Never put provider text into health records."""
from datetime import datetime, timezone
import time

from ..frank.rpc import RPCFailure


# Independent comparisons run every ten minutes. Allow three 30 s Scanner
# polls for scheduling and committing an in-flight window, never indefinitely.
REFERENCE_INTERVAL = 600
REFERENCE_GRACE = 90


_CHAIN_CODES = frozenset("""
    CURSOR_GAP_UNRESOLVED CURSOR_SLOT_CONFLICT CHAIN_SIGNATURE_CONFLICT
    CHAIN_SLOT_CONFLICT CHAIN_TRANSACTION_INVALID INVALID_SIGNATURE_LIST
    INVALID_SIGNATURE_ROW SIGNATURE_PAGE_ORDER_INVALID SIGNATURE_STATUS_CONFLICT
    SIGNATURE_SLOT_CONFLICT DETECTION_IDENTITY_CONFLICT FINALIZED_CLOCK_UNAVAILABLE
    EXPLICIT_DURABLE_CHECKPOINT_REQUIRED RAW_UNAVAILABLE_CURSOR_NOT_ADVANCED
    RAW_METADATA_INCOMPLETE_OR_CONFLICT RAW_RPC_UNAVAILABLE
""".split())
_RPC_CODES = frozenset("""
    RETRY_AFTER_EXCEEDS_BOUND TIMEOUT_OR_NETWORK RPC_ERROR INVALID_SIGNATURE_LIST
    INCOMPLETE_RPC_ENVELOPE 400 401 403 404 408 429 500 502 503 504
""".split())


def safe_error(exc):
    # A guarded, transient raw miss wraps the original transport failure.
    if isinstance(exc.__cause__, RPCFailure):
        exc = exc.__cause__
    if isinstance(exc, RPCFailure):
        code = str(exc.code)
        return 'RPCFailure:' + (code if code in _RPC_CODES else 'SOURCE_UNAVAILABLE')
    if isinstance(exc, ValueError) and str(exc) in _CHAIN_CODES:
        return 'ValueError:' + str(exc)
    if isinstance(exc, TimeoutError):
        return 'TimeoutError:TIMEOUT_OR_NETWORK'
    if isinstance(exc, OSError):
        return 'OSError:SOURCE_UNAVAILABLE'
    return 'RuntimeError:SOURCE_UNAVAILABLE'


def poll_epoch(value):
    """Wallet rows historically use Unix seconds, service files timezone-aware ISO."""
    if isinstance(value, str):
        try:
            instant = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if instant.tzinfo is None:
                return None
            value = instant.timestamp()
        except (ValueError, OverflowError, OSError):
            return None
    return value if type(value) in (int, float) and 0 < value < 253402300800 else None


def poll_iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def _reference_gap(reference, now):
    if not isinstance(reference, dict):
        return 'REFERENCE_UNAVAILABLE'
    if reference.get('reason') == 'REFERENCE_TIMEOUT':
        return 'REFERENCE_STALE'
    if (reference.get('status') not in ('MATCHED', 'CHECKING')
            or reference.get('reason') or reference.get('issues') != {}):
        return 'REFERENCE_UNAVAILABLE'
    last = poll_epoch(reference.get('last_checked_at'))
    if last is None or last > now:
        return 'REFERENCE_UNAVAILABLE'
    due = poll_epoch(reference.get('next_retry_at', last + REFERENCE_INTERVAL))
    if due is None:
        return 'REFERENCE_UNAVAILABLE'
    # A corrupt future retry or a new primary heartbeat cannot extend coverage.
    if now > min(last + REFERENCE_INTERVAL, due) + REFERENCE_GRACE:
        return 'REFERENCE_STALE'
    return None


def signature_gap(health):
    if health.get('observed_recheck_failures') or health.get('collection_status') == 'RECHECK_PENDING':
        return 'RECHECK_PENDING'
    if 'signature_rechecks' in health or 'recheck_wallets' in health:
        checks = health.get('signature_rechecks')
        if (not isinstance(checks, list) or not checks or len(checks) != health.get('recheck_wallets', len(checks))
                or any(not isinstance(row, dict) or row.get('status') not in ('CHECKED', 'WAITING')
                       or type(row.get('through_slot')) is not int or row['through_slot'] < 0 for row in checks)):
            return 'RECHECK_PENDING'


def collection_gap(health, *, now=None):
    """A model may run past a finalized failed transaction before its raw arrives."""
    def positive(key):
        return type(health.get(key)) is int and health[key] > 0

    if health.get('collection_status') == 'POLL_FAILED' or positive('wallet_scan_failures'):
        if health.get('last_error') == 'ValueError:CURSOR_GAP_UNRESOLVED':
            return 'CURSOR_GAP'
        return 'POLL_FAILED'
    if health.get('collection_status') == 'RAW_PENDING' or positive('raw_pending') or positive('observed_raw_pending'):
        return 'RAW_PENDING'
    reference = health.get('independent_recheck')
    if isinstance(reference, dict):
        # A retry or in-flight poll retains the last confirmed differences.
        issues = reference.get('issues')
        if reference.get('status') == 'DIFFERENCES' or (
                isinstance(issues, dict) and any(type(n) is int and n > 0 for n in issues.values())):
            return 'REFERENCE_GAP'
    if signature_gap(health):
        return 'RECHECK_PENDING'
    if positive('lag_seconds') or positive('model_unprocessed'):
        return 'CATCHING_UP'
    if 'independent_recheck' in health or health.get('reference_raw_required'):
        gap = _reference_gap(reference, time.time() if now is None else now)
        if gap:
            return gap
        if health.get('reference_raw_required'):
            count = reference.get('raw_checked')
            if reference.get('raw_status') == 'DIFFERENCES':
                return 'REFERENCE_GAP'
            if (reference.get('raw_status') != 'MATCHED' or type(count) is not int or count <= 0
                    or type(reference.get('raw_verified')) is not int or reference['raw_verified'] != count):
                return 'REFERENCE_UNAVAILABLE'
    return None
