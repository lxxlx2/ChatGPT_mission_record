"""New synthetic originals exercise corpus coverage without access to any historical CA."""
from contextlib import closing
from copy import deepcopy
from hashlib import sha256, sha512
import json
from pathlib import Path

import pytest

from mission_agent.meme import wallet_trade_replay as replay
from mission_agent.meme.holder_ranks import _b58
from mission_agent.meme.job_checkpoint import JobCheckpoint
from mission_agent.meme.wallet_trade_replay_baseline import ExpectedGroup


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def fresh_key(label):
    return _b58(sha256(label.encode()).digest())


def fresh_signature(label):
    return _b58(sha512(label.encode()).digest())


def write_checkpoint(case, originals):
    limits = {"max_wire_attempts": None, "max_elapsed_seconds": None}
    root, job = Path(case["checkpoint_root"]), case["job_id"]
    JobCheckpoint.create(root, {"job_id": job, "mint": case["mint"], "preset": "standard",
                                "created_at": 1.0, "focus_owner": case["owner"]}, "fixture", limits)
    with closing(JobCheckpoint(root, job)) as checkpoint:
        checkpoint.begin("fixture", limits)
        for signature, tx in originals.items():
            checkpoint.invoke("rpc", "getTransaction", [[signature, {}]], {}, lambda: tx)
        checkpoint.finish("DONE")


def new_group(tmp_path, name, count):
    owner, mint = fresh_key(name + "-owner"), fresh_key(name + "-mint")
    case = {"name": name, "family": "system-transfer", "owner": owner, "mint": mint,
            "decimals": 7, "checkpoint_root": str(tmp_path / "originals"),
            "job_id": fingerprint(name)[:32], "transactions": []}
    originals = {}
    annotations = {}
    for i in range(count):
        sig = fresh_signature(f"{name}/{i}")
        recipient = fresh_key(f"{name}/recipient/{i}")
        originals[sig] = {"slot": 87204 + i, "blockTime": 1782934400 + i, "meta": {
            "err": None, "fee": 5000, "preBalances": [900089, 1200], "postBalances": [894977, 1312],
            "preTokenBalances": [], "postTokenBalances": [], "innerInstructions": [], "logMessages": []},
            "transaction": {"signatures": [sig], "message": {
                "accountKeys": [{"pubkey": owner, "signer": True}, {"pubkey": recipient, "signer": False}],
                "instructions": [{"programId": "1" * 32, "parsed": {"type": "transfer", "info": {
                    "source": owner, "destination": recipient, "lamports": 112}}}]}}}
        annotations[sig] = {"side": None, "token_raw": None, "quote_mint": None,
                            "quote_raw": None, "quote_decimals": None, "unresolved": False}
        case["transactions"].append({"signature": sig, **annotations[sig]})
    write_checkpoint(case, originals)
    stable_group = {key: case[key] for key in ("name", "owner", "mint", "family", "decimals")}
    reference = ExpectedGroup(count, fingerprint({**stable_group, "transactions": annotations}),
                              fingerprint({key: fingerprint(tx) for key, tx in originals.items()}))
    return case, originals, reference


@pytest.fixture
def sample(tmp_path, monkeypatch):
    names = ("synthetic-lamport-transfer", "synthetic-change-of-payee")
    groups = [new_group(tmp_path, name, i + 2) for i, name in enumerate(names)]
    monkeypatch.setattr(replay, "REPLAY_BASELINE", {c["name"]: ref for c, _, ref in groups})
    cases = [c for c, _, _ in groups]
    return cases, groups[0][1]


def verify(tmp_path, cases, **options):
    path = tmp_path / "supplied.json"
    path.write_text(json.dumps({"version": 1, "cases": cases}))
    return replay.replay_wallet_trades(path, **options)


def test_frozen_v4_size_and_unrelated_two_row_input(tmp_path):
    assert len(replay.REPLAY_BASELINE) == 10
    assert sum(group.transactions for group in replay.REPLAY_BASELINE.values()) == 168
    case, _, _ = new_group(tmp_path, "unrelated-two", 2)
    result = verify(tmp_path, [case])
    assert result["status"] == "FAIL"
    assert result["coverage"]["expected_transactions"] == 168
    assert result["coverage"]["supplied_transactions"] == 2
    assert len(result["coverage"]["missing_groups"]) == 10
    assert result["checked_transactions"] == 0


def test_exact_scoped_originals_pass_after_reordering_and_relocation(sample, tmp_path):
    cases, _ = sample
    relocated = tmp_path / "relocated"
    Path(cases[0]["checkpoint_root"]).rename(relocated)
    for case in cases:
        case["checkpoint_root"] = str(relocated)
        case["transactions"].reverse()
    result = verify(tmp_path, cases[::-1])
    assert result["status"] == "PASS"
    assert result["mode"] == "complete"
    assert result["checked_transactions"] == 5
    assert result["coverage"] == {"expected_transactions": 5, "supplied_transactions": 5,
                                  "expected_groups": 2, "supplied_groups": 2,
                                  "missing_groups": [], "extra_groups": [], "mismatched_groups": []}


