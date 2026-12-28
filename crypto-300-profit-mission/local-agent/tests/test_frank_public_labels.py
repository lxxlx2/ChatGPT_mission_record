"""Free category coverage from independent public catalogues, no CA query."""
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError

import pytest

from mission_agent.meme.holder_ranks import _b58
from mission_agent.signals.buy_admission import BACKPACK_MINT

A, B, C = [_b58(bytes([n]) * 32) for n in [93, 94, 95]]
T = 1_760_000_000
CONTRACTS = "https://api.coinpaprika.com/v1/contracts/sol-solana"
TAGS = "https://api.coinpaprika.com/v1/tags?additional_fields=coins"
CR = "https://api.coinranking.com/v2/coins?tags%5B%5D=meme&limit=100"
NEXT = CR + "&offset=100"
DETAIL = "https://api.coinranking.com/v2/coin/example-12"


def raw(obj):
    return json.dumps(obj).encode()


def tag(name, ids):
    return dict(id=name, coins=ids)


def contract(mint=A, key="cat", kind="SPL", active=True):
    return dict(address=mint, type=kind, id=key, active=active)


def coin(mint=B, key="example-12", tags=None):
    return dict(uuid=key, name="Cat", contractAddresses=["solana/" + mint],
                tags=tags if tags is not None else ["meme", "solana-meme"])


def page(rows, total=1):
    return raw(dict(status="success", data=dict(stats=dict(total=total), coins=rows)))


def responses():
    return {CONTRACTS: raw([contract()]),
            TAGS: raw([tag("sol-token", ["cat"]), tag("meme-coin", ["cat"])]),
            CR: page([coin()]), DETAIL: raw(dict(status="success", data=dict(coin=coin())))}


def test_read_has_no_side_effect_and_never_claims_a_future_observation(tmp_path):
    from mission_agent.mission_control.frank_public_labels import read_catalog, refresh_catalog

    assert read_catalog(tmp_path, [A]) == {}
    assert list(tmp_path.iterdir()) == []
    replies = responses()
    refresh_catalog(tmp_path, [A], T, replies.__getitem__)
    assert not read_catalog(tmp_path, [A], as_of=T-1)
    assert read_catalog(tmp_path, [A], as_of=T)[A].status == "VERIFIED_MEME"
    assert not read_catalog(tmp_path, [B], as_of=T)


@pytest.mark.parametrize("records,sol,meme,negative,status", [
    ([contract()], ["cat"], ["cat"], [], "VERIFIED_MEME"),
    ([contract(kind="Other")], ["cat"], ["cat"], [], "VERIFIED_MEME"),
    ([contract(kind="Other")], [], ["cat"], [], None),
    ([contract(kind="ERC20")], ["cat"], ["cat"], [], None),
    ([contract(active=False)], ["cat"], ["cat"], [], None),
    ([contract(mint=A.lower())], ["cat"], ["cat"], [], None),
    ([contract(BACKPACK_MINT)], ["cat"], ["cat"], [], None),
    ([contract()], ["cat"], ["cat-elsewhere"], [], None),
    ([contract(), contract(B)], ["cat"], ["cat"], [], None),
    ([contract(), contract(key="other-id")], ["cat"], ["cat"], [], None),
    ([contract()], ["cat"], ["cat"], ["cat"], "PENDING"),
])
def test_exact_contract_and_taxonomy_in_both_directions(tmp_path, records, sol, meme, negative, status):
    from mission_agent.mission_control.frank_public_labels import read_catalog, refresh_catalog

    replies = {CONTRACTS: raw(records), TAGS: raw([tag("sol-token", sol),
               tag("meme-coin", meme), tag("stablecoin", negative)]), CR: page([], total=0)}
    refresh_catalog(tmp_path, [A, BACKPACK_MINT], T, replies.__getitem__)
    found = read_catalog(tmp_path, [A, BACKPACK_MINT])
    assert BACKPACK_MINT not in found
    assert (found[A].status if A in found else None) == status
    if status == "PENDING":
        assert found[A].source == "CATEGORY_EVIDENCE_CONFLICT"


