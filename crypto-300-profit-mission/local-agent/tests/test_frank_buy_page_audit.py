import copy
import hashlib
import json
import pytest

from scripts.audit_frank_buy_page import compare, main


def sample():
    proof = dict(signature="one", mint="m", action="BUY", slot=71, block_time=300,
                 raw_hash="a"*64, verdict="VERIFIED_MEME", signer=True, role="USDC_payment",
                 observed_at=302, paid="8.25", quantity="40", other_outflow="0.05", wallet_amount="8.3")
    rows = [proof, dict(proof, signature="two", verdict="PENDING", observed_at=None),
            dict(proof, signature="three", action="TOKEN_IN", verdict="NOT_A_BUY")]
    shown = dict(signature="one", mint="m", at=300, name="Test", shown=True)
    quote = dict(currency="USDC", dex_amount="8.25", other_outflow="0.05", wallet_amount="8.30")
    api = dict(shown, slot=71, paid="8.25", quantity="40", currency="USDC", swap_amounts=quote)
    return dict(rows=rows), dict(pages=1, last_cursor=None, dom=[shown], api=[api])


def check(ref, page):
    return compare(ref, page, start=300, end=400, count=3)


def test_positive_window_includes_pending_and_passive_signatures():
    ref, page = sample()
    result = check(ref, page)
    assert result == dict(status="MATCHED_SAVED_WINDOW", signatures=3, buys=2, category_pending=1,
                          eligible=1, page_rows=1, missing=0, unexpected=0, duplicate=0, different=0)


def test_cli_binds_reference_bytes_and_rejects_duplicate_browser_keys(tmp_path, monkeypatch):
    reference, browser = tmp_path / "ref", tmp_path / "browser"
    raw, page = (json.dumps(doc).encode() for doc in sample())
    reference.write_bytes(raw)
    browser.write_bytes(page)
    monkeypatch.setattr("sys.argv", ["audit", "--reference", str(reference), "--browser", str(browser),
                        "--reference-sha256", hashlib.sha256(raw).hexdigest(),
                        "--start", "300", "--end", "400", "--count", "3"])
    assert main() == 0
    for ref, doc in ((raw + b" ", page), (raw, b'{"pages": 1, ' + page[1:])):
        reference.write_bytes(ref)
        browser.write_bytes(doc)
        with pytest.raises(SystemExit) as rejected:
            main()
        assert rejected.value.code == 2


@pytest.mark.parametrize("fault", ["omitted", "duplicate", "pending", "passive", "unknown", "mint",
                                    "paid", "extra", "time", "slot", "quantity"])
def test_actual_display_is_compared_both_ways(fault):
    ref, page = sample()
    dom, api = page["dom"], page["api"]
    if fault == "omitted":
        dom.clear()
        api.clear()
    elif fault in {"duplicate", "pending", "passive", "unknown"}:
        for items in (dom, api):
            items.append(copy.deepcopy(items[0]))
            items[-1]["signature"] = {"duplicate":"one", "pending":"two", "passive":"three",
                                      "unknown":"four"}[fault]
    elif fault == "mint":
        dom[0]["mint"] = api[0]["mint"] = "wrong"
    elif fault == "extra":
        api[0]["swap_amounts"]["other_outflow"] = "0"
    elif fault == "time":
        dom[0]["at"] = api[0]["at"] = 401
    elif fault == "slot":
        api[0]["slot"] += 1
    else:
        api[0][fault] = "8.30"
    assert check(ref, page)["status"] == "MISMATCH"


@pytest.mark.parametrize("fault", ["partial", "reference", "no_positive", "invisible", "time",
                                    "duplicate", "hidden", "not_displayed", "payment"])
def test_incomplete_or_negative_only_cannot_pass(fault):
    ref, page = sample()
    if fault == "partial":
        page["last_cursor"] = "more"
    elif fault == "reference":
        ref["rows"].pop()
    elif fault == "no_positive":
        ref["rows"][0]["verdict"] = "PENDING"
        page["dom"].clear()
        page["api"].clear()
    elif fault == "duplicate":
        ref["rows"][2]["signature"] = "one"
    elif fault == "invisible":
        page["dom"][0]["shown"] = False
    elif fault == "hidden":
        page["dom"].clear()
    elif fault == "not_displayed":
        page["dom"][0]["mint"] = "wrong"
    elif fault == "payment":
        ref["rows"][0]["paid"] = "8.3"
    else:
        ref["rows"][0]["block_time"] = 400
    with pytest.raises(ValueError):
        check(ref, page)
