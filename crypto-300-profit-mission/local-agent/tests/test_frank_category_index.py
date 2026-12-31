"""Offline receipt and history-only admission checks, no browser, RPC, or mail."""
import hashlib
import json

import pytest

from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.mission_control.frank_category_index import (
    DIRECTORY, detail_url, match_directory, parse_detail, read_index,
)
from mission_agent.signals.buy_admission import BuyDeliveryGate
from mission_agent.signals.category_evidence import read_category_evidence
from mission_agent.signals.store import Ledger
from scripts.frank_pending_categories import prepare
from test_frank_rebuild_buys import AS_OF, MINT, UNKNOWN, config, put


def receipt(*tags, key="same-symbol-3", mint=UNKNOWN, **overrides):
    payload = {"id": key, "preview_listing": False, "name": "Identical",
               "platforms": {"solana": mint},
               "detail_platforms": {"solana": {"contract_address": mint}},
               "categories": list(tags)}
    payload.update(overrides)
    body = json.dumps(payload)
    return dict(id=key, url=detail_url(key), body=body, observed_at=AS_OF - 1, mint=mint,
                sha256=hashlib.sha256(body.encode()).hexdigest())


def write(path, *rows):
    path.write_text(json.dumps(dict(directory=DIRECTORY, version=1, records=rows)))


def test_precise_mapping_and_ambiguous_join():
    first = dict(id="a", name="Twin", platforms={"solana": UNKNOWN})
    second = dict(id="b", name="Twin", platforms={"solana": MINT})
    mints = [MINT, UNKNOWN]
    assert match_directory([first, second], mints) == {UNKNOWN: "a", MINT: "b"}
    assert match_directory([first, second, dict(first, id="b")], mints) == {}
    assert match_directory([first, dict(first, id="c")], mints) == {}
    assert not match_directory([dict(first, id="../other")], mints)


@pytest.mark.parametrize("kw", [
    {"preview_listing": True}, {"platforms": {"solana": MINT}},
    {"detail_platforms": {"solana": {"contract_address": MINT}}},
    {"categories": ["Meme", None]}, {"error": "no_record"}, {"id": "lookalike"},
])
def test_reject_wrong_or_incomplete_identity(kw):
    assert parse_detail(receipt("Meme", **kw), AS_OF) is None


@pytest.mark.parametrize("changes", [
    {"sha256": "0"*64}, {"url": detail_url("same-symbol-2")},
    {"id": "ab/../other"}, {"observed_at": AS_OF + 1}, {"mint": MINT},
])
def test_bind_original_request(changes):
    assert parse_detail(dict(receipt("Meme"), **changes), AS_OF) is None


def test_stage_by_id_reuse_completed_and_no_mint_requests(tmp_path):
    listing = [dict(id="same-symbol-3", platforms={"solana": UNKNOWN})]
    calls = []

    def public(url):
        calls.append(url)
        assert UNKNOWN not in url and MINT not in url
        if url == DIRECTORY:
            return json.dumps(listing).encode()
        return receipt("Solana Meme")["body"].encode()

    doc, counts = prepare([UNKNOWN, MINT, UNKNOWN], tmp_path, collect=True, fetch_url=public,
                          clock=lambda: AS_OF, sleep=lambda n: None)
    assert counts == {"NO_UNIQUE_DIRECTORY_MATCH": 1, "VERIFIED_MEME": 1}
    assert calls == [DIRECTORY, detail_url("same-symbol-3")]
    assert doc["records"][0]["mint"] == UNKNOWN
    assert prepare([MINT, UNKNOWN], tmp_path, clock=lambda: AS_OF)[0] == doc
    path = tmp_path / "cg-raw/same-symbol-3.json"
    path.write_text(json.dumps(receipt("Meme", mint=MINT)))
    with pytest.raises(ValueError, match="WRONG_COIN_RESPONSE"):
        prepare([UNKNOWN], tmp_path, clock=lambda: AS_OF)
    path.unlink()
    with pytest.raises(ValueError, match="MATCHED_RECEIPT_MISSING"):
        prepare([UNKNOWN], tmp_path)


def test_stage_rejects_linked_directory_data_and_duplicate_keys(tmp_path):
    original = tmp_path / "elsewhere.json"
    original.write_text('[{"id":"a","platforms":{}}]')
    listing = tmp_path / "cg-list.json"
    listing.symlink_to(original)
    with pytest.raises(OSError):
        prepare([UNKNOWN], tmp_path)
    listing.unlink()
    listing.write_text('[{"id":"a","platforms":{},"platforms":{}}]')
    with pytest.raises(ValueError, match="duplicate JSON key"):
        prepare([UNKNOWN], tmp_path)