@pytest.mark.parametrize("detail,status", [
    (coin(), "VERIFIED_MEME"), (coin(C), None), (coin(key="other"), None),
    (coin(tags=["spl"]), None), (coin(tags=["meme", "stablecoin"]), "PENDING"),
    (dict(coin(), contractAddresses=["ethereum/"+B]), None),
    (dict(coin(), contractAddresses=["solana/"+B, "solana/"+C]), None),
])
def test_only_unique_catalogue_match_fetches_details_then_rechecks_identity_and_tags(tmp_path, detail, status):
    from mission_agent.mission_control.frank_public_labels import read_catalog, refresh_catalog

    replies = responses()
    replies[CR] = page([coin(C, key="token-" + str(i)) for i in range(100)], 101)
    replies[NEXT] = page([coin()], 101)
    replies[DETAIL] = raw(dict(status="success", data=dict(coin=detail)))
    calls = []

    def fetch(url):
        calls.append(url)
        return replies[url]

    for t in (T, T+60, T+120):
        refresh_catalog(tmp_path, [B], t, fetch)
    assert calls.count(NEXT) == calls.count(DETAIL) == 1
    assert all(B not in url for url in calls)
    found = read_catalog(tmp_path, [B])
    assert (found[B].status if B in found else None) == status


def test_source_cooldown_not_shared_and_no_requests_for_empty_scope(tmp_path):
    from mission_agent.mission_control.frank_public_labels import read_catalog, refresh_catalog

    replies, calls = responses(), []

    def fetch(url):
        calls.append(url)
        if url == CONTRACTS and calls.count(CONTRACTS) == 1:
            raise HTTPError(url, 429, "slow down", {"Retry-After": "180"}, None)
        return replies[url]

    refresh_catalog(tmp_path, [], T, fetch)
    assert not calls
    for t in [T, T+60, T+120]:
        refresh_catalog(tmp_path, [A, B], t, fetch)
    assert calls.count(CONTRACTS) == 1
    assert set(read_catalog(tmp_path)) == {B}
    refresh_catalog(tmp_path, [A, B], T+181, fetch)
    assert set(read_catalog(tmp_path)) == {A, B}
    assert calls.count(CR) == calls.count(DETAIL) == 1


def test_resume_on_disk_corruption_and_process_exit(tmp_path):
    from mission_agent.mission_control.frank_public_labels import audit_catalog, read_catalog

    for i, body in enumerate([responses(), responses(), responses(), responses()]):
        # Separate interpreter each time. Kill the first process after the first
        # response persisted, before any category could have been inferred.
        code = """
import os, sys
from pathlib import Path
from mission_agent.mission_control.frank_public_labels import refresh_catalog
root = Path(sys.argv[1])
def fetch(url):
    with (root/'calls').open('a') as f:
        print(url, file=f)
    if url == tags and cycle == 0:
        os._exit(77)
    return answers[url]
refresh_catalog(root, mints, now, fetch)
"""
        args = dict(answers=body, cycle=i, tags=TAGS, mints=[A, B], now=T+i*180)
        result = subprocess.run([sys.executable, "-c", f"globals().update({args!r})\n"+code, str(tmp_path)],
                                cwd=Path(__file__).parents[1], timeout=15)
        assert result.returncode == (77 if i == 0 else 0)
        if i == 2:
            assert set(read_catalog(tmp_path)) == {A, B}
            receipt, = tmp_path.rglob("cr-coin-example-12.capture")
            receipt.write_bytes(b"bad evidence")
            assert audit_catalog(tmp_path)["invalid"] == 1
            assert set(read_catalog(tmp_path)) == {A}
    calls = (tmp_path / "calls").read_text().splitlines()
    assert calls.count(CONTRACTS) == calls.count(CR) == 1
    assert calls.count(DETAIL) == 2
    assert set(read_catalog(tmp_path)) == {A, B}
    assert audit_catalog(tmp_path)["invalid"] == 0
    assert any(p.read_bytes() == b"bad evidence" for p in tmp_path.rglob("*") if p.is_file())


