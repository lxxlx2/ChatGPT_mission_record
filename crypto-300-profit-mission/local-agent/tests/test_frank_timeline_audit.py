"""A projection must not define its own expected set of economic legs."""
from copy import deepcopy
import pytest

from scripts.frank_timeline_audit import compare_timeline


def sample():
    identity = dict(signature="same", mint="one", slot=4, at=17, quantity="2", currency="USDC")
    refs, rows = [], []
    for i, side in enumerate(("BUY", "SELL")):
        swap = dict(currency="USDC", instruction_index=i, dex_amount="5.00",
                    wallet_amount="4.9" if i else "5.1", other_outflow="0.1")
        leg = dict(identity, direction=side)
        refs.append(dict(leg, **swap, split=False, raw_sha256="e"*64))
        rows.append(dict(leg, swap_amounts=swap, **{"received" if i else "paid": "5"}))
    return refs, rows


def test_both_sides_even_when_net_token_change_is_zero():
    refs, rows = sample()
    assert compare_timeline(refs, reversed(rows))["status"] == "PASS"
    assert compare_timeline(refs, rows[:1])["missing"] == 1
    assert compare_timeline(refs, rows[:1]*2) == dict(status="FAIL", expected=2, observed=2, missing=1, unexpected=1)
    with pytest.raises(ValueError):
        compare_timeline([], [])
    with pytest.raises(ValueError):
        compare_timeline(refs*2, rows*2)


@pytest.mark.parametrize("field", ["instruction_index", "other_outflow", "wallet_amount", "quantity", "mint"])
def test_identical_row_count_does_not_certify_the_receipt(field):
    refs, rows = sample()
    mutated = deepcopy(rows)
    target = mutated[1] if field in ("mint", "quantity") else mutated[1]["swap_amounts"]
    target[field] = 9 if field == "instruction_index" else "9"
    assert compare_timeline(refs, mutated)["status"] == "FAIL"


def test_split_buy_does_not_appropriate_the_route_cost():
    refs, rows = sample()
    refs[0]["split"] = True
    buy = rows[0]
    buy.pop("paid")
    route = buy["route_payment"] = buy.pop("swap_amounts")
    route["route_amount"] = route.pop("dex_amount")
    assert compare_timeline(refs, rows)["status"] == "PASS"
    buy["paid"] = "5"
    with pytest.raises(ValueError, match="UNPROVEN_COST"):
        compare_timeline(refs, rows)


@pytest.mark.parametrize("index", [0, 1])
def test_in_route_movements_must_match_even_if_net_is_unchanged(index):
    refs, rows = sample()
    incoming, outgoing = ("7", "2") if index else ("2", "7")
    refs[index].update(gross_in=incoming, internal_out=outgoing)
    amounts = rows[index]["swap_amounts"]
    assert compare_timeline(refs, rows)["status"] == "FAIL"
    amounts.update(route_inflow=incoming, route_outflow=outgoing)
    assert compare_timeline(refs, rows)["status"] == "PASS"
    amounts.update(route_inflow=str(int(incoming)+1), route_outflow=str(int(outgoing)+1))
    assert compare_timeline(refs, rows)["status"] == "FAIL"
    amounts["route_inflow"] = "123456"
    assert compare_timeline(refs, rows)["status"] == "FAIL"
    del amounts["route_inflow"]
    with pytest.raises(ValueError):
        compare_timeline(refs, rows)


def test_release_window_cannot_shrink_both_inputs_or_rewrite_a_receipt(tmp_path):
    import json
    from hashlib import sha256
    from scripts.frank_timeline_audit import verify_window
    expected, rows = sample()
    for e in expected:
        e.update(gross_in="0" if e["direction"] == "BUY" else "5",
                 internal_out="5" if e["direction"] == "BUY" else "0")
    ref, actual = tmp_path/"expected", tmp_path/"export"
    ref.write_text(json.dumps(expected))
    actual.write_text(json.dumps(rows))
    pin = sha256(ref.read_bytes()).hexdigest()
    assert verify_window(ref, pin, 2, actual)["status"] == "PASS"
    actual.write_text(json.dumps(rows[:1]))
    assert verify_window(ref, pin, 2, actual)["missing"] == 1
    ref.write_text(json.dumps(expected[:1]))
    assert verify_window(ref, pin, 2, actual)["status"] == "FAIL"
    assert verify_window(ref, sha256(ref.read_bytes()).hexdigest(), 2, actual)["status"] == "FAIL"
    expected[0]["wallet_amount"] = "5"
    ref.write_text(json.dumps(expected))
    rows[0]["swap_amounts"]["wallet_amount"] = "5"
    actual.write_text(json.dumps(rows))
    assert verify_window(ref, sha256(ref.read_bytes()).hexdigest(), 2, actual)["status"] == "FAIL"


def test_frozen_window_command_only_accepts_the_pinned_full_export(tmp_path, capsys, monkeypatch):
    import json
    from hashlib import sha256
    from scripts import accept_frank_rebuild as gate

    monkeypatch.setattr(gate, "_assert_revision", lambda value: value == "9"*40)
    refs, rows = sample()
    for i, ref in enumerate(refs):
        ref.update(gross_in="5" if i else "0", internal_out="0" if i else "5")
    ref_path, actual_path = tmp_path/"ref.json", tmp_path/"actual.json"
    ref_path.write_text(json.dumps(refs))
    actual_path.write_text(json.dumps(rows))
    options = ["--source-sha", "9"*40, "--timeline-only", "--timeline-count", "2",
               "--timeline-reference", str(ref_path), "--timeline-rows", str(actual_path)]
    with pytest.raises(SystemExit):
        gate.main(options)
    capsys.readouterr()
    options += ["--timeline-reference-sha256", sha256(ref_path.read_bytes()).hexdigest()]
    assert gate.main(options) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["trade_timeline"]["observed"] == 2
    assert report["overall_acceptance"] == "PARTIAL"
    actual_path.write_text(json.dumps(rows[:1]))
    ref_path.write_text(json.dumps(refs[:1]))
    assert gate.main(options) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"
