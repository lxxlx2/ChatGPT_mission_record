"""Run the fixed-SHA Frank acceptance matrix against isolated fixtures."""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from mission_agent.meme.wallet_trade_replay import replay_wallet_trades
from mission_agent.signals.reconciliation import ReconciliationError, reconcile_snapshot


ROOT = Path(__file__).resolve().parents[1]
# Keep required suites explicit so a rename or deletion fails the gate. Also
# collect new domain suites without waiting for another edit to this list.
REQUIRED_PYTHON_TESTS = (
    "tests/test_frank_nontrade_window.py", "tests/test_frank_negative_notifications.py",
    "tests/test_frank_increment.py",
    "tests/test_frank_scanner_service_recovery.py", "tests/test_frank_model_recovery.py",
    "tests/test_frank_category_history.py", "tests/test_frank_usd_recovery.py",
    "tests/test_frank_local_signals.py", "tests/test_frank_v1.py",
    "tests/test_frank_category_capture.py", "tests/test_frank_auto_buy_category.py",
    "tests/test_frank_configured_rpc.py", "tests/test_frank_historical_usd_tick.py", "tests/test_frank_usd_source.py",
    "tests/test_frank_buy_page_audit.py", "tests/test_frank_usdc_supplements.py",
    "tests/test_frank_usd_automatic.py", "tests/test_frank_usd_worker.py",
    "tests/test_frank_historical_holder_compare.py", "tests/test_meme_market_and_rpc.py",
    "tests/test_frank_rebuild_buys.py", "tests/test_frank_rebuild_delivery.py",
    "tests/test_frank_buy_latency_percentiles.py", "tests/test_frank_staged_person_scope.py",
    "tests/test_frank_rebuild_acceptance.py", "tests/test_frank_multiple_buys.py",
    "tests/test_frank_acceptance_runner.py", "tests/test_frank_acceptance_scope.py",
    "tests/test_frank_ca_wallet_trade_replay_coverage.py", "tests/test_frank_ca_contract_permission_coverage.py",
    "tests/test_frank_multi_buy_proof.py",
    "tests/test_frank_activity_paging.py",
    "tests/test_frank_evidence_manifests.py", "tests/test_frank_archived_wallet_facts.py",
    "tests/test_frank_scanner_reconciliation.py", "tests/test_frank_wallet_reconciliation_v2.py",
    "tests/test_ca_job_checkpoint.py", "tests/test_frank_ca_job_rpc_budget.py",
    "tests/test_ca_secondary_checkpoint.py", "tests/test_frank_parallel_ca_scopes.py",
    "tests/test_frank_independent_sample_identity.py", "tests/test_meme_pool_vaults.py",
    "tests/test_frank_ca_market_series.py", "tests/test_frank_ca_scoped_analyzer.py",
    "tests/test_meme_top_account_context.py", "tests/test_meme_holder_ranks.py",
    "tests/test_meme_special_roles.py", "tests/test_meme_pool_holder_roles.py",
    "tests/test_frank_ca_launch_flow.py", "tests/test_meme_market_parity.py",
    "tests/test_dbc_history_payment.py", "tests/test_meme_history_context_classification.py",
    "tests/test_ca_wallet_pnl.py", "tests/test_ca_pump_mayhem_history.py", "tests/test_pump_direct_history.py",
    "tests/test_frank_ca_wallet_trade_replay.py", "tests/test_frank_saved_wallet_detail.py",
    "tests/test_meme_historical_accounts.py", "tests/test_meme_transaction_batch.py",
    "tests/test_mission_control_dashboard.py", "tests/test_meme_ca_trader_ui.py",
    "tests/research/test_frank_dashboard_priority_layout.py",
    "tests/research/test_frank_git_real_transfer_replay.py",
    "tests/test_frank_ca_holder_role_parity.py",
    "tests/test_ca_unlimited_free_jobs.py", "tests/test_dashboard_http_burst.py",
    "tests/test_frank_notification_audit.py", "tests/test_meme_historical_account_scan.py",
    "tests/test_meme_independent_check_lifecycle.py", "tests/test_meme_independent_full_accounts.py",
    "tests/test_meme_no_pool_roles.py", "tests/test_ca_meteora_opening.py",
    "tests/test_ca_origin_checkpoint.py", "tests/test_inspect_frank_solana_root_window.py",
    "tests/test_frank_swap_amounts.py", "tests/test_frank_swap_projection.py",
    "tests/test_frank_archive_receipt.py", "tests/test_frank_route_payment.py", "tests/test_frank_empty_seconds.py",
    "tests/test_server_feature_wiring.py", "tests/test_frank_state_invariants.py",
    "tests/test_frank_public_markets.py", "tests/test_frank_public_labels.py", "tests/test_frank_multitick.py",
    "tests/test_frank_usd_fault_matrix.py", "tests/test_frank_signal_loop_recovery.py",
    "tests/test_frank_collection_health.py",
)
# Explicitly exempt only genuinely non-Frank / legacy sibling suites so any new
# Frank / Meme / Mission-Control test enters PYTHON_TESTS automatically.
EXEMPT_NON_FRANK_PYTHON_TESTS = frozenset({
    "tests/test_fomo_crosschain.py",
    "tests/test_monster_archive.py",
    "tests/test_monster_fm.py",
    "tests/test_monster_gt_v1.py",
    "tests/test_monster_v2.py",
    "tests/test_monster_v3.py",
    "tests/test_monster_v3_replay.py",
    "tests/test_phase1.py",
    "tests/test_phase2a.py",
    "tests/test_phase2b.py",
    "tests/test_price.py",
    "tests/test_price_forensics.py",
    "tests/test_price_v2.py",
})
# Discovery admits new suites. A separate, checked-in lower bound prevents
# discovery and the caller from silently shrinking together on deletion.
_INVENTORY = Path(__file__).with_name("frank_required_suites.txt").read_text().splitlines()
REQUIRED_PYTHON_TESTS = tuple(sorted(set(REQUIRED_PYTHON_TESTS).union(
    path for path in _INVENTORY if path.endswith(".py")
)))
PYTHON_TESTS = tuple(sorted(set(REQUIRED_PYTHON_TESTS) | {
    path.relative_to(ROOT).as_posix()
    for path in (ROOT / "tests").rglob("test_*.py")
    if path.relative_to(ROOT).as_posix() not in EXEMPT_NON_FRANK_PYTHON_TESTS
}))
# The real-browser suites run separately with --chrome and an isolated profile.
CHROME_PYTHON_PHASES = {
    "local_http": "tests/test_frank_rebuild_buys.py::test_browser_default_entry_filters_and_prefills_ca",
    "collection_health": "tests/test_frank_collection_health.py::test_browser_collection_gaps_and_repair",
}
CHROME_NODE_PHASES = {
    "intercepted_assets": "tests/test_frank_rebuild_browser.cjs",
    "ca_worker": "tests/test_frank_parallel_ca_browser.cjs",
    "ca_history_worker": "tests/test_frank_ca_browser.mjs",
}
CHROME_TESTS = tuple(CHROME_NODE_PHASES.values())
# Executed inside tests/test_frank_rebuild_browser.cjs via require().
BUNDLED_IN_REBUILD_CHROME_TESTS = (
    "tests/test_frank_live_list_browser.cjs",
    "tests/test_frank_pending_browser.cjs",
    "tests/test_frank_signals_browser.cjs",
)
NODE_TESTS = tuple(sorted({path for path in _INVENTORY if path.endswith("js")} | {
    "tests/test_frank_ca_get_resume.mjs", "tests/test_frank_ca_report_render.mjs",
    "tests/test_frank_ca_number_format.mjs", "tests/test_frank_f01_failure_state.cjs",
    "tests/test_frank_f01_source_only.cjs",
} | {path.relative_to(ROOT).as_posix() for path in (ROOT / "tests").rglob("test_*.*js")
     if not path.stem.endswith("_browser")
     and path.relative_to(ROOT).as_posix() not in CHROME_TESTS + BUNDLED_IN_REBUILD_CHROME_TESTS}))

