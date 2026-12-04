from contextlib import closing
import json

import pytest

from mission_agent.meme import wallet_trade_replay as replay
from mission_agent.meme.holder_ranks import _b58
from mission_agent.meme.job_checkpoint import JobCheckpoint
from mission_agent.market.sol_usd import WSOL


@pytest.fixture
def matrix(tmp_path, monkeypatch):
    owner, first, second = (_b58(bytes([n]) * 32) for n in range(1, 4))
    budgets = {"max_wire_attempts": None, "max_elapsed_seconds": None}
    root = tmp_path / "checkpoints"
    cases = []
    for n, (mint, family, side) in enumerate(((first, "pump-native", "SELL"), (second, "wrapped-sol", "BUY")), 1):
        job, signature = f"{n:032x}", str(n + 1) * 87
        expected = {"side": side, "token_raw": "55", "quote_mint": WSOL,
                    "quote_raw": "20", "quote_decimals": 9, "unresolved": False}
        JobCheckpoint.create(root, {"job_id": job, "mint": mint, "preset": "standard",
                                    "created_at": 1., "focus_owner": owner}, "fixture", budgets)
        with closing(JobCheckpoint(root, job)) as checkpoint:
            checkpoint.begin("fixture", budgets)
            checkpoint.invoke("rpc", "getTransaction", [[signature, {}]], {}, lambda: {"transaction": {"signatures": [signature]}, "annotated": expected})
            checkpoint.finish("DONE")
        cases.append({"name": f"case-{n}", "family": family, "checkpoint_root": str(root),
                      "job_id": job, "mint": mint, "owner": owner, "decimals": 6,
                      "transactions": [{"signature": signature, **expected}]})
    monkeypatch.setattr(replay, "_observed", lambda tx, *_: tx["annotated"])
    return tmp_path / "manifest.json", {"version": 1, "cases": cases}


def test_two_ca_wallet_matrix_matches_bound_checkpoint_originals(matrix):
    path, data = matrix
    path.write_text(json.dumps(data))
    result = replay.replay_wallet_trades(path, mode="targeted")
    assert result["status"] == "PARTIAL"
    assert result["distinct_trade_mints"] == result["checked_transactions"] == 2
    assert result["families"] == {"pump-native": 1, "wrapped-sol": 1}


@pytest.mark.parametrize("field,value", [("token_raw", "56"), ("quote_raw", "21"), ("signature", "7" * 87)])
def test_saved_matrix_fails_for_incorrect_token_payment_or_missing_original(matrix, field, value):
    path, data = matrix
    data["cases"][0]["transactions"][0][field] = value
    path.write_text(json.dumps(data))
    result = replay.replay_wallet_trades(path, mode="targeted")
    assert result["status"] == "FAIL"
    assert result["mismatches"][0]["fields"] == ["original" if field == "signature" else field]


def test_single_ca_and_wrong_wallet_scope_cannot_pass(matrix):
    path, data = matrix
    path.write_text(json.dumps({**data, "cases": data["cases"][:1]}))
    assert replay.replay_wallet_trades(path)["reason"] == "CA_WALLET_REPLAY_COVERAGE_MISMATCH"
    data["cases"][0]["owner"] = _b58(bytes([8]) * 32)
    path.write_text(json.dumps(data))
    assert replay.replay_wallet_trades(path, mode="targeted")["reason"] == "CA_WALLET_REPLAY_INPUT_REJECTED"
