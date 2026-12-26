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
