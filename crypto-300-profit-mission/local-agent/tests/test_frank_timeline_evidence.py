"""D07. Frozen same-signature legs and independently priced synthetic trades."""
from hashlib import sha256
import json

import pytest

from mission_agent.signals.policy import USDC
from scripts.frank_timeline_audit import verify_window
from test_frank_timeline_audit import sample


def window():
    refs, rows = sample()
    for i, ref in enumerate(refs):
        ref.update(gross_in="5" if i else "0", internal_out="0" if i else "5",
                   quote_mint=USDC, quote_decimals=6)
        rows[i]["raw_sha256"] = ref["raw_sha256"]
    # 5 USDC / (4 USDC per SOL) * (6 USD per SOL) = 7.5 USD for 2 tokens.
    refs[0]["usd_path"] = [
        dict(base="SOL", quote="USDC", price="4", at=17, venue="A", source_sha256="a"*64),
        dict(base="SOL", quote="USD", price="6", at=17, venue="B", source_sha256="b"*64),
    ]
    rows[0].update(estimated_spent_usd="7.50", estimated_entry_price_usd="3.75",
                   usd_estimate_basis="PAYMENT_ASSET_CROSS_SAME_SECOND",
                   usd_estimate_bridge="SOL", usd_estimate_venues=["A", "B"])
    return refs, rows


def verify(tmp_path, refs, rows):
    ref, actual = tmp_path / "reference.json", tmp_path / "observed.json"
    ref.write_text(json.dumps(refs))
    actual.write_text(json.dumps(rows))
    return verify_window(ref, sha256(ref.read_bytes()).hexdigest(), 2, actual)


def test_equal_second_order_is_checked_separately_from_leg_identity(tmp_path):
    refs, rows = window()
    report = verify(tmp_path, refs, rows)
    assert report["status"] == report["display_order"] == report["leg_set"] == "PASS"
    assert report["usd_reference_legs"] == 1 and report["usd_sources"] == "SUPPLIED_PATHS_ONLY"
    rows.reverse()
    report = verify(tmp_path, refs, rows)
    assert report["leg_set"] == "PASS"
    assert report["status"] == report["display_order"] == "FAIL"


@pytest.mark.parametrize("changes", [
    {"estimated_spent_usd": "123456", "estimated_entry_price_usd": "0.001"},
    {"estimated_spent_usd": "7.500001"}, {"estimated_entry_price_usd": "3.750001"},
    {"estimated_spent_usd": None}, {"usd_estimate_bridge": "ETH"},
    {"usd_estimate_venues": ["B", "A"]}, {"usd_estimate_venues": None},
    {"quote_decimals": 9}, {"quote_mint": "other"}, {"raw_sha256": "c"*64},
])
def test_wrong_or_missing_projection_evidence(tmp_path, changes):
    refs, rows = window()
    rows[0].update(changes)
    assert verify(tmp_path, refs, rows)["status"] == "FAIL"


@pytest.mark.parametrize("changes", [
    {"at": 18}, {"quote": "USDT"}, {"base": "ETH"}, {"source_sha256": ""},
    {"price": "0"}, {"price": "4.000001"},
])
def test_repinned_invalid_or_repriced_path(tmp_path, changes):
    refs, rows = window()
    refs[0]["usd_path"][0].update(changes)
    assert verify(tmp_path, refs, rows)["status"] == "FAIL"


def test_unproven_usd_values_are_not_accepted(tmp_path):
    refs, rows = window()
    del refs[0]["usd_path"]
    assert verify(tmp_path, refs, rows)["status"] == "FAIL"


def test_one_original_per_signature_even_if_both_rows_and_reference_agree(tmp_path):
    refs, rows = window()
    refs[1]["raw_sha256"] = rows[1]["raw_sha256"] = "f"*64
    assert verify(tmp_path, refs, rows)["status"] == "FAIL"


def test_repinning_both_sides_does_not_create_subunit_usdc(tmp_path):
    refs, rows = window()
    refs[1].update(wallet_amount="4.8999999", other_outflow="0.1000001")
    rows[1]["swap_amounts"].update(wallet_amount="4.8999999", other_outflow="0.1000001")
    assert verify(tmp_path, refs, rows)["status"] == "FAIL"
