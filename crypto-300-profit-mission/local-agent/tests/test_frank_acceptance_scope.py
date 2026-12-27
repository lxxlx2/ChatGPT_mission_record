"""A successful fixture job must identify every acceptance phase it omitted."""
import json

import pytest

from scripts import accept_frank_rebuild as runner


REVISION = "3ed29c157d28a2464677de2730e9dc4b9b9d7a54"


def test_gate_keeps_regressions_and_collects_domain_suites():
    required = {
        "ca_unlimited_free_jobs", "dashboard_http_burst", "frank_notification_audit",
        "meme_historical_account_scan", "meme_independent_check_lifecycle",
        "meme_independent_full_accounts", "meme_no_pool_roles", "ca_meteora_opening",
        "ca_origin_checkpoint", "ca_wallet_pnl", "frank_swap_projection", "frank_swap_amounts",
        "mission_control_delivery", "mission_meme_review_tools",
    }
    assert {f"tests/test_{name}.py" for name in required} <= set(runner.PYTHON_TESTS)
    for path in (runner.ROOT / "tests").glob("test_*"):
        if path.name.startswith(("test_ca_", "test_frank_", "test_meme_", "test_pump_", "test_dbc_")):
            if path.suffix == ".py":
                assert f"tests/{path.name}" in runner.PYTHON_TESTS
            if path.name.endswith("_ui.mjs"):
                assert f"tests/{path.name}" in runner.NODE_TESTS
    assert "tests/test_frank_ca_number_format.mjs" in runner.NODE_TESTS
    for active in (
        "tests/test_narrative_supplement.py",
        "tests/test_control_health_freshness.py",
        "tests/test_audit_frank_signature_pages.py",
        "tests/test_sol_usd_normalization.py",
        "tests/test_sol_usd_shadow_v1.py",
        "tests/test_sol_usdc_shadow_replay_helpers.py",
        "tests/test_frank_governance.py",
        "tests/test_frank_runtime_io.py",
        "tests/test_frank_collection_health.py",
    ):
        assert active in runner.PYTHON_TESTS
    all_py = {path.relative_to(runner.ROOT).as_posix()
              for path in (runner.ROOT / "tests").rglob("test_*.py")}
    assert all_py <= set(runner.PYTHON_TESTS) | set(runner.EXEMPT_NON_FRANK_PYTHON_TESTS)
    assert set(runner.PYTHON_TESTS).isdisjoint(runner.EXEMPT_NON_FRANK_PYTHON_TESTS)
    all_js = {path.relative_to(runner.ROOT).as_posix()
              for path in (runner.ROOT / "tests").rglob("test_*.*js")}
    accounted_js = set(runner.NODE_TESTS) | set(runner.CHROME_TESTS) | set(runner.BUNDLED_IN_REBUILD_CHROME_TESTS)
    assert all_js == accounted_js
    for suite in (runner.PYTHON_TESTS, runner.NODE_TESTS, runner.CHROME_TESTS, runner.BUNDLED_IN_REBUILD_CHROME_TESTS):
        assert len(suite) == len(set(suite))
        assert all((runner.ROOT / path).is_file() for path in suite)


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
    ["--offline-fixtures-only", "--isolated-chrome-only"],
    ["--isolated-chrome-only", "--chrome"],
    ["--isolated-chrome-only", "--require-wallet-window"],
    ["--isolated-chrome-only", "--allow-partial"],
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


def test_required_integration_suites_cannot_disappear_with_a_deleted_file():
    for suite in ("server_feature_wiring", "frank_state_invariants", "frank_public_markets",
                  "frank_public_labels", "frank_usd_fault_matrix", "frank_signal_loop_recovery"):
        assert f"tests/test_{suite}.py" in runner.REQUIRED_PYTHON_TESTS


def test_history_worker_browser_failure_fails_chrome_gate(monkeypatch):
    monkeypatch.setenv("FRANK_CHROME", runner.sys.executable)
    monkeypatch.setattr(runner.importlib.util, "find_spec", lambda _: True)
    monkeypatch.setattr(runner, "_has_node_playwright", lambda: True)
    runs = []

    def outcome(command, **kwargs):
        runs.append(command[-1])
        return {"status": "FAIL" if command[-1] == "tests/test_frank_ca_browser.mjs" else "PASS"}

    monkeypatch.setattr(runner, "_run", outcome)
    result = runner._chrome()
    assert result["status"] == "FAIL"
    assert result["ca_history_worker"]["status"] == "FAIL"
    assert sorted(runs) == sorted([
        "tests/test_frank_ca_browser.mjs", "tests/test_frank_rebuild_browser.cjs",
        "tests/test_frank_parallel_ca_browser.cjs",
        "tests/test_frank_rebuild_buys.py::test_browser_default_entry_filters_and_prefills_ca",
        "tests/test_frank_collection_health.py::test_browser_collection_gaps_and_repair",
    ])


def test_research_replay_is_required_and_browser_modules_are_actually_loaded():
    assert "tests/research/test_frank_git_real_transfer_replay.py" in runner.REQUIRED_PYTHON_TESTS
    assert runner._fixture_env()["FRANK_EXPECT_REAL_GIT_REPLAY"] == "1"
    body = (runner.ROOT / "tests/test_frank_rebuild_browser.cjs").read_text()
    for suite in runner.BUNDLED_IN_REBUILD_CHROME_TESTS:
        assert f"await require('./{suite.removeprefix('tests/')}')(chrome)" in body