# Tests can bind and use their own temporary loopback endpoints. Never contact
# the installed Dashboard or a data provider from the Python acceptance process.
OFFLINE_PYTEST = """
import ipaddress
import socket
import sys

def local_fixture_only(event, args):
    if event == "socket.getaddrinfo":
        host, port = args[:2]
    elif event in {"socket.gethostbyname", "socket.gethostbyaddr"}:
        host, port = args[0], None
    elif event in {"socket.bind", "socket.connect", "socket.sendto"}:
        sock, address = args[:2]
        if sock.family == socket.AF_UNIX:
            return
        if sock.family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple):
            raise RuntimeError("ACCEPTANCE_FIXTURE_SOCKET_REQUIRED")
        host, port = address[:2]
    else:
        return
    if port in {8765, 8766, "8765", "8766"}:
        raise RuntimeError("ACCEPTANCE_INSTALLED_PORT_BLOCKED")
    if host in (None, "localhost", "localhost."):
        return
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except (ValueError, TypeError):
        loopback = False
    if not loopback:
        raise RuntimeError("ACCEPTANCE_EXTERNAL_NETWORK_BLOCKED")

sys.addaudithook(local_fixture_only)
import pytest

class RequiredCases:
    def __init__(self):
        self.deselected = []
        self.skipped = []

    def pytest_collection_finish(self, session):
        required = {arg for arg in sys.argv[1:] if arg.endswith(".py")}
        received = {item.nodeid.split("::", 1)[0] for item in session.items}
        self.skipped.extend(sorted(required - received))

    def pytest_deselected(self, items):
        self.deselected.extend(item.nodeid for item in items)

    def pytest_runtest_logreport(self, report):
        if report.skipped:
            self.skipped.append(report.nodeid)

    pytest_collectreport = pytest_runtest_logreport

cases = RequiredCases()
status = pytest.main(sys.argv[1:], plugins=[cases])
expected = [a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--deselect=")]
if not status and (cases.skipped or cases.deselected != expected):
    print("UNEXPECTED_TEST_OMISSION", cases.skipped, cases.deselected, file=sys.stderr)
    status = 1
raise SystemExit(status)
"""


