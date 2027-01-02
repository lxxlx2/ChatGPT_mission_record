"""Compare an independently reconstructed V1 history with a frozen ledger.

This is a read-only comparison of archived command and SENT receipts. It never
imports a mail client, dispatches, repairs, or interprets SENT as inbox delivery.
"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import re

from ..hashing import digest
from .policy import POLICY_SHA256, USDC
from .reconciliation import _object


def _equal_number(value, expected):
    return (isinstance(value, str) and isinstance(expected, str)
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) is not None and Decimal(value) == Decimal(expected))


def _mail_amounts(expected, text):
    """Exact old V1 archive format. Do not regenerate an old message with today's template."""
    def display(key):
        whole, _, fraction = format(Decimal(expected[key]), "f").partition(".")
        tail = fraction.rstrip("0")
        return format(int(whole), ",") + ("." + tail if tail else "")
    quote, tokens = display("latest_quote_amount"), display("latest_buy")
    cumulative, current = display("known_usdc"), display("current_token_quantity")
    lines = text.splitlines()
    for prefix, value, count in (
        ("BUY ", quote + " USDC", 1), ("获得 ", tokens + " token", 1),
        ("累计投入 ", cumulative + " USDC", 1), ("当前观察库存：", current + " token", 2),
        ("最近一次主动买入 quote：", quote + " USDC", 1), ("最近一次主动买入 token：", tokens + " token", 1),
        ("累计 quote spent：", cumulative + " USDC", 1), ("当前 buy_count：", str(expected["buy_count"]), 1),
        ("当前 sell_count：", str(expected["sell_count"]), 1), ("quote_asset: ", USDC, 1),
        ("current_token_position_raw: ", expected["current_token_position"], 1),
    ):
        if [x for x in lines if x.startswith(prefix)] != [prefix + value] * count:
            return False
    for label, key in (("latest_quote_amount_raw_quantity", "latest_quote_amount"),
                       ("latest_buy_token_quantity", "latest_buy"), ("gross_quote_spent", "known_usdc")):
        values = [x.partition(": ")[2] for x in lines if x.startswith(label + ":")]
        if len(values) != 1:
            return False
        value = values[0]
        if label == "gross_quote_spent":
            spent = _object(value) or {}
            if set(spent) != {USDC}:
                return False
            value = spent[USDC]
        if not _equal_number(value, expected[key]):
            return False
    return True


def _matches_signal(row, expected, mode):
    body = _object(row["body"], canonical=True) or {}
    pos = body.get("position")
    if not isinstance(pos, dict):
        return False
    columns = ("signal_id", "mint", "person_id", "episode_id", "stage", "signal_type")
    fields = columns + ("policy_hash", "policy_id", "triggered_at", "triggering_signature",
                        "latest_trade_signature", "latest_buy_signature")
    spent = pos.get("gross_quote_spent")
    if not isinstance(spent, dict) or set(spent) != {USDC}:
        return False
    try:
        return (all(expected[k] == row[k] for k in columns)
                and all(expected[k] == body.get(k) for k in fields)
                and all(expected[k] == pos.get(k) for k in ("episode_id", "first_buy_at", "buy_count", "sell_count"))
                and _equal_number(pos.get("current_token_quantity"), expected["current_token_quantity"])
                and _equal_number(spent[USDC], expected["known_usdc"])
                and ("current_token_position" not in expected or (
                    body.get("quote_asset") == USDC
                    and _equal_number(body.get("latest_quote_amount"), expected["latest_quote_amount"])
                    and _equal_number(body.get("latest_buy"), expected["latest_buy"])
                    and all(pos.get(k) == expected[k] for k in (
                        "last_buy_at", "gross_token_bought", "gross_token_sold", "current_token_position"))))
                and body.get("first_trigger_at") == expected["triggered_at"]
                and str(row["created_at"]) == str(expected["triggered_at"])
                and body.get("delivery_mode") == mode and not body.get("delivery_forbidden")
                and digest(body) == row["content_hash"])
    except (InvalidOperation, TypeError):
        return False


def _matches_mail(expected, queue, content, delivery):
    # Gmail can replace the submitted Message-ID. Compare the submitted ID to
    # the frozen one and validate the observed ID from the original readback.
    receipt = _object(delivery["receipt"]) or {}
    sid = expected["signal_id"]
    subject, body = content["subject"], content["body"]
    if not isinstance(subject, str) or not isinstance(body, str):
        return False
    wire = "<frank." + digest(dict(signal_id=sid, mode="LIVE")) + "@local.invalid>"
    return (delivery["message_type"] == expected["signal_type"]
            and str(delivery["created_at"]) == str(expected["triggered_at"])
            and delivery["wire_message_id"] == wire
            and delivery["delivery_mode"] == "LIVE" and delivery["delivery_forbidden"] == 0
            and delivery["status"] == queue["status"] == "SENT_VERIFIED"
            and delivery["attempt_count"] == queue["attempts"] == 1
            and delivery["readback_verified"] == 1 and receipt.get("readback_verified") is True
            and queue["last_error"] is None and delivery["last_error"] is None
            and body == delivery["body"] and subject == delivery["subject"]
            and ("current_token_position" not in expected or (
                 expected.get("latest_quote_amount") is not None and _mail_amounts(expected, body)))
            and all(x in body for x in (sid, expected["mint"], expected["triggering_signature"]))
            and digest(body) == delivery["body_hash"]
            and digest(dict(subject=subject, body=body)) == delivery["content_hash"] == content["content_hash"]
            and receipt == _object(queue["receipt"])
            and all(delivery[k] and delivery[k] == receipt.get(k)
                    for k in ("signal_id", "sent_at", "subject", "gmail_message_id", "gmail_thread_id",
                              "body_hash", "content_hash"))
            and receipt.get("submitted_wire_message_id") == delivery["wire_message_id"]
            and all(isinstance(value, str) and re.fullmatch(r"<[^<>\s]+@[^<>\s]+>", value)
                    for value in (delivery["wire_message_id"], receipt.get("observed_wire_message_id"))))