def test_directory_churn_cannot_erase_proven_buys_or_mask_new_conflicts(tmp_path):
    from mission_agent.mission_control.frank_public_labels import audit_catalog, read_catalog, refresh_catalog

    initial = responses()
    for t in (T, T+60):
        refresh_catalog(tmp_path, [A, B], t, initial.__getitem__)
    prior = read_catalog(tmp_path)
    assert set(prior) == {A, B}
    # The next background tick sees only still-unclassified purchases.
    # A has disappeared and B is no longer on today's ranked list.
    rotated = {CONTRACTS: raw([contract(C, key="new")]),
               TAGS: raw([tag("meme-coin", ["new"]), tag("sol-token", ["new"])]),
               CR: page([], total=0)}
    refresh_catalog(tmp_path, [C], T+86401, rotated.__getitem__)
    after = read_catalog(tmp_path)
    assert after.get(A) == prior[A]
    assert after.get(B) == prior[B]
    assert after[C].status == "VERIFIED_MEME"
    # Today's index now attaches explicit negative evidence to A. It must
    # conflict with the retained proof and not silently win by timestamp.
    rotated[CONTRACTS] = raw([contract(C, key="new"), contract()])
    rotated[TAGS] = raw([tag("meme-coin", ["new"]), tag("sol-token", ["new", "cat"]),
                         tag("stablecoin", ["cat"])])
    refresh_catalog(tmp_path, [C], T+2*86401, rotated.__getitem__)
    assert read_catalog(tmp_path)[A].source == "CATEGORY_EVIDENCE_CONFLICT"
    assert audit_catalog(tmp_path)["invalid"] == 0
    archive, = tmp_path.rglob("*.capture.gz")
    archive.write_bytes(b"tampered retained proof")
    assert audit_catalog(tmp_path)["invalid"] == 1
    assert A not in read_catalog(tmp_path)
    assert read_catalog(tmp_path)[B] == prior[B]


def test_listing_does_not_publish_unrequested_mints_or_requery_an_existing_directory(tmp_path):
    from mission_agent.mission_control.frank_public_labels import read_catalog, refresh_catalog

    replies = responses()
    replies[CONTRACTS] = raw([contract(), contract(C, key="next")])
    replies[TAGS] = raw([tag("meme-coin", ["cat", "next"]), tag("sol-token", ["cat", "next"])])
    refresh_catalog(tmp_path, [A], T, replies.__getitem__)
    assert set(read_catalog(tmp_path)) == {A}
    refresh_catalog(tmp_path, [C], T+60, lambda url: pytest.fail(url))
    assert set(read_catalog(tmp_path)) == {A, C}


def test_first_background_refresh_of_unscoped_originals_keeps_prior_positive(tmp_path):
    from mission_agent.mission_control.frank_public_labels import read_catalog, refresh_catalog
    replies = responses()
    refresh_catalog(tmp_path, [A], T, replies.__getitem__)
    path = tmp_path/'labels/cp.capture'
    pair = json.loads(path.read_bytes())
    del pair['cp-tags']['scope']
    path.write_bytes(raw(pair))
    original = read_catalog(tmp_path,as_of=T)[A]
    refresh_catalog(tmp_path,[C],T+120,replies.__getitem__)
    assert read_catalog(tmp_path,as_of=T+121)[A] == original


def test_missing_manual_file_does_not_hide_public_only_buy(tmp_path):
    from mission_agent.mission_control.frank_buys import read_buys
    from mission_agent.mission_control.frank_public_labels import refresh_catalog
    from mission_agent.signals.store import Ledger
    from test_frank_rebuild_buys import put, AS_OF
    db = tmp_path / 'ledger.sqlite'
    ledger = Ledger(db)
    put(ledger, 8124, mint=A)
    ledger.db.close()
    def rows(scope):
        return read_buys(db,tmp_path/'absent',as_of=AS_OF,scope=scope,
                         category_index_path=tmp_path/'frank-buy-category-index.json')['rows']
    assert [x['mint'] for x in rows('pending')] == [A]
    refresh_catalog(tmp_path/'frank-public-coverage-v1',[A],AS_OF,responses().__getitem__)
    assert not rows('pending')
    assert [x['mint'] for x in rows('verified')] == [A]


