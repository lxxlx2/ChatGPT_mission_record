"""Enforce Frank engineering governance, test completeness, and ratchets in pytest."""
from scripts.check_frank_governance import check_governance


def test_frank_governance_ratchets_and_test_inventory_clean():
    violations = check_governance()
    assert violations == [], f"Governance violations: {violations}"