def _git(*args):
    return subprocess.check_output(("git", *args), cwd=ROOT, text=True).strip()


def _assert_revision(expected):
    if re.fullmatch("[0-9a-f]{40}", expected) is None:
        return False
    try:
        return (_git("rev-parse", "HEAD") == expected
                and not _git("status", "--porcelain", "--untracked-files=all"))
    except (OSError, subprocess.CalledProcessError):
        return False


# Every entry is witnessed inside the corresponding scenario, including the
# three suites awaited by the first Node process. A zero exit alone is no proof.
BROWSER_CASES = {
    "intercepted_assets": ("buys_and_ca", "signals", "pending", "live_list"),
    "ca_worker": ("parallel_ca",), "ca_history_worker": ("ca_history",),
    "local_http": ("buy_filter",), "collection_health": ("gap_repair",),
}


def _browser_cases(command):
    if Path(command[0]).name == "node" and not any(x in command for x in ("--test", "-e", "--eval")):
        for name, path in CHROME_NODE_PHASES.items():
            if command[-1] == path:
                return BROWSER_CASES[name]
        return ()  # unregistered direct runners must never pass
    for name, path in CHROME_PYTHON_PHASES.items():
        if command[-1] == path:
            return BROWSER_CASES[name]


def _run(command, *, env=None):
    started = time.monotonic()
    tap = Path(command[0]).name == "node" and any(flag in command for flag in ("--test", "-e", "--eval"))
    cases = _browser_cases(command)
    if tap:
        command = (command[0], "--test-reporter=tap", *command[1:])
    try:
        result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE if tap or cases is not None else sys.stderr,
                                text=True, env=env, timeout=240)
    except subprocess.TimeoutExpired:
        return {"status": "FAIL", "reason": "ISOLATED_TEST_TIMEOUT"}
    except OSError:
        return {"status": "BLOCKED", "reason": "RUNNER_UNAVAILABLE"}
    counts = {}
    if cases is not None:
        sys.stderr.write(result.stdout)
        seen = re.findall(r"^FRANK_CASE (.*)$", result.stdout, re.M)
        expected = [f"{name} {step}" for name in cases for step in ("start", "asserted", "done")]
        if not cases or seen != expected:
            return {"status": "FAIL", "reason": "BROWSER_CASE_MISSING_OR_INVALID", "expected": list(cases)}
        counts["verified_cases"] = list(cases)
    if tap:
        sys.stderr.write(result.stdout)
        # Node reports a file with no test definitions as one passing test.
        files = {str(v) for v in command if str(v).endswith((".cjs", ".mjs", ".js"))}
        files.update(str((ROOT / path).resolve()) for path in tuple(files))
        titles = set(re.findall(r"^# Subtest: (.+)$", result.stdout, re.M))
        for key in ("tests", "pass", "fail", "cancelled", "skipped", "todo"):
            matches = re.findall(rf"^# {key} ([0-9]+)$", result.stdout, re.M)
            if len(matches) != 1:
                return {"status": "FAIL", "reason": "INVALID_NODE_SUMMARY"}
            counts[key] = int(matches[0])
        if (files & titles or counts["tests"] == 0 or counts["pass"] != counts["tests"]
                or any(counts[key] for key in ("fail", "cancelled", "skipped", "todo"))):
            return {"status": "FAIL", "reason": "NODE_FAILURE_OR_OMISSION", **counts}
    return {"status": "PASS" if result.returncode == 0 else "FAIL", **counts,
            "exit_code": result.returncode, "seconds": round(time.monotonic()-started, 3)}