def compare_notifications(db, predictions, *, dry_through, local_receipts):
    """Compare a single-person V1 archive, including all negative signatures."""
    if not db.execute("PRAGMA query_only").fetchone()[0] or type(dry_through) is not int:
        raise ValueError("READ_ONLY_V1_BACKUP_AND_BOOTSTRAP_REQUIRED")
    problems = Counter()
    expected = {item["signal_id"]: item for item in predictions}
    if not expected or len(expected) != len(predictions):
        raise ValueError("DISTINCT_POSITIVE_REFERENCE_REQUIRED")
    links = defaultdict(set)
    for item in predictions:
        links[item["triggering_signature"]].add(item["signal_id"])
    indices = set()
    for row in db.execute("SELECT signature,person_id,body,alert_state FROM signatures"):
        sig = row["signature"]
        if sig in indices or row["person_id"] != "frank":
            raise ValueError("SINGLE_FRANK_INDEX_REQUIRED")
        indices.add(sig)
        ids = (_object(row["body"]) or {}).get("signal_ids")
        if (not isinstance(ids, list) or not all(isinstance(sid, str) for sid in ids)
                or len(ids) != len(set(ids)) or set(ids) != links.get(sig, set())
                or row["alert_state"] != ("YES" if sig in links else "NO")):
            problems["TRIGGER_LINK_MISMATCH"] += 1
    if not links.keys() < indices:
        problems["TRIGGER_OR_NEGATIVE_CONTROL_MISSING"] += 1
    if [r[0] for r in db.execute("SELECT value FROM v1_meta WHERE key='policy_hash'")] != [POLICY_SHA256]:
        problems["POLICY_MISMATCH"] += 1

    def indexed(table, keys, rows):
        result = {}
        for row in rows:
            key = tuple(row[k] for k in keys)
            if key in result:
                problems["DUPLICATE_" + table] += 1
            result[key] = row
        return result

    signals = indexed("SIGNAL", ["signal_id"], db.execute("SELECT * FROM signals"))
    queues = indexed("QUEUE", ["signal_id", "channel"], db.execute("SELECT * FROM outbox"))
    contents = indexed("CONTENT", ["signal_id"], db.execute("SELECT * FROM email_content"))
    deliveries = indexed("MAIL", ["signal_id"], db.execute("SELECT * FROM gmail_delivery"))
    files = indexed("LOCAL_RECEIPT", ["signal_id"], local_receipts)
    modes = {sid: ("DRY_RUN_AUDIT" if item["triggered_at"] <= dry_through else "LIVE")
             for sid, item in expected.items()}
    pairs = {(sid, c) for sid, item in expected.items() for c in item["channels"]}
    # V1 freezes content even for a dry-run multiple. No live receipt is
    # expected for a dry-run channel.
    content_keys = {(sid,) for sid, c in pairs if c == "gmail"}
    mail = {(sid,) for sid, in content_keys if modes[sid] == "LIVE"}
    local = {(sid,) for sid, c in pairs if c == "local" and modes[sid] == "LIVE"}
    for name, want, actual in (
        ("SIGNAL", {(sid,) for sid in expected}, signals), ("CHANNEL", pairs, queues),
        ("CONTENT", content_keys, contents), ("MAIL", mail, deliveries), ("LOCAL_RECEIPT", local, files),
    ):
        if want != actual.keys():
            problems[name + "_IDENTITY_DIFFERENCE"] = len(want ^ actual.keys())
    for column in ("gmail_message_id", "wire_message_id"):
        if len({d[column] for d in deliveries.values()}) != len(deliveries):
            problems["REUSED_MAIL_ID"] += 1

    checks = []
    for sid, item in expected.items():
        mode = modes[sid]
        signal = signals.get((sid,))
        ok = bool(signal and _matches_signal(signal, item, mode))
        if not ok:
            problems["SIGNAL_FACT_MISMATCH"] += 1
        channels = {}
        for channel in item["channels"]:
            q = queues.get((sid, channel))
            if not q:
                verified = False
            elif mode == "DRY_RUN_AUDIT":
                verified = (q["status"] == mode and q["attempts"] == 0
                            and q["receipt"] is None and q["last_error"] is None)
            elif channel == "local":
                receipt = _object(q["receipt"]) or {}
                verified = bool(signal and q["status"] == receipt.get("status") == "COMMAND_ACCEPTED"
                                and q["attempts"] == 1 and q["last_error"] is None
                                and receipt.get("content_hash") == signal["content_hash"]
                                and receipt == files.get((sid,)))
            else:
                verified = bool((sid,) in contents and (sid,) in deliveries
                                and _matches_mail(item, q, contents[sid,], deliveries[sid,]))
            channels[channel] = verified
            if not verified:
                problems[channel.upper() + "_MISMATCH"] += 1
        checks.append(dict(signal_id=sid, mode=mode, signal_matches=ok, channels=channels))
    full = all("current_token_position" in item for item in predictions)
    return dict(status="GAPS" if problems else "MATCHED_ARCHIVED_V1", issues=dict(problems),
                signal_amounts_checked=len(predictions) if full else 0,
                mail_amounts_checked=len(mail) if full else 0,
                positive_signatures=len(links), negative_signatures=len(indices - links.keys()),
                expected_signals=len(expected), expected_outbox=len(pairs), expected_local_commands=len(local),
                expected_mail=len(mail), recipient_delivery="NOT_VERIFIED", checks=checks)
