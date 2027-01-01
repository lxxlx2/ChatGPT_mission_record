"""New independent directory pairs must not broaden Scanner or payment access."""
import json
from urllib.error import HTTPError

import pytest

from mission_agent.meme.holder_ranks import _b58
from mission_agent.mission_control import frank_listing_labels as listings
from mission_agent.mission_control import frank_public_labels as labels
from mission_agent.mission_control.frank_public_markets import PublicCoverage

A, B, C = [_b58(bytes([i]) * 32) for i in (104, 105, 106)]
T = 1_790_000_000


def asset(mint=A, symbol="xyz", ident="cat"):
    return dict(id=ident, symbol=symbol, platforms={"solana": mint})


def spot(mint=A, tag="MEME", **kwargs):
    return dict(dict(baseAsset="XYZ", contractAddress=mint, status="1",
                     conceptPlates=[tag], isSpotTradingAllowed=True), **kwargs)


def encode(data):
    return json.dumps(data).encode()


def feed(mapping, coins, listings_rows):
    return {listings.MAP: encode(mapping), listings.SPOT: encode(dict(symbols=listings_rows)),
            listings.CATEGORY+"1": encode(coins)}


@pytest.mark.parametrize("mapping,coins,markets,status", [
    ([asset()], [], [spot()], "VERIFIED_MEME"),
    ([asset()], [asset()], [spot(B)], "VERIFIED_MEME"),
    ([asset()], [], [spot(tag="Innovation")], None),
    ([asset()], [], [spot(isSpotTradingAllowed=False)], None),
    ([asset()], [], [spot(status="0")], None),
    ([asset()], [], [spot(B)], None),
    ([asset()], [], [spot(), spot(B)], None),
    ([asset()], [], [spot(baseAsset="OTHER")], None),
    ([asset()], [], [spot(conceptPlates=["Stablecoins", "MEME"])], "PENDING"),
    ([asset()], [asset()], [spot(tag="Stablecoins")], "PENDING"),
    ([asset()], [asset(symbol="oops")], [spot(B)], None),
    ([asset()], [asset(ident="same-name")], [spot(B)], None),
    ([asset(), asset(B)], [asset()], [spot()], None),
    ([asset(), asset(ident="other")], [asset()], [spot()], None),
    ([dict(asset(), platforms={"ethereum": A})], [asset()], [spot()], None),
    ([asset(A.lower())], [asset()], [spot()], None),
])
def test_require_explicit_tag_and_unique_solana_binding(tmp_path, mapping, coins, markets, status):
    answers = feed(mapping, coins, markets)
    for t in [T, T+60]:
        listings.refresh_listings(tmp_path, {A}, t, answers.__getitem__)
    got = labels.read_catalog(tmp_path, [A], as_of=T+60)
    assert (got[A].status if A in got else None) == status
    assert not labels.read_catalog(tmp_path, as_of=T-1)


def test_page_resume_new_scope_immutable_proof_and_no_price_or_address_requests(tmp_path):
    coins = [dict(id=f"p{i}", symbol="xyz") for i in range(250)]
    replies = feed([asset(), asset(B, "btc", "b")], coins, [spot(B, "AI")])
    next_page = listings.CATEGORY+"2"
    replies[next_page] = encode([dict(asset(), current_price=1234), asset(B, "btc", "b")])
    calls = []

    def fetch(url):
        assert all(mint not in url for mint in [A, B])
        calls.append(url)
        if url == next_page and calls.count(url) == 1:
            raise HTTPError(url, 429, "rate limited", {"Retry-After": "600"}, None)
        return replies[url]

    for now in (T, T+60, T+120, T+719):
        listings.refresh_listings(tmp_path, {A}, now, fetch)
        assert not labels.read_catalog(tmp_path)
    assert calls == [listings.MAP, listings.SPOT, listings.CATEGORY+"1", next_page]
    listings.refresh_listings(tmp_path, {A}, T+720, fetch)
    assert set(labels.read_catalog(tmp_path)) == {A}
    listings.refresh_listings(tmp_path, {B}, T+721, lambda u: pytest.fail(u))
    assert set(labels.read_catalog(tmp_path)) == {A, B}
    assert calls.count(next_page) == 2
    for path in tmp_path.rglob("*.cache"):
        path.unlink()
    assert set(labels.read_catalog(tmp_path)) == {A, B}
    for path in tmp_path.rglob("*.proof"):
        path.write_bytes(path.read_bytes()[:-8])
    assert not labels.read_catalog(tmp_path)