def _fixture_env():
    env = {key: os.environ[key] for key in (
        "PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "TZ", "FRANK_PLAYWRIGHT_MODULE",
    ) if key in os.environ}
    env.update(FRANK_PYTHON=sys.executable, NO_PROXY="*", no_proxy="*", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               FRANK_EXPECT_REAL_GIT_REPLAY="1")
    return env


def _pytest(*args, env=None):
    return _run((sys.executable, "-B", "-c", OFFLINE_PYTEST,
                 "-q", "-p", "no:cacheprovider", *args), env=env or _fixture_env())


def _has_node_playwright():
    try:
        probe = subprocess.run(
            ("node", "-e", "require.resolve(process.env.FRANK_PLAYWRIGHT_MODULE || 'playwright')"),
            cwd=ROOT,
            env=_fixture_env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        return probe.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _chrome():
    binary = Path(os.environ.get("FRANK_CHROME") or os.environ.get("FRANK_TEST_CHROMIUM")
                  or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return {"status": "BLOCKED", "reason": "LOCAL_CHROME_REQUIRED"}
    registry = [*CHROME_NODE_PHASES, *CHROME_PYTHON_PHASES]
    paths = [*CHROME_NODE_PHASES.values(), *CHROME_PYTHON_PHASES.values()]
    cases = [case for group in BROWSER_CASES.values() for case in group]
    if (sorted(registry) != sorted(BROWSER_CASES) or len(paths) != len(set(paths))
            or len(cases) != len(set(cases)) or len(cases) != len(paths) + len(BUNDLED_IN_REBUILD_CHROME_TESTS)):
        return {"status": "FAIL", "reason": "BROWSER_REGISTRY_INCOMPLETE"}
    has_node_pw = _has_node_playwright()
    has_python_pw = importlib.util.find_spec("playwright") is not None
    if not has_node_pw and not has_python_pw:
        return {"status": "BLOCKED", "reason": "PLAYWRIGHT_REQUIRED"}
    env = {**_fixture_env(), "FRANK_CHROME": str(binary), "FRANK_TEST_CHROMIUM": str(binary),
           "FRANK_PYTHON": sys.executable}
    blocked_node = {"status": "BLOCKED", "reason": "NODE_PLAYWRIGHT_REQUIRED"}
    phases = {
        phase: _run(("node", path), env=env) if has_node_pw else blocked_node
        for phase, path in CHROME_NODE_PHASES.items()
    }
    for phase, test in CHROME_PYTHON_PHASES.items():
        phases[phase] = (_pytest('-s', test, env=env) if has_python_pw
                         else {"status": "BLOCKED", "reason": "PYTHON_PLAYWRIGHT_REQUIRED"})
    if any(phase["status"] == "FAIL" for phase in phases.values()):
        status = "FAIL"
    elif all(phase["status"] == "PASS" for phase in phases.values()):
        status = "PASS"
    else:
        status = "BLOCKED"
    return {"status": status, **phases}


def _wallet(args):
    if args.snapshot is None:
        return {"status": "BLOCKED", "reason": "INDEPENDENT_WINDOW_REQUIRED"}
    evidence = (args.qualifications, args.qualifications_sha256, args.qualification_as_of)
    page = getattr(args, "negative_window_page", None)
    extra = {"negative_window_page": page} if page is not None else {}
    try:
        report = reconcile_snapshot(
            args.snapshot, args.snapshot_sha256, args.reference, args.reference_sha256,
            scanner_source_id=args.scanner_source_id,
            buy_qualifications=evidence if args.qualifications is not None else None,
            buy_archive_root=args.buy_archive_root, buy_legacy_archive_root=args.buy_legacy_archive_root,
            **extra,
        )
    except ReconciliationError:
        return {"status": "FAIL", "reason": "WINDOW_INPUT_REJECTED"}
    fields = (
        "status", "scope", "start_slot", "end_slot", "scanner_cursor_slot",
        "reference_signatures", "unexpected_indexed_signatures", "stages",
        "snapshot_sha256", "reference_sha256", "reference_capture_sha256",
        "reference_provenance", "signal_evidence", "buy_admission", "negative_window", "classification_provenance",
    )
    return {key: report[key] for key in fields if key in report}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-sha", required=True)
    scoped = parser.add_mutually_exclusive_group()
    scoped.add_argument("--offline-fixtures-only", action="store_true",
                        help="Run and score only the Python and Node fixture suites")
    scoped.add_argument("--isolated-chrome-only", action="store_true",
                        help="Require the isolated browser fixtures without rerunning the offline job")
    parser.add_argument("--allow-partial", action="store_true",
                        help="Exit zero after required offline checks; does not indicate release approval")
    parser.add_argument("--chrome", action="store_true", help="Require isolated Chrome with local Playwright")
    parser.add_argument("--require-wallet-window", action="store_true",
                        help="Require a matched window and per-transaction buy evidence")
    parser.add_argument("--max-index-p95-seconds", type=float,
                        help="Apply an explicit SLA to complete timing samples from the supplied window")
    parser.add_argument("--ca-wallet-replay-manifest", type=Path, help="Annotated saved CA wallet checkpoints")
    parser.add_argument("--ca-wallet-replay-mode", choices=("complete", "targeted"), default="complete")
    parser.add_argument("--require-ca-wallet-replay", action="store_true",
                        help="Require a multi-CA match before the scoped offline gate passes")
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--snapshot-sha256")
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--reference-sha256")
    parser.add_argument("--scanner-source-id")
    parser.add_argument("--qualifications", type=Path)
    parser.add_argument("--qualifications-sha256")
    parser.add_argument("--qualification-as-of", type=int)
    parser.add_argument("--buy-archive-root", type=Path, help="Trusted absolute archive directory for legacy buys")
    parser.add_argument("--buy-legacy-archive-root", type=Path, help="Optional second trusted archive directory")
    parser.add_argument("--negative-window-page", type=Path,
                        help="Verify nontrade V1 exclusions against a saved finalized page and originals")
    scoped.add_argument("--timeline-only", action="store_true")
    parser.add_argument("--timeline-reference", type=Path)
    parser.add_argument("--timeline-reference-sha256")
    parser.add_argument("--timeline-count", type=int)
    parser.add_argument("--timeline-rows", type=Path)
    args = parser.parse_args(argv)
    inputs = (args.timeline_reference, args.timeline_reference_sha256, args.timeline_count, args.timeline_rows)
    if args.timeline_only or any(v is not None for v in inputs):
        if None in inputs or args.offline_fixtures_only or args.isolated_chrome_only:
            parser.error("provide the complete frozen timeline and export in a compatible scope")
    if args.negative_window_page is not None and args.buy_archive_root is None:
        parser.error("negative window requires the receipt archive and pinned window")
    window = (args.snapshot, args.snapshot_sha256, args.reference,
              args.reference_sha256, args.scanner_source_id)
    qualification = (args.qualifications, args.qualifications_sha256, args.qualification_as_of)
    scoped_only = args.offline_fixtures_only or args.isolated_chrome_only or args.timeline_only
    if scoped_only and (
        args.allow_partial or args.chrome or args.require_wallet_window or args.require_ca_wallet_replay
        or any(value is not None for value in (*window, *qualification, args.ca_wallet_replay_manifest,
                                               args.buy_archive_root, args.buy_legacy_archive_root,
                                               args.max_index_p95_seconds))
        or args.ca_wallet_replay_mode != "complete"
    ):
        parser.error("a single-phase gate cannot include other acceptance requirements")
    if args.ca_wallet_replay_mode == "targeted" and (
        args.ca_wallet_replay_manifest is None or args.require_ca_wallet_replay
    ):
        parser.error("targeted replay needs a manifest and cannot satisfy a required complete replay")
    if ((any(value is not None for value in window) and None in window)
            or (any(value is not None for value in qualification)
                and (None in qualification or None in window))):
        parser.error("supply all of the window inputs, and all qualification inputs if used")
    if ((args.buy_archive_root is not None and (None in qualification or not args.buy_archive_root.is_absolute()))
            or (args.buy_legacy_archive_root is not None
                and (args.buy_archive_root is None or not args.buy_legacy_archive_root.is_absolute()))):
        parser.error("supply buy qualification inputs and absolute archive paths, with the primary archive first")
    threshold = args.max_index_p95_seconds
    if threshold is not None and (not math.isfinite(threshold) or threshold <= 0):
        parser.error("P95 threshold must be finite and positive")
    if not _assert_revision(args.source_sha):
        print(json.dumps({"status": "FAIL", "reason": "SOURCE_SHA_OR_WORKTREE_MISMATCH",
                          "release": {"status": "NO_GO"}}))
        return 1

    timeline = {"status": "BLOCKED", "reason": "FROZEN_TIMELINE_REQUIRED"}
    if args.timeline_reference is not None:
        if __package__:
            from .frank_timeline_audit import verify_window
        else:
            from frank_timeline_audit import verify_window
        timeline = verify_window(*inputs)
    if args.timeline_only:
        phases = {"trade_timeline": timeline}
        scope = "FROZEN_TRADE_TIMELINE"
        omitted = ["isolated_python", "isolated_node", "isolated_chrome"]
    elif args.isolated_chrome_only:
        phases = {"isolated_chrome": _chrome()}
        scope = "ISOLATED_CHROME_FIXTURES"
        omitted = ["isolated_python", "isolated_node"]
    else:
        # The omission guard compares the exact ordered list pytest collects.
        browser_only = sorted(CHROME_PYTHON_PHASES.values())
        python = _pytest(*(f"--deselect={test}" for test in browser_only), *PYTHON_TESTS)
        node = _run(("node", "--test", *NODE_TESTS), env=_fixture_env())
        phases = {"isolated_python": python, "isolated_node": node}
        scope = "OFFLINE_PYTHON_AND_NODE_FIXTURES"
        omitted = ["isolated_chrome"]
    if scoped_only:
        intact = _assert_revision(args.source_sha)
        passed = intact and all(phase["status"] == "PASS" for phase in phases.values())
        print(json.dumps({
            "status": "PASS" if passed else "FAIL", "gate_scope": scope,
            "overall_acceptance": "PARTIAL" if passed else "FAIL",
            "source_sha": args.source_sha, "source_intact": intact, "trade_timeline": timeline, **phases,
            "not_run": [*omitted, "ca_wallet_replay", "supplied_wallet_window",
                        "live_ca_freshness_and_latency", "real_recipient_delivery"],
            "release": {"status": "NO_GO", "reason": "OUTSIDE_OFFLINE_ACCEPTANCE_SCOPE"},
        }, sort_keys=True))
        return 0 if passed else 1
    chrome = (_chrome() if args.chrome
              else {"status": "BLOCKED", "reason": "ISOLATED_CHROME_NOT_RUN"})
    wallet = _wallet(args)
    ca_replay = {"status": "BLOCKED", "reason": "CA_WALLET_REPLAY_MANIFEST_REQUIRED"}
    if args.ca_wallet_replay_manifest is not None:
        if args.ca_wallet_replay_mode == "targeted":
            ca_replay = replay_wallet_trades(args.ca_wallet_replay_manifest, mode="targeted")
        else:
            ca_replay = replay_wallet_trades(args.ca_wallet_replay_manifest)
    buys = wallet.get("buy_admission", {})
    signal_status = (wallet.get("signal_evidence") or {}).get("status")
    signal_complete = signal_status in {"NOT_EXPECTED", "MATCHED_WITHIN_SUPPLIED_WINDOW"}
    window_matched = (wallet["status"] == buys.get("status") == "MATCHED_WITHIN_SUPPLIED_WINDOW")
    wallet_has_expected_buy = (buys.get("counts") or {}).get("EXPECTED_IN", 0) > 0
    timing = buys.get("chain_to_index", {})
    index_p95 = timing.get("p95_seconds")
    sla = {"status": "NOT_SCORED", "reason": "THRESHOLD_NOT_SET"}
    if threshold is not None:
        if not window_matched or index_p95 is None or not timing["sample_count"] or timing["unknown_count"]:
            sla = {"status": "BLOCKED", "reason": "COMPLETE_SCORABLE_WINDOW_REQUIRED"}
        else:
            sla = {"status": "PASS" if index_p95 <= threshold else "FAIL",
                   "threshold_seconds": threshold, "p95_seconds": index_p95,
                   "sample_count": timing["sample_count"]}
    source_intact = _assert_revision(args.source_sha)
    failures = (not source_intact or any(row["status"] != "PASS" for row in (python, node))
                or (args.chrome and chrome["status"] != "PASS")
                or signal_status in {"GAPS", "FAIL"} or wallet["status"] in {"GAPS", "FAIL"} or sla["status"] == "FAIL"
                or ca_replay["status"] == "FAIL" or timeline["status"] == "FAIL")
    required_evidence_missing = ((args.require_wallet_window and not (window_matched and wallet_has_expected_buy and signal_complete))
                                or (args.require_ca_wallet_replay and ca_replay["status"] != "PASS")
                                or (args.snapshot is not None and not signal_complete)
                                or ca_replay["status"] == "PARTIAL" or sla["status"] == "BLOCKED")
    report = {
        "status": "FAIL" if failures else "PARTIAL",
        "source_sha": args.source_sha, "source_intact": source_intact,
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "gate_scope": "ISOLATED_FIXTURES_AND_OPTIONAL_OFFLINE_WALLET_WINDOW",
        "deployment": "NO_GO",
        "isolated_python": python, "isolated_node": node, "isolated_chrome": chrome,
        "trade_timeline": timeline, "supplied_wallet_window": wallet, "wallet_index_sla": sla, "ca_wallet_replay": ca_replay,
        "live_ca_freshness_and_latency": {"status": "BLOCKED", "reason": "LIVE_MEASUREMENT_REQUIRED"},
        "real_recipient_delivery": {"status": "NOT_VERIFIED"},
        "release": {"status": "NO_GO", "reason": "OUTSIDE_OFFLINE_ACCEPTANCE_SCOPE"},
    }
    print(json.dumps(report, sort_keys=True))
    return 1 if failures else 2 if required_evidence_missing or not args.allow_partial else 0


if __name__ == "__main__":
    raise SystemExit(main())