def test_fixture_gate_rejects_a_silent_skip_in_a_passing_suite(tmp_path):
    suite = tmp_path / "test_new_evidence.py"
    suite.write_text("import pytest\ndef test_ok(): pass\ndef test_evidence(): pytest.skip('no archive')\n")
    outcome = runner._pytest(str(suite))
    assert (outcome["status"], outcome["exit_code"]) == ("FAIL", 1)


@pytest.mark.parametrize(("status", "intact", "expected_code"), [
    ("PASS", True, 0), ("FAIL", True, 1), ("BLOCKED", True, 1), ("PASS", False, 1),
])
def test_chrome_job_checks_source_both_times_and_never_releases(monkeypatch, capsys, status, intact, expected_code):
    revisions = iter((True, intact))
    monkeypatch.setattr(runner, "_assert_revision", lambda _: next(revisions))
    monkeypatch.setattr(runner, "_chrome", lambda: {"status": status})

    def unexpected(*args, **kwargs):
        pytest.fail("Chrome-only job started an unrelated phase")

    for phase in ("_wallet", "_pytest", "_run", "replay_wallet_trades"):
        monkeypatch.setattr(runner, phase, unexpected)
    code, result = invoke(capsys, "--isolated-chrome-only")
    assert code == expected_code
    assert result["isolated_chrome"]["status"] == status
    assert result["source_intact"] == intact
    assert result["status"] == ("PASS" if code == 0 else "FAIL")
    assert result["overall_acceptance"] == ("PARTIAL" if code == 0 else "FAIL")
    assert result["release"]["status"] == "NO_GO"
    assert set(result["not_run"]) == {
        "isolated_python", "isolated_node", "ca_wallet_replay", "supplied_wallet_window",
        "live_ca_freshness_and_latency", "real_recipient_delivery",
    }


def test_missing_chrome_executable_is_not_a_passing_gate(tmp_path, monkeypatch):
    monkeypatch.setenv("FRANK_CHROME", str(tmp_path / "absent"))
    assert runner._chrome() == {"status": "BLOCKED", "reason": "LOCAL_CHROME_REQUIRED"}


def test_only_the_two_browser_cases_move_to_isolated_chrome(monkeypatch, capsys):
    monkeypatch.setattr(runner, "_assert_revision", lambda _: True)
    monkeypatch.setenv("FRANK_CHROME", runner.sys.executable)
    monkeypatch.setenv("FRANK_TEST_CHROMIUM", "untrusted")
    monkeypatch.setattr(runner.importlib.util, "find_spec", lambda _: True)
    monkeypatch.setattr(runner, "_has_node_playwright", lambda: True)
    calls = []

    def capture(command, *, env):
        if runner.OFFLINE_PYTEST in command:
            calls.append((command, env))
        return {"status": "FAIL" if "test_browser_collection_gaps_and_repair" in command[-1] else "PASS"}

    monkeypatch.setattr(runner, "_run", capture)
    code, _ = invoke(capsys, "--offline-fixtures-only")
    assert code == 0 and len(calls) == 1
    command, environment = calls.pop()
    browser_cases = [
        "tests/test_frank_collection_health.py::test_browser_collection_gaps_and_repair",
        "tests/test_frank_rebuild_buys.py::test_browser_default_entry_filters_and_prefills_ca",
    ]
    assert [arg for arg in command if arg.startswith("--deselect=")] == ["--deselect=" + test for test in browser_cases]
    assert command[-len(runner.PYTHON_TESTS):] == runner.PYTHON_TESTS
    assert "FRANK_TEST_CHROMIUM" not in environment and "FRANK_CHROME" not in environment
    assert "tests/test_frank_collection_health.py" in runner.REQUIRED_PYTHON_TESTS
    report = runner._chrome()
    assert report["status"] == report["collection_health"]["status"] == "FAIL"
    assert report["local_http"]["status"] == "PASS"
    assert sorted(cmd[-1] for cmd, _ in calls) == browser_cases
    for _, env in calls:
        assert env["FRANK_TEST_CHROMIUM"] == env["FRANK_CHROME"] == runner.sys.executable


@pytest.mark.parametrize("body", [
    "test.skip('no data',()=>{});", "test.todo('later');", "",
    "test('ok',()=>{}); test.skip('missing',()=>{});",
])
def test_node_success_exit_does_not_mask_an_omission(tmp_path, body):
    suite = tmp_path / 'test_omitted.cjs'
    suite.write_text("const test = require('node:test');\n"+body)
    assert runner._run(('node','--test',str(suite)),env=runner._fixture_env())["status"] == "FAIL"


def test_independent_inventory_survives_a_shrinking_directory(monkeypatch):
    import importlib
    from pathlib import Path
    from scripts import check_frank_governance as governance
    filenames = {'test_frank_full_reuse.py', 'test_frank_late_category.py',
                 'test_frank_ca_task_identity.mjs'}
    walk = Path.rglob
    with monkeypatch.context() as m:
        m.setattr(Path, "rglob", lambda p, pattern: (q for q in walk(p, pattern) if q.name not in filenames))
        try:
            importlib.reload(runner)
            m.setattr(governance, "_load_accept_module", lambda:runner)
            errors = str(governance.check_governance())
            for name in filenames:
                assert name in errors
        finally:
            m.undo()
            importlib.reload(runner)
