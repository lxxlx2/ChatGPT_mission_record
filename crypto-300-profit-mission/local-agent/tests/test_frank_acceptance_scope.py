"""A successful fixture job must identify every acceptance phase it omitted."""
import json

import pytest

from scripts import accept_frank_rebuild as runner


REVISION = "3ed29c157d28a2464677de2730e9dc4b9b9d7a54"


def invoke(capsys, *flags):
    code = runner.main(["--source-sha", REVISION, *flags])
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize(("python_status", "node_status", "ending_sha_matches", "exit_code"), [
    ("PASS", "PASS", True, 0),
    ("PASS", "BLOCKED", True, 1),
    ("FAIL", "PASS", True, 1),
    ("PASS", "PASS", False, 1),
])
def test_ci_fixture_verdict_separates_other_phases(
    monkeypatch, capsys, python_status, node_status, ending_sha_matches, exit_code
):
    revisions = iter((True, ending_sha_matches))
    monkeypatch.setattr(runner, "_assert_revision", lambda _: next(revisions))
    monkeypatch.setattr(runner, "_pytest", lambda *args: {"status": python_status})
    monkeypatch.setattr(runner, "_run", lambda *args, **kw: {"status": node_status})

    def unexpected(*args, **kwargs):
        pytest.fail("Fixture-only run started a different phase")

    for phase in ("_wallet", "_chrome", "replay_wallet_trades"):
        monkeypatch.setattr(runner, phase, unexpected)
    code, result = invoke(capsys, "--offline-fixtures-only")
    assert code == exit_code
    assert result["status"] == ("PASS" if code == 0 else "FAIL")
    assert result["overall_acceptance"] == ("PARTIAL" if code == 0 else "FAIL")
    assert set(result["not_run"]) == {
        "isolated_chrome", "ca_wallet_replay", "supplied_wallet_window",
        "live_ca_freshness_and_latency", "real_recipient_delivery",
    }
    assert result["gate_scope"] == "OFFLINE_PYTHON_AND_NODE_FIXTURES"
    assert result["source_intact"] == ending_sha_matches


@pytest.mark.parametrize("flags", [
    ["--offline-fixtures-only", "--require-ca-wallet-replay"],
    ["--offline-fixtures-only", "--chrome"],
    ["--offline-fixtures-only", "--max-index-p95-seconds", "22"],
    ["--offline-fixtures-only", "--ca-wallet-replay-manifest", "fresh.json"],
    ["--offline-fixtures-only", "--allow-partial"],
    ["--ca-wallet-replay-mode", "targeted"],
    ["--require-ca-wallet-replay", "--ca-wallet-replay-mode", "targeted",
     "--ca-wallet-replay-manifest", "fresh.json"],
])
def test_conflicting_requirement_never_silently_disappears(flags, monkeypatch):
    monkeypatch.setattr(runner, "_assert_revision", lambda sha: pytest.fail("should reject arguments first"))
    with pytest.raises(SystemExit) as error:
        runner.main(["--source-sha", REVISION, *flags])
    assert error.value.code == 2


def test_optional_targeted_replay_never_satisfies_complete_acceptance(monkeypatch, capsys):
    monkeypatch.setattr(runner, "_assert_revision", lambda _: True)
    monkeypatch.setattr(runner, "_run", lambda *args, **kw: {"status": "PASS"})

    def targeted(path, *, mode):
        assert path.name == "new-set.json" and mode == "targeted"
        return {"status": "PARTIAL", "checked_transactions": 5}

    monkeypatch.setattr(runner, "replay_wallet_trades", targeted)
    code, result = invoke(capsys, "--allow-partial", "--ca-wallet-replay-mode", "targeted",
                          "--ca-wallet-replay-manifest", "new-set.json")
    assert code == 2 and result["status"] == "PARTIAL"
    assert result["ca_wallet_replay"]["checked_transactions"] == 5
