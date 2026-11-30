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
from .job_checkpoint import CheckpointError, JobCheckpoint
from .wallet_pnl_evidence import wallet_movement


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
    token_raw = str(abs(sum(row["post_raw"] - row["pre_raw"] for row in movement["balances"]))) if side else None
    quote_mint, quote_decimals, quote_raw = (movement.get("quote") if movement else None) or (None, None, None)
    return {"side": side, "token_raw": token_raw, "quote_mint": quote_mint,
            "quote_raw": str(quote_raw) if quote_raw is not None else None,
            "quote_decimals": quote_decimals, "unresolved": bool(movement and movement["unresolved"])}


def replay_wallet_trades(manifest):
    """Read only complete, hash-checked checkpoint records; never call an RPC."""
    failures, counts, tested = [], Counter(), 0
    try:
        raw = Path(manifest).read_bytes()
        data = json.loads(raw)
        if type(data.get("version")) is not int or data["version"] != 1 or not isinstance(data["cases"], list):
            raise ValueError("INVALID_REPLAY_MANIFEST")
        cases = data["cases"]
        expectations = [_case_expectations(case) for case in cases]
        if len({case["name"] for case in cases}) != len(cases):
            raise ValueError("DUPLICATE_REPLAY_CASE")
        positives = [(case, row) for case, expected in zip(cases, expectations)
                     for row in expected.values() if row["side"]]
        mints = {case["mint"] for case, _ in positives}
        if (len(mints) < 2 or len({case["family"] for case, _ in positives}) < 2
                or {row["side"] for _, row in positives} != {"BUY", "SELL"}
                or not any(case["family"] == "pump-native" and row["side"] == "SELL" and row["quote_raw"]
                           for case, row in positives)):
            raise ValueError("INSUFFICIENT_REPLAY_MATRIX")
        for case, expected in zip(cases, expectations):
            with closing(JobCheckpoint(Path(case["checkpoint_root"]), case["job_id"], readonly=True)) as checkpoint:
                if (checkpoint.meta["mint"] != case["mint"]
                        or checkpoint.meta.get("focus_owner", case["owner"]) != case["owner"]):
                    raise ValueError("REPLAY_CHECKPOINT_SCOPE_MISMATCH")
                originals = {}
                for entry in checkpoint.entries:
                    req = entry["request"]
                    if req["channel"] != "rpc" or req["operation"] != "getTransaction" or entry["outcome"] != "OK":
                        continue
                    signature = req["args"][0][0]
                    tx = entry["response"]
                    if signature in expected and isinstance(tx, dict):
                        if signature in originals and originals[signature] != tx:
                            raise ValueError("CONTRADICTORY_REPLAY_ORIGINAL")
                        originals[signature] = tx
            for signature, truth in expected.items():
                counts[case["family"]] += 1
                tested += 1
                tx = originals.get(signature)
                if tx is None:
                    bad = ["original"]
                else:
                    try:
                        actual = _observed(tx, signature, case["mint"], case["owner"], case["decimals"])
                        bad = [field for field in EXPECTED_FIELDS if actual[field] != truth[field]]
                    except HistoricalAccountEvidenceError:
                        bad = ["wallet_balance_evidence"]
                if bad:
                    failures.append({"case": case["name"], "signature_suffix": signature[-8:], "fields": bad})
    except (OSError, ValueError, AttributeError, KeyError, TypeError, IndexError, CheckpointError, sqlite3.Error):
        return {"status": "FAIL", "reason": "CA_WALLET_REPLAY_INPUT_REJECTED"}
    return {"status": "FAIL" if failures else "PASS", "distinct_trade_mints": len(mints),
            "checked_transactions": tested, "families": dict(counts), "mismatches": failures,
            "manifest_sha256": sha256(raw).hexdigest()}