def test_worker_pending_only_across_cursors_and_source_failure(tmp_path, monkeypatch):
    calls = []
    tick = [T]
    data = feed([asset(), asset(B, "abc", "bbb"), asset(C, "def", "ccc")],
                [asset(B, "abc", "bbb"), asset(C, "def", "ccc")], [spot()])
    def fetch(url):
        calls.append(url)
        if url == listings.SPOT:
            raise HTTPError(url, 500, "unavailable", {}, None)
        return data[url]

    def page(*, days, scope, cursor, history_projection):
        assert days == "all" and scope == "pending" and history_projection
        rows = [(A, "LOOKUP"), (C, "MANUAL")] if cursor is None else [(B, "RECHECK")]
        return dict(rows=[dict(mint=m, _history_scope=s) for m, s in rows],
                    next_cursor="continue" if cursor is None else None, status="LOCAL_EVIDENCE_ONLY")

    monkeypatch.setattr(listings, "_fetch", fetch)
    monkeypatch.setattr(labels, "refresh_catalog", lambda *args: None)
    monkeypatch.setattr("mission_agent.mission_control.frank_public_markets.time.time", lambda: tick[0])
    for value in (T, T+60):
        tick[0] = value
        worker = PublicCoverage(page, tmp_path, categories=True)
        worker.run_once()
    assert calls == list(data)
    assert set(labels.read_catalog(worker.root)) == {B}


def test_moved_id_cannot_inherit_old_tag_between_directory_refreshes(tmp_path):
    day = T + 86400
    calls = []
    answers = feed([asset()], [asset()], [spot(tag="AI")])

    def fetch(url):
        calls.append(url)
        return answers[url]

    for t in (T, T + 60):
        listings.refresh_listings(tmp_path, {A, B}, t, fetch)
    assert set(labels.read_catalog(tmp_path, as_of=day)) == {A}
    answers = feed([asset(B)], [], [spot(B, "AI")])
    listings.refresh_listings(tmp_path, {B}, day, fetch)
    assert calls.count(listings.CATEGORY+"1") == 1
    assert set(labels.read_catalog(tmp_path, as_of=day)) == {A}
    listings.refresh_listings(tmp_path, {B}, day + 60, fetch)
    assert calls.count(listings.CATEGORY+"1") == 2
    assert set(labels.read_catalog(tmp_path, as_of=day + 60)) == {A}
    # A subsequent explicit relisting may confirm B independently.
    answers[listings.CATEGORY+"1"] = encode([asset(B)])
    for t in (day + 86400, day + 86460):
        listings.refresh_listings(tmp_path, {B}, t, fetch)
    assert set(labels.read_catalog(tmp_path, as_of=day + 86460)) == {A, B}


def test_stale_derived_proof_cannot_migrate_id_to_another_mint_on_restart(tmp_path):
    import gzip
    import hashlib

    folder = tmp_path / "listings"
    folder.mkdir()
    pair = dict(key="page-1", scope=[B],
                map=listings._capture("platforms", encode([asset(B)]), T+60).decode(),
                listing=listings._capture("page-1", encode([dict(id="cat", symbol="xyz")]), T).decode())
    raw = gzip.compress(encode(pair), mtime=0)
    (folder / (hashlib.sha256(raw).hexdigest() + ".proof")).write_bytes(raw)
    assert not listings.read_listings(tmp_path, T+60)


def test_global_list_recovery_and_late_buys_use_exact_solana_proofs(tmp_path, monkeypatch):
    first = listings.CATEGORY.replace("solana-meme-coins", "meme-token") + "1"
    second = first[:-1] + "2"
    tick, outstanding, calls = [T], [], []
    data = feed([asset(), asset(B, "btc", "b")], [], [spot(tag="AI")])
    data[first] = encode([dict(id=f"other{i}", symbol="xyz") for i in range(250)])
    data[second] = encode([dict(id="cat", symbol="XYZ", current_price=999),
                           dict(id="b", symbol="btc")])

    def fetch(url):
        assert all(m not in url for m in (A, B, C))
        calls.append(url)
        if url == second and calls.count(second) == 1:
            raise HTTPError(url, 429, "back off", {"Retry-After": "410"}, None)
        return data[url]

    def page(**kwargs):
        assert kwargs["scope"] == "pending" and kwargs["history_projection"]
        return dict(rows=[dict(mint=m, _history_scope="LOOKUP") for m in outstanding],
                    status="LOCAL_EVIDENCE_ONLY", next_cursor=None)

    monkeypatch.setattr(listings, "_fetch", fetch)
    monkeypatch.setattr(labels, "refresh_catalog", lambda *args: None)
    monkeypatch.setattr("mission_agent.mission_control.frank_public_markets.time.time", lambda: tick[0])

    def run(seconds):
        tick[0] = T + seconds
        worker = PublicCoverage(page, tmp_path, categories=True)
        worker.run_once()
        return labels.read_catalog(worker.root, as_of=tick[0])

    assert not run(0) and not calls
    outstanding.extend([A, A])
    for now in (1, 61, 121, 181, 590):
        assert not run(now)
    assert calls == list(data)
    result = run(591)
    assert set(result) == {A}
    assert result[A].status == "VERIFIED_MEME" and result[A].source.startswith(second + "#platforms=")
    outstanding[:] = [B]
    assert set(run(652)) == {A, B}
    assert calls == [*data, second]
    for cache in tmp_path.rglob("*.cache"):
        cache.unlink()
    assert set(listings.read_listings(tmp_path / "frank-public-coverage-v1", T + 652)) == {A, B}


