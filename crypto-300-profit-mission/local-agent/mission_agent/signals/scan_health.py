"""Shared Scanner health vocabulary. Never put provider text into health records."""
from datetime import datetime, timezone

from ..frank.rpc import RPCFailure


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


def collection_gap(health):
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
    if positive('lag_seconds') or positive('model_unprocessed'):
        return 'CATCHING_UP'
    if 'independent_recheck' in health:
        # Routine background refreshes keep the last good observation visible.
        if isinstance(reference, dict) and reference.get('issues') == {}:
            if reference.get('status') == 'MATCHED':
                return None
            if (reference.get('status') == 'CHECKING' and not reference.get('reason')
                    and poll_epoch(reference.get('last_checked_at')) is not None):
                return None
        return 'REFERENCE_UNAVAILABLE'
    return None
