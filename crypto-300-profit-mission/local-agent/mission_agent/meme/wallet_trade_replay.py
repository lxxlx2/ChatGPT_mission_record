"""Compare CA wallet trades against annotated originals in local checkpoints."""

from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from ..signals.classifier import classify, transaction_market_trades
from .historical_accounts import HistoricalAccountEvidenceError
from .history_classification import resolve_history_classification
from .holder_ranks import valid_pubkey
from .job_checkpoint import CheckpointError, JobCheckpoint, canonical, digest
from .wallet_pnl_evidence import wallet_movement
from .wallet_trade_replay_baseline import REPLAY_BASELINE


EXPECTED_FIELDS = ("side", "token_raw", "quote_mint", "quote_raw", "quote_decimals", "unresolved")
SIGNATURE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{64,88}")


def _case_expectations(case):
    name, family = case["name"], case["family"]
    if any(not isinstance(label, str) or not 1 <= len(label) <= 120 or not label.isprintable() for label in (name, family)):
        raise ValueError("INVALID_REPLAY_LABEL")
    mint, owner, decimals = case["mint"], case["owner"], case["decimals"]
    if (not valid_pubkey(mint) or not valid_pubkey(owner) or owner == mint
            or type(decimals) is not int or not 0 <= decimals <= 255):
        raise ValueError("INVALID_REPLAY_WALLET")
    if not isinstance(case["transactions"], list) or not case["transactions"]:
        raise ValueError("EMPTY_REPLAY_CASE")
    expected = {}
    for tx in case["transactions"]:
        signature = tx["signature"]
        if not isinstance(signature, str) or SIGNATURE.fullmatch(signature) is None or signature in expected:
            raise ValueError("INVALID_REPLAY_TRANSACTION")
        result = {key: tx[key] for key in EXPECTED_FIELDS}
        side, raw, quote, amount, precision, unresolved = result.values()
        if (side not in (None, "BUY", "SELL") or type(unresolved) is not bool
                or (side is None and any(value is not None for value in (raw, quote, amount, precision)))
                or (side is not None and (not isinstance(raw, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", raw)))
                or (quote is None and (amount is not None or precision is not None))
                or (quote is not None and (not valid_pubkey(quote) or not isinstance(amount, str)
                                            or not re.fullmatch(r"[1-9][0-9]{0,19}", amount)
                                            or type(precision) is not int or not 0 <= precision <= 255))):
            raise ValueError("INVALID_EXPECTED_TRADE")
        expected[signature] = result
    return expected


def _observed(tx, signature, mint, owner, decimals):
    event = resolve_history_classification(
        classify(signature, tx, owner), signature, tx, owner, mint, include_program_wallets=True,
    )
    trade = next((row for row in transaction_market_trades(event) if row["mint"] == mint), {})
    movement = wallet_movement(tx, signature, tx.get("slot"), owner, mint, decimals, event, trade)
    side = movement["side"] if movement else None
    token_raw = None
    if side:
        delta = sum(row["post_raw"] - row["pre_raw"] for row in movement["balances"])
        token_raw = str(abs(delta + movement.get("post_trade_outflow_raw", 0)))
    quote_mint, quote_decimals, quote_raw = (movement.get("quote") if movement else None) or (None, None, None)
    return {"side": side, "token_raw": token_raw, "quote_mint": quote_mint,
            "quote_raw": str(quote_raw) if quote_raw is not None else None,
            "quote_decimals": quote_decimals, "unresolved": bool(movement and movement["unresolved"])}


def _annotations_sha(case, expected):
    identity = {key: case[key] for key in ("name", "family", "mint", "owner", "decimals")}
    return digest(canonical({**identity, "transactions": expected}))


def _coverage(cases, expectations):
    names = {case["name"] for case in cases}
    mismatched = []
    for case, expected in zip(cases, expectations):
        reference = REPLAY_BASELINE.get(case["name"])
        if reference and (len(expected) != reference.transactions
                          or _annotations_sha(case, expected) != reference.annotations_sha256):
            mismatched.append(case["name"])
    return {
        "expected_groups": len(REPLAY_BASELINE),
        "expected_transactions": sum(group.transactions for group in REPLAY_BASELINE.values()),
        "supplied_groups": len(cases),
        "supplied_transactions": sum(map(len, expectations)),
        "missing_groups": sorted(REPLAY_BASELINE.keys() - names),
        "extra_groups": sorted(names - REPLAY_BASELINE.keys()),
        "mismatched_groups": sorted(mismatched),
    }


def _checkpoint_originals(case, expected):
    originals = {}
    with closing(JobCheckpoint(Path(case["checkpoint_root"]), case["job_id"], readonly=True)) as checkpoint:
        if (checkpoint.meta["mint"] != case["mint"]
                or checkpoint.meta.get("focus_owner", case["owner"]) != case["owner"]):
            raise ValueError("REPLAY_CHECKPOINT_SCOPE_MISMATCH")
        for entry in checkpoint.entries:
            req = entry["request"]
            if req["channel"] != "rpc" or req["operation"] != "getTransaction" or entry["outcome"] != "OK":
                continue
            signature = req["args"][0][0]
            tx = entry["response"]
            if signature not in expected or tx is None:
                continue
            if tx["transaction"]["signatures"][0] != signature:
                raise ValueError("REPLAY_ORIGINAL_SIGNATURE_MISMATCH")
            if signature in originals and originals[signature] != tx:
                raise ValueError("CONTRADICTORY_REPLAY_ORIGINAL")
            originals[signature] = tx
    return originals


def replay_wallet_trades(manifest, *, mode="complete"):
    """Compare against immutable checkpoint reads. A targeted replay can only report PARTIAL or FAIL."""
    failures, counts = [], Counter()
    result = {"status": "FAIL", "mode": mode, "checked_transactions": 0}
    try:
        if mode not in ("complete", "targeted"):
            raise ValueError("INVALID_REPLAY_MODE")
        raw = Path(manifest).read_bytes()
        data = json.loads(raw)
        if (type(data.get("version")) is not int or data["version"] != 1
                or not isinstance(data["cases"], list) or not data["cases"]):
            raise ValueError("INVALID_REPLAY_MANIFEST")
        cases = data["cases"]
        expectations = [_case_expectations(case) for case in cases]
        if len({case["name"] for case in cases}) != len(cases):
            raise ValueError("DUPLICATE_REPLAY_CASE")
        scoped_inputs = {(case["mint"], case["owner"], signature)
                         for case, expected in zip(cases, expectations) for signature in expected}
        if len(scoped_inputs) != sum(map(len, expectations)):
            raise ValueError("DUPLICATE_REPLAY_TRANSACTION")
        coverage = _coverage(cases, expectations)
        result.update(coverage=coverage, manifest_sha256=sha256(raw).hexdigest())
        if mode == "complete" and (coverage["missing_groups"] or coverage["extra_groups"] or coverage["mismatched_groups"]):
            return {**result, "reason": "CA_WALLET_REPLAY_COVERAGE_MISMATCH"}
        for case, expected in zip(cases, expectations):
            try:
                originals = _checkpoint_originals(case, expected)
            except FileNotFoundError:
                failures.append({"case": case["name"], "fields": ["checkpoint_missing"]})
                continue
            reference = REPLAY_BASELINE.get(case["name"])
            if reference and len(expected) == reference.transactions and expected.keys() == originals.keys():
                signatures = {signature: digest(canonical(tx)) for signature, tx in originals.items()}
                if digest(canonical(signatures)) != reference.originals_sha256:
                    failures.append({"case": case["name"], "fields": ["original_fingerprint"]})
                    continue
            for signature, truth in expected.items():
                tx = originals.get(signature)
                if tx is None:
                    bad = ["original"]
                else:
                    try:
                        actual = _observed(tx, signature, case["mint"], case["owner"], case["decimals"])
                        counts[case["family"]] += 1
                        result["checked_transactions"] += 1
                        bad = [field for field in EXPECTED_FIELDS if actual[field] != truth[field]]
                    except HistoricalAccountEvidenceError:
                        bad = ["wallet_balance_evidence"]
                if bad:
                    failures.append({"case": case["name"], "signature_suffix": signature[-8:], "fields": bad})
    except (OSError, ValueError, AttributeError, KeyError, TypeError, IndexError, CheckpointError, sqlite3.Error):
        return {**result, "reason": "CA_WALLET_REPLAY_INPUT_REJECTED"}
    trade_mints = {case["mint"] for case, expected in zip(cases, expectations)
                   if any(tx["side"] for tx in expected.values())}
    if not failures:
        result["status"] = "PASS" if mode == "complete" else "PARTIAL"
    return {**result, "distinct_trade_mints": len(trade_mints), "families": dict(counts), "mismatches": failures}