@pytest.mark.parametrize("mapping,category,expected", [
    ([asset()], [dict(id="cat", symbol="xyz")], "VERIFIED_MEME"),
    ([asset()], [dict(id="cat", symbol="other")], None),
    ([asset()], [dict(id="dog", symbol="xyz")], None),
    ([asset(), asset(ident="dog")], [dict(id="cat", symbol="xyz")], None),
    ([asset()], [dict(id="cat", symbol="xyz")] * 2, None),
    ([dict(asset(), platforms={"base": A})], [dict(id="cat", symbol="xyz")], None),
])
def test_global_listing_cannot_replace_binding_with_symbol_or_stale_proof(tmp_path, mapping, category, expected):
    global_url = listings.CATEGORY.replace("solana-meme-coins", "meme-token") + "1"
    responses = feed(mapping, [], [spot(tag="AI")])
    responses[global_url] = encode(category)
    for t in (T, T + 60, T + 120):
        listings.refresh_listings(tmp_path, {A}, t, responses.__getitem__)
    result = listings.read_listings(tmp_path, T + 120)
    assert (result[A].status if A in result else None) == expected
    if expected:
        receipt = listings._capture("meme-1", encode(category), T)
        with pytest.raises(ValueError):
            listings._decode("page-1", receipt)
        page = listings._decode("meme-1", receipt)
        for observed in (T + 1, T - 86401):
            platforms = listings._decode("platforms", listings._capture("platforms", encode(mapping), observed))
            assert not listings._join("meme-1", platforms, page, {A})


def profile(mint=A, symbol="XYZ", name="Example", text=None, **changes):
    row = dict(name=symbol, nameEn=symbol, explorerUrl="https://solscan.io/token/"+mint,
               introduceEn=text or f"{name} (${symbol}) is a Solana meme token for cats.")
    row.update(changes)
    frame = {"ssrProps": {"token": symbol, "coinIntroduce": row}}
    payload = json.dumps(frame, separators=(",", ":"))
    return b'<script>self.__next_f.push('+encode([1, payload])+b')</script>'


@pytest.mark.parametrize("reply", [
    profile(B), profile(name="Elsewhere"), profile(symbol="OTHER"),
    profile(text="Example ($XYZ) is not a Solana meme token"),
    profile(text="Example ($XYZ) is a Solana meme tokenization app"),
    profile(text="Another ($DUP) is a Solana meme token"),
    profile(explorerUrl="https://not-solscan.io/token/"+A),
    profile()+profile(B), b'<div>Example ($XYZ) is a Solana meme token</div>',
    b'<script>self.__next_f.push([1,"coinIntroduce"])</script>',
    profile().replace(b'\\"name\\":', b'\\"name\\":\\"fake\\",\\"name\\":'),
])
def test_category_rejects_unbound_or_ambiguous_profile(tmp_path, reply):
    answers = feed([asset()], [], [spot(tag="SocialFi", fullName="Example")])
    url = "https://www.mexc.com/price/XYZ"
    answers[url] = reply
    calls = []
    for at in [T, T+60]:
        listings.refresh_listings(tmp_path, {A}, at, lambda u: calls.append(u) or answers[u])
    assert calls.count(url) == 1
    assert not labels.read_catalog(tmp_path)


def test_profile_restart_after_provider_cooldown_and_independent_archive(tmp_path):
    offers = [spot(tag="SocialFi", fullName="Example", isSpotTradingAllowed=False)]
    answers = feed([asset()], [], offers)
    url = "https://www.mexc.com/price/XYZ"
    calls = []
    def fetch(u):
        assert A not in u
        calls.append(u)
        if u == url:
            if calls.count(u) == 1:
                raise HTTPError(url, 429, "", {"Retry-After": "500"}, None)
            return profile()
        return answers.get(u, b'[]')
    for at in (T, T+60, T+559, T+3659):
        listings.refresh_listings(tmp_path, {A}, at, fetch)
        assert not labels.read_catalog(tmp_path)
    assert calls.count(url) == 1
    listings.refresh_listings(tmp_path, {A}, T+3660, fetch)
    got = labels.read_catalog(tmp_path, as_of=T+3660)
    assert got[A].name == "Example" and got[A].status == "VERIFIED_MEME"
    assert calls.count(url) == 2 and got[A].source.startswith(url+"#platforms=")
    assert not labels.read_catalog(tmp_path, as_of=T+3659)
    proof, = list(tmp_path.rglob("*.proof"))
    for cached in tmp_path.rglob("*.cache"):
        cached.unlink()
    assert labels.read_catalog(tmp_path) == got
    proof.write_bytes(proof.read_bytes()[:-1])
    assert not labels.read_catalog(tmp_path)