def test_page_projection_and_timeline_do_not_affect_delivery(tmp_path):
    db, cfg, index = tmp_path/"db", tmp_path/"cfg", tmp_path/"index"
    ledger = Ledger(db)
    sig = put(ledger, 51, mint=UNKNOWN)
    config(cfg)
    options = dict(as_of=AS_OF, category_index_path=index)
    before = ledger.db.total_changes
    write(index, receipt("Pump.fun Ecosystem", "AI Agents"))
    assert not read_buys(db, cfg, **options)["rows"]
    assert read_buys(db, cfg, **options, scope="pending")["rows"][0]["pending_reason"] == "未标注 Meme"
    write(index, receipt("Solana Meme"))
    assert read_buys(db, cfg, **options)["rows"][0]["signature"] == sig
    assert not read_buys(db, cfg, **options, scope="pending")["rows"]
    assert read_buys(db, cfg, **options, days="all", timeline=True, mint=UNKNOWN)["rows"][0]["signature"] == sig
    assert not read_buys(db, cfg, as_of=AS_OF)["rows"]
    assert read_category_evidence(index, AS_OF) == {}
    signal = dict(person_id="frank", delivery_mode="LIVE", triggering_signature=sig, latest_trade_signature=sig,
                  latest_buy_signature=sig, mint=UNKNOWN, triggered_at=AS_OF)
    assert BuyDeliveryGate(cfg, clock=lambda: AS_OF).block_reason(ledger.db, signal) == "MEME_QUALIFICATION_UNPROVEN"
    assert ledger.db.total_changes == before
    ledger.db.close()


def test_conflicts_and_explicit_manual_exclusion(tmp_path):
    db, cfg, index = tmp_path/"db", tmp_path/"cfg", tmp_path/"index"
    ledger = Ledger(db)
    put(ledger, 84, mint=UNKNOWN)
    put(ledger, 85, mint=MINT)
    config(cfg, exclude=True)
    write(index, receipt("Meme"), receipt("Stablecoins"), receipt("Meme", mint=MINT, key="other"))
    options = dict(as_of=AS_OF, category_index_path=index)
    assert not read_buys(db, cfg, **options)["rows"]
    rows = read_buys(db, cfg, scope="pending", **options)["rows"]
    assert len(rows) == 1 and rows[0]["mint"] == UNKNOWN and rows[0]["pending_reason"] == "分类有冲突"
    index.write_text("not-json")
    assert read_index(index, AS_OF) == {}
    ledger.db.close()


@pytest.mark.parametrize("mints", [(MINT,), (MINT, UNKNOWN), (MINT, MINT)])
def test_read_late_trade_legs_without_recreating_model_events(tmp_path, mints):
    from test_frank_scanner_continuity import Source, start, buy, WALLET, ANCHOR, SEED, SAME

    source = Source()
    ledger, scanner = start(tmp_path, source)
    scanner.cycle(WALLET)
    source.pages[None] = [ANCHOR, SAME, SEED]
    source.records[SAME["signature"]] = buy(SAME, mints)
    assert scanner.cycle(WALLET)["late_trade_reviews"] == 1
    path, cfg = tmp_path/"ledger.sqlite", tmp_path/"assets"
    config(cfg)
    opts = dict(as_of=AS_OF, archive_root=tmp_path/"raw", days="all")
    rows = read_buys(path, cfg, **opts)["rows"]
    pending = read_buys(path, cfg, **opts, scope="pending")["rows"]
    assert len(rows) == mints.count(MINT) and len(pending) == mints.count(UNKNOWN)
    assert sorted(r["paid"] for r in rows + pending) == [str(12000 + i) for i in range(len(mints))]
    detail = read_buys(path, cfg, **opts, timeline=True, mint=MINT)["rows"]
    # List refresh identity is intentionally list-only, not economic evidence.
    keys=[r["list_row_key"] for r in rows+pending]
    assert len(set(keys))==len(keys) and all(len(k)==64 for k in keys)
    assert detail == [dict({k:v for k,v in r.items() if k!="list_row_key"}, direction="BUY") for r in rows]
    assert [r["list_row_key"] for r in read_buys(path,cfg,**opts)["rows"]]==[r["list_row_key"] for r in rows]
    assert all(ledger.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0
               for t in ("trades", "positions", "signals", "outbox"))
    # Local body alone cannot promote a buy if the bound instruction evidence disagrees.
    ledger.db.execute("UPDATE signatures SET body=json_set(body,'$.late_trade_evidence.classification','OTHER')")
    ledger.db.commit()
    assert not read_buys(path, cfg, **opts)["rows"]
    ledger.db.close()


def test_page_boundary_between_two_legs_of_late_buy(tmp_path):
    from test_frank_scanner_continuity import Source, start, buy, WALLET, ANCHOR, SEED, SAME

    source = Source()
    ledger, scanner = start(tmp_path, source)
    scanner.cycle(WALLET)
    source.pages[None] = [ANCHOR, SAME, SEED]
    source.records[SAME["signature"]] = buy(SAME, (MINT, MINT))
    scanner.cycle(WALLET)
    for number in range(202, 231):
        put(ledger, number)
    path, cfg = tmp_path/"ledger.sqlite", tmp_path/"cfg"
    config(cfg)
    opts = dict(as_of=AS_OF, archive_root=tmp_path/"raw", days="all")
    first = read_buys(path, cfg, **opts)
    assert len(first["rows"]) == 30
    assert first["rows"][-1]["leg_index"] == 1
    put(ledger, 232)
    following = read_buys(path, cfg, cursor=first["next_cursor"], **opts)
    assert [r["leg_index"] for r in following["rows"]] == [0]
    assert following["next_cursor"] is None
    ledger.db.close()