@pytest.mark.parametrize("failure", ["missing", "identity", "malformed", "unavailable"])
def test_failing_detail_cannot_starve_another_match(tmp_path, failure):
    from mission_agent.mission_control.frank_public_labels import read_catalog, refresh_catalog

    replies, calls = responses(), []
    lost = DETAIL.replace("example-12", "absent")
    replies[CR] = page([coin(C, "absent"), coin()], total=2)

    def fetch(url):
        calls.append(url)
        if url == lost:
            if failure == "missing":
                raise HTTPError(url, 404, "missing", {}, None)
            if failure == "unavailable":
                raise HTTPError(url, 503, "unavailable", {"Retry-After": "120"}, None)
            if failure == "malformed":
                return b"bad response"
            return raw(dict(status="success", data=dict(coin=coin(A, "absent"))))
        return replies[url]

    for now in (T, T+60, T+120):
        refresh_catalog(tmp_path, [B, C], now, fetch)
    if failure == "unavailable":
        assert calls[-1] == lost
        refresh_catalog(tmp_path, [B, C], T+180, fetch)
    assert calls.count(lost) == calls.count(DETAIL) == 1
    assert set(read_catalog(tmp_path)) == {B}

    replies[lost] = raw(dict(status="success", data=dict(coin=coin(C, "absent"))))
    if failure == "missing":
        refresh_catalog(tmp_path, [B, C], T+86399, lambda url: pytest.fail(url))
        refresh_catalog(tmp_path, [B, C], T+86400, replies.__getitem__)
    resumed = T+86460 if failure == "missing" else T+240
    refresh_catalog(tmp_path, [B, C], resumed, replies.__getitem__)
    assert set(read_catalog(tmp_path)) == {B, C}
    assert not (tmp_path / "labels/cr-coin-absent.retry").exists()


def test_detail_throttle_blocks_all_matches_until_deadline(tmp_path):
    from mission_agent.mission_control.frank_public_labels import read_catalog, refresh_catalog

    replies, calls = responses(), []
    other = DETAIL.replace("example-12", "second")
    replies[CR] = page([coin(), coin(C, "second")], total=2)
    replies[other] = raw(dict(status="success", data=dict(coin=coin(C, "second"))))

    def fetch(url):
        calls.append(url)
        if url == DETAIL and calls.count(url) == 1:
            raise HTTPError(url, 429, "rate limited", {"Retry-After": "180"}, None)
        return replies[url]

    for now in (T, T+60, T+120, T+239):
        refresh_catalog(tmp_path, [B, C], now, fetch)
    assert calls[-1] == DETAIL and calls.count(DETAIL) == 1 and other not in calls
    for now in (T+240, T+300):
        refresh_catalog(tmp_path, [B, C], now, fetch)
    assert set(read_catalog(tmp_path)) == {B, C}


def test_middle_page_failure_does_not_block_later_offsets_or_independent_details(tmp_path):
    from mission_agent.mission_control.frank_public_labels import read_catalog, refresh_catalog

    replies = responses()
    replies[CR] = page([], total=201)
    last = CR + "&offset=200"
    replies[last] = page([coin()], total=201)
    calls = []

    def fetch(url):
        calls.append(url)
        if url == NEXT:
            raise HTTPError(url, 503, "slow", {"Retry-After": "180"}, None)
        return replies[url]

    for now in [T, T+60, T+120, T+239]:
        refresh_catalog(tmp_path, [B], now, fetch)
    assert calls[-1] == NEXT and not read_catalog(tmp_path)
    for now in [T+240, T+300, T+360]:
        refresh_catalog(tmp_path, [B], now, fetch)
    assert calls[-3:] == [last, DETAIL, NEXT]
    assert set(read_catalog(tmp_path)) == {B}
