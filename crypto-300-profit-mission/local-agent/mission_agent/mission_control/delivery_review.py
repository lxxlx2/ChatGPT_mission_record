"""Read-only presentation of historic expired Frank notices vs manual work.

The authoritative outbox and frozen Gmail send/verification states are unchanged.
"""

from datetime import datetime
import json
import math
import sqlite3
import time


GMAIL_EXPIRED_BEFORE_SEND = "GMAIL_DECISION_STALE_OR_TIME_UNVERIFIED_BEFORE_SEND"
LOCAL_EXPIRED_BEFORE_SEND = "LOCAL_DECISION_STALE_OR_TIME_UNVERIFIED_BEFORE_SEND"


def summarize_manual_reviews(rows):
    """Split immutable MANUAL_REVIEW records into clearly labeled UI buckets.

    Unknown channels, missing receipts, or ambiguous send attempts never enter
    the harmless historical-expiry bucket and remain actionable for review.
    """
    historical = {"gmail": 0, "local": 0}
    actionable = {"gmail": 0, "local": 0, "other": 0}
    pending = {"gmail": 0, "local": 0, "other": 0}
    for row in rows:
        channel = row.get("channel")
        channel = channel if channel in ("gmail", "local") else "other"
        # A send may already have taken place. Until Sent readback verifies it,
        # show a distinct pending outcome bucket; this does not authorize retry.
        status = row.get("outbox_status", "MANUAL_REVIEW")
        if status in ("SENDING", "SENT_UNVERIFIED"):
            pending[channel] += 1
            continue
        if status != "MANUAL_REVIEW":
            actionable[channel] += 1
            continue
        if channel == "other":
            actionable["other"] += 1
            continue
        try:
            outbox_attempts = int(row.get("outbox_attempts") or 0)
            gmail_attempts = int(row.get("gmail_attempts") or 0)
        except (ValueError, TypeError, OverflowError):
            actionable[channel] += 1
            continue
        if channel == "gmail":
            expired_unsent = (
                row.get("last_error") == GMAIL_EXPIRED_BEFORE_SEND
                and row.get("gmail_status") == "MANUAL_REVIEW"
                and outbox_attempts == 0 and gmail_attempts == 0
                and not row.get("sent_at") and not row.get("gmail_message_id")
            )
        else:
            expired_unsent = (
                row.get("last_error") == LOCAL_EXPIRED_BEFORE_SEND
                and row.get("local_status") == "MANUAL_REVIEW"
                and outbox_attempts == 0
                and not row.get("local_delivered_at")
            )
        target = historical if expired_unsent else actionable
        target[channel] += 1
    return {
        "manual_review_breakdown_available": True,
        "manual_review_expired_unsent_count": sum(historical.values()),
        "manual_review_expired_unsent_gmail_count": historical["gmail"],
        "manual_review_expired_unsent_local_count": historical["local"],
        "manual_review_actionable_count": sum(actionable.values()),
        "manual_review_actionable_gmail_count": actionable["gmail"],
        "manual_review_actionable_local_count": actionable["local"],
        "manual_review_actionable_other_count": actionable["other"],
        "manual_review_pending_count": sum(pending.values()),
        "manual_review_pending_gmail_count": pending["gmail"],
        "manual_review_pending_local_count": pending["local"],
        "manual_review_pending_other_count": pending["other"],
        "manual_review_visible_total_count": (
            sum(historical.values()) + sum(actionable.values())
            + sum(pending.values())
        ),
    }


def control_snapshot(control_health, control_db, scanner_health):
    if not control_health.is_file():
        return {"status": "UNKNOWN", "reason": "MISSION_CONTROL_HEARTBEAT_MISSING"}
    try:
        health = json.loads(control_health.read_text())
    except (OSError, ValueError):
        return {"status": "UNKNOWN", "reason": "MISSION_CONTROL_HEARTBEAT_UNREADABLE"}
    if not isinstance(health, dict):
        return {"status": "UNKNOWN", "reason": "MISSION_CONTROL_HEARTBEAT_INVALID"}
    # This is a display snapshot, not permission to resume the stopped loop.
    # Keep the historical file and all delivery records untouched.
    health["recorded_status"] = health.get("status", "UNKNOWN")
    try:
        updated = datetime.fromisoformat(health["updated_at"].replace("Z", "+00:00"))
        if updated.tzinfo is None:
            raise ValueError("TIMEZONE_REQUIRED")
        age = time.time() - updated.timestamp()
        if not math.isfinite(age) or age < 0:
            raise ValueError("INVALID_HEARTBEAT_TIME")
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError, OSError):
        health.update(status="UNKNOWN", heartbeat_age_seconds=None,
                      heartbeat_reason="MISSION_CONTROL_HEARTBEAT_TIME_INVALID")
    else:
        health["heartbeat_age_seconds"] = round(age, 3)
        if age > 120:
            health.update(status="STALE", heartbeat_reason="MISSION_CONTROL_HEARTBEAT_STALE")
    health["component"] = "MISSION_CONTROL"
    if health.get("status") == "STALE":
        # An old loop file is not a heartbeat for the standalone Frank scanner.
        # Keep its age and the outbox visible without inventing a healthy scanner.
        try:
            scanner = json.loads(scanner_health.read_bytes())
        except (OSError, ValueError):
            scanner = None
        if (isinstance(scanner, dict) and scanner.get("system") == "FRANK_ONLY"
                and scanner.get("delivery_authority") == "LOCAL_DETERMINISTIC_SIGNAL"):
            health.update(status="HISTORICAL", historical_status="STALE",
                          active_monitor="/api/runtime")
    if not control_db.is_file():
        health["manual_review_breakdown_available"] = False
        health["manual_review_breakdown_error"] = "CONTROL_DB_UNAVAILABLE"
        return health

    # Read-only live breakdown for display. Keep all immutable delivery
    # records and leave the Mission Loop's health file untouched.
    db = None
    try:
        from .db import open_control_ro
        db = open_control_ro(control_db)
        rows = [dict(row) for row in db.execute("""
            SELECT o.channel, o.status AS outbox_status,
                   o.last_error, o.attempts AS outbox_attempts,
                   g.status AS gmail_status, g.attempt_count AS gmail_attempts,
                   g.sent_at, g.gmail_message_id,
                   l.status AS local_status, l.delivered_at AS local_delivered_at
            FROM decision_outbox AS o
            LEFT JOIN gmail_delivery AS g
              ON o.channel='gmail' AND g.decision_id=o.decision_id
            LEFT JOIN local_delivery AS l
              ON o.channel='local' AND l.decision_id=o.decision_id
            WHERE o.status IN ('MANUAL_REVIEW','SENDING','SENT_UNVERIFIED')
        """).fetchall()]
    except (OSError, sqlite3.DatabaseError) as exc:
        # No invented 0 pending count; stale legacy totals may omit sends.
        health["manual_review_breakdown_available"] = False
        health["manual_review_breakdown_error"] = type(exc).__name__
        return health
    finally:
        if db is not None:
            db.close()
    breakdown = summarize_manual_reviews(rows)
    health.update(breakdown)
    health["manual_review_breakdown_error"] = None
    health["manual_review_gmail_count"] = (
        breakdown["manual_review_expired_unsent_gmail_count"]
        + breakdown["manual_review_actionable_gmail_count"]
    )
    health["manual_review_local_count"] = (
        breakdown["manual_review_expired_unsent_local_count"]
        + breakdown["manual_review_actionable_local_count"]
    )
    health["manual_review_total_count"] = (
        breakdown["manual_review_expired_unsent_count"]
        + breakdown["manual_review_actionable_count"]
    )
    return health
