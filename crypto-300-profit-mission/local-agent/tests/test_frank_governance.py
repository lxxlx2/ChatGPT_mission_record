"""Enforce Frank engineering governance, test completeness, and ratchets in pytest."""
from scripts.check_frank_governance import check_governance


def test_frank_governance_ratchets_and_test_inventory_clean():
    violations = check_governance()
    assert violations == [], f"Governance violations: {violations}"


def test_new_helpers_io_and_silent_retries_in_scripts_are_rejected(tmp_path):
    from scripts.check_frank_governance import source_guardrails
    folder = tmp_path / "scripts"
    folder.mkdir()
    path = folder / "history_duplicate.py"
    path.write_text("""
from os import O_NONBLOCK as flag
def _signature(value): pass
class Copy:
    def _balances(self): pass
    async def _instructions(self): pass
    def _uint(self): pass
    def _units(self): pass
try:
    json.loads(b'{}',object_pairs_hook=check)
except Exception as exc:
    state = dict(status="RETRY_PENDING")
""")
    errors = source_guardrails(tmp_path)
    for name in ("_signature", "_balances", "_instructions", "_uint", "_units"):
        assert any(e.startswith("DUPLICATE_HELPER:scripts/") and e.endswith(":" + name) for e in errors)
    assert sum("NEW_INLINE_BOUNDARY_IO" in e for e in errors) == 2
    assert any("SILENT_RECOVERY_ERROR" in e for e in errors)
    assert any("NEW_HISTORY_MODULE" in e for e in errors)
    path.unlink()
    (folder / "frank_local_signal_service.py").write_text("""
try:
    run()
except Exception as exc:
    state = dict(status="RETRY_PENDING", last_error=safe_error(exc))
""")
    assert not source_guardrails(tmp_path)


def test_file_and_line_limits_independent_of_individual_file_limits(tmp_path, monkeypatch):
    from scripts import check_frank_governance as guard
    monkeypatch.setattr(guard, "SOURCE_BUDGET", {"python": (1, 50), "javascript": (1, 1)})
    folder = tmp_path / "mission_agent"
    folder.mkdir()
    (folder / "a.py").write_text("pass")
    (folder / "b.py").write_text("pass")
    (folder / "a.js").write_text("let a\nlet b")
    problems = guard.source_guardrails(tmp_path)
    assert any("SOURCE_BUDGET_EXCEEDED:python" in p for p in problems)
    assert any("SOURCE_BUDGET_EXCEEDED:javascript" in p for p in problems)