@pytest.mark.parametrize("change", [
    "drop_group", "drop_row", "swap_equal_size_signatures", "move_row", "owner", "mint",
    "decimals", "family", "annotated_outcome", "rename_group", "extra_group", "extra_row",
])
def test_incomplete_or_substituted_manifest_never_reaches_originals(sample, tmp_path, change):
    cases, _ = sample
    a, b = cases
    if change == "drop_group":
        cases.pop()
    elif change == "drop_row":
        a["transactions"].pop()
    elif change == "swap_equal_size_signatures":
        a["transactions"][1], b["transactions"][1] = b["transactions"][1], a["transactions"][1]
    elif change == "move_row":
        a["transactions"].append(b["transactions"].pop())
    elif change in {"mint", "owner"}:
        a[change] = fresh_key(change + "-changed")
    elif change == "decimals":
        a["decimals"] += 1
    elif change == "family":
        a["family"] = "altered family"
    elif change == "annotated_outcome":
        a["transactions"][0]["unresolved"] = True
    elif change == "rename_group":
        b["name"] = "renamed group"
    elif change == "extra_group":
        cases.append({**a, "name": "third group", "owner": fresh_key("third")})
    elif change == "extra_row":
        a["transactions"].append({**a["transactions"][0], "signature": fresh_signature("bonus")})
    result = verify(tmp_path, cases)
    assert result["status"] == "FAIL"
    assert result["reason"] == "CA_WALLET_REPLAY_COVERAGE_MISMATCH"
    assert result["checked_transactions"] == 0


@pytest.mark.parametrize("kind", ["same_signature", "duplicate_group", "renamed_duplicate_scope"])
def test_duplicate_inputs_are_rejected_even_for_targeted_replay(sample, tmp_path, kind):
    cases, _ = sample
    if kind == "same_signature":
        cases[0]["transactions"].append(cases[0]["transactions"][0])
    else:
        c = deepcopy(cases[0])
        if kind == "renamed_duplicate_scope":
            c["name"] += "-copy"
        cases.append(c)
    for mode in ("complete", "targeted"):
        result = verify(tmp_path, cases, mode=mode)
        assert result["status"] == "FAIL"
        assert result["checked_transactions"] == 0


@pytest.mark.parametrize("kind", ["body", "missing", "wrong_request_signature", "different_wallet"])
def test_actual_checkpoint_originals_must_match_even_with_exact_annotations(sample, tmp_path, kind):
    cases, originals = sample
    case = cases[0]
    replacement = deepcopy(originals)
    first = next(iter(replacement))
    case["checkpoint_root"] = str(tmp_path / "replacement")
    if kind == "body":
        replacement[first]["blockTime"] += 7
    elif kind == "missing":
        del replacement[first]
    elif kind == "wrong_request_signature":
        replacement[first]["transaction"]["signatures"] = [fresh_signature("wrong")]
    scope = {**case, "owner": fresh_key("wrong scope")} if kind == "different_wallet" else case
    write_checkpoint(scope, replacement)
    for mode in ("complete", "targeted"):
        result = verify(tmp_path, cases, mode=mode)
        assert result["status"] == "FAIL"
        if kind == "body":
            assert result["mismatches"] == [{"case": case["name"], "fields": ["original_fingerprint"]}]
        elif kind == "missing":
            assert result["mismatches"][0]["fields"] == ["original"]
            assert result["checked_transactions"] == 4
        else:
            assert result["reason"] == "CA_WALLET_REPLAY_INPUT_REJECTED"


def test_targeted_diagnostic_can_match_one_original_but_cannot_certify_full_coverage(sample, tmp_path):
    cases, _ = sample
    assert verify(tmp_path, cases, mode="targeted")["status"] == "PARTIAL"
    one = {**cases[0], "transactions": cases[0]["transactions"][:1]}
    result = verify(tmp_path, [one], mode="targeted")
    assert result["status"] == "PARTIAL"
    assert result["checked_transactions"] == 1
    assert result["coverage"]["expected_transactions"] == 5
    assert result["coverage"]["supplied_transactions"] == 1
    one["transactions"][0]["unresolved"] = True
    result = verify(tmp_path, [one], mode="targeted")
    assert result["status"] == "FAIL"
    assert result["mismatches"][0]["fields"] == ["unresolved"]


@pytest.mark.parametrize("mode", ["complete", "targeted", "unknown"])
def test_empty_manifest_cannot_claim_replay(tmp_path, mode):
    result = verify(tmp_path, [], mode=mode)
    assert result["status"] == "FAIL"
    assert result["checked_transactions"] == 0


@pytest.mark.parametrize("mode", ["complete", "targeted"])
def test_absent_whole_checkpoint_names_group_and_checks_remaining_group(sample, tmp_path, mode):
    cases, _ = sample
    omitted = cases[0]
    omitted["checkpoint_root"] = str(tmp_path / "absent-originals")
    result = verify(tmp_path, cases, mode=mode)
    assert result["status"] == "FAIL"
    assert result["mismatches"] == [{"case": omitted["name"], "fields": ["checkpoint_missing"]}]
    assert result["checked_transactions"] == len(cases[1]["transactions"])
    assert not Path(omitted["checkpoint_root"]).exists()
