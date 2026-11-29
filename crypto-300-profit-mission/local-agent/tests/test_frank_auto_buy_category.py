"""Scanner-owned category receipts, using only injected transports."""
from functools import partial
import hashlib
import io
import json
from urllib.error import HTTPError

import pytest

from mission_agent.meme.holder_ranks import _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.auto_buy_category import AutoBuyCategory, KeylessBuyCategory
from mission_agent.signals.buy_admission import BACKPACK_MINT, BuyDeliveryGate
from mission_agent.signals.category_capture import capture
from mission_agent.signals.category_evidence import COINGECKO_SOLANA, read_scanner_category_evidence
from mission_agent.signals.engine import Engine
from mission_agent.signals.policy import BUY_DELIVERY_MAX_AGE_SECONDS, load_policy
from mission_agent.signals.store import Ledger
from test_frank_rebuild_buys import AS_OF, MINT, UNKNOWN, config, put
from test_frank_rebuild_delivery import indexed_buys
from test_frank_v1 import POLICY


class Reply(io.BytesIO):
    def __init__(self, url, mint, categories):
        super().__init__(json.dumps({
            "name": "已核实代币", "preview_listing": False, "categories": categories,
            "platforms": {"solana": mint}, "detail_platforms": {"solana": {"contract_address": mint}},
        }).encode())
        self.url = url

    def geturl(self):
        return self.url


def test_scanner_discovery_qualifies_new_mint_for_existing_buy_and_delivery_paths(tmp_path):
    db = tmp_path / "ledger"
    ledger = Ledger(db)
    indexed_buys(ledger, tmp_path / "raw", [MINT, UNKNOWN, BACKPACK_MINT])
    requested = []

    def wire(request, timeout):
        mint = request.full_url.removeprefix(COINGECKO_SOLANA)
        requested.append(mint)
        assert request.get_header("X-cg-demo-api-key") == "fixture-key"
        return Reply(request.full_url, mint, ["Meme" if mint == MINT else "Stablecoins"])

    collector = AutoBuyCategory(ledger.db, api_key="fixture-key",
                               collect=partial(capture, open_url=wire), clock=lambda: AS_OF)
    assert collector.refresh() == {"status": "CURRENT", "requests": 2, "receipts": 2}
    assert set(requested) == {MINT, UNKNOWN}
    assert collector.refresh()["requests"] == 0
    assets = read_scanner_category_evidence(ledger.db, AS_OF)
    assert {key: value.status for key, value in assets.items()} == {MINT: "VERIFIED_MEME", UNKNOWN: "EXCLUDED"}
    assert read_scanner_category_evidence(ledger.db, AS_OF, mint=MINT) == {MINT: assets[MINT]}

    gate = BuyDeliveryGate(clock=lambda: AS_OF)
    Engine(ledger, load_policy(POLICY), dry_run=False, delivery_gate=gate).drain()
    signals = ledger.db.execute("SELECT mint FROM signals JOIN outbox USING(signal_id)").fetchall()
    assert signals and {row[0] for row in signals} == {MINT}
    buys = read_buys(db, None, as_of=AS_OF)["rows"]
    assert len(buys) == 3 and all(row["mint"] == MINT for row in buys)
    assert not any("fixture-key" in row[0] for row in ledger.db.execute("SELECT receipt FROM buy_category_auto"))


def test_backlog_survives_restart_without_repeating_resolved_requests_or_cutting_mints(tmp_path):
    target = tmp_path / "ledger"
    ledger = Ledger(target)
    mints = [_b58(bytes([i]) * 32) for i in range(91, 100)]
    indexed_buys(ledger, tmp_path / "raw", mints)
    clock = [AS_OF]
    calls = []

    def wire(request, timeout):
        mint = request.full_url.removeprefix(COINGECKO_SOLANA)
        calls.append(mint)
        if len(calls) == 2:
            raise HTTPError(request.full_url, 429, "fixture", {"Retry-After": "180"}, None)
        return Reply(request.full_url, mint, ["Meme"])

    def category(db):
        return AutoBuyCategory(db, api_key="fixture-key",
                               collect=partial(capture, open_url=wire), clock=lambda: clock[0])

    assert category(ledger.db).refresh()["status"] == "SOURCE_RATE_LIMIT"
    assert len(calls) == 2 and len(read_scanner_category_evidence(ledger.db, AS_OF)) == 1
    assert ledger.db.execute("SELECT count(*) FROM buy_category_auto").fetchone()[0] == len(mints)
    ledger.db.close()
    ledger = Ledger(target)
    runner = category(ledger.db)
    clock[0] += 179
    assert runner.refresh()["status"] == "SOURCE_BACKOFF" and len(calls) == 2
    clock[0] += 1
    assert runner.refresh()["requests"] == 6
    assert runner.refresh()["requests"] == 2
    assert runner.refresh()["requests"] == 0
    assert set(calls) == set(mints)
    assert len(calls) == len(mints) + 1
    assert set(read_scanner_category_evidence(ledger.db, clock[0])) == set(mints)


def test_unlisted_token_reconsiders_only_after_fresh_buy_and_spoofed_receipt_is_rejected(tmp_path):
    ledger = Ledger(tmp_path / "ledger")
    indexed_buys(ledger, tmp_path / "raw", [MINT])
    clock = [AS_OF]
    listed = False

    def wire(request, timeout):
        if not listed:
            raise HTTPError(request.full_url, 404, "fixture", {}, None)
        return Reply(request.full_url, MINT, ["Meme"])

    runner = AutoBuyCategory(ledger.db, api_key="fixture-key",
                             collect=partial(capture, open_url=wire), clock=lambda: clock[0])
    assert runner.refresh()["requests"] == 1
    assert runner.refresh()["requests"] == 0
    clock[0] += 1
    ledger.db.execute("UPDATE signatures SET slot=slot+100")
    listed = True
    assert runner.refresh()["receipts"] == 1
    assert read_scanner_category_evidence(ledger.db, clock[0], mint=MINT)[MINT].status == "VERIFIED_MEME"
    raw = ledger.db.execute("SELECT receipt FROM buy_category_auto WHERE mint=?", (MINT,)).fetchone()[0]
    receipt = json.loads(raw)
    receipt["body"] = receipt["body"].replace(MINT, UNKNOWN)
    receipt["sha256"] = hashlib.sha256(receipt["body"].encode()).hexdigest()
    receipt.update(mint=UNKNOWN, url=COINGECKO_SOLANA + UNKNOWN)
    ledger.db.execute("UPDATE buy_category_auto SET receipt=? WHERE mint=?", (json.dumps(receipt), MINT))
    assert read_scanner_category_evidence(ledger.db, clock[0]) == {}


@pytest.mark.parametrize("legacy_outcome", [False, True])
def test_unusable_receipt_can_recover_without_another_buy(tmp_path, legacy_outcome):
    ledger = Ledger(tmp_path / "ledger")
    indexed_buys(ledger, tmp_path / "raw", [MINT])
    clock = [AS_OF]
    calls = []

    def wire(request, timeout):
        calls.append(request.full_url)
        return Reply(request.full_url, UNKNOWN if len(calls) == 1 else MINT, ["Meme"])

    runner = AutoBuyCategory(ledger.db, api_key="fixture-key",
                             collect=partial(capture, open_url=wire), clock=lambda: clock[0])
    assert runner.refresh()["receipts"] == 0
    assert read_scanner_category_evidence(ledger.db, clock[0]) == {}
    assert ledger.db.execute(
        "SELECT outcome FROM buy_category_auto WHERE mint=?", (MINT,),
    ).fetchone()[0] == "SOURCE_RECEIPT_UNUSABLE"
    if legacy_outcome:
        ledger.db.execute("UPDATE buy_category_auto SET retry_at=NULL WHERE mint=?", (MINT,))
    else:
        clock[0] += 59
        assert runner.refresh()["requests"] == 0
        clock[0] += 1

    assert runner.refresh()["receipts"] == 1
    assert calls == [COINGECKO_SOLANA + MINT] * 2
    assert read_scanner_category_evidence(ledger.db, clock[0], mint=MINT)[MINT].status == "VERIFIED_MEME"
    assert runner.refresh()["requests"] == 0


def test_keyless_only_checks_new_proven_unknown_buys_before_existing_delivery_rule(tmp_path):
    db = tmp_path / "ledger"
    ledger = Ledger(db)
    historical, demo_pending, bad_proof, other_user, local_conflict, shared_receipt = [
        _b58(bytes([i])*32) for i in range(101, 107)
    ]
    put(ledger, 901, mint=historical)
    manual = tmp_path / "manual.json"
    config(manual)
    local = tmp_path / "local.json"

    def receipt(mint, categories):
        url = COINGECKO_SOLANA + mint
        body = Reply(url, mint, categories).getvalue()
        return {"mint": mint, "observed_at": AS_OF - 1, "url": url, "body": body.decode(),
                "sha256": hashlib.sha256(body).hexdigest()}

    local.write_text(json.dumps({"version": 1, "records": [receipt(local_conflict, ["Meme", "Stablecoins"])]}))
    AutoBuyCategory(ledger.db, api_key="fixture-key")
    ledger.db.execute("INSERT INTO buy_category_auto(mint,last_buy_slot) VALUES(?,22)", (demo_pending,))
    ledger.db.execute("INSERT INTO buy_category_auto(mint,last_buy_slot,receipt) VALUES(?,22,?)",
                      (shared_receipt, json.dumps(receipt(shared_receipt, ["Stablecoins"]))))
    calls = []

    def wire(request, timeout):
        mint = request.full_url.removeprefix(COINGECKO_SOLANA)
        calls.append(mint)
        assert request.header_items() == [("Accept", "application/json")]
        return Reply(request.full_url, mint, ["Solana Meme"])

    collector = KeylessBuyCategory(ledger.db, manual_path=manual, receipt_path=local,
                                   collect=partial(capture, open_url=wire), clock=lambda: AS_OF)
    assert collector.refresh() == {"status": "CURRENT", "requests": 0}
    put(ledger, 902, mint=bad_proof, kind="mismatched")
    put(ledger, 903, mint=other_user, person="other")
    put(ledger, 904, mint=MINT)
    put(ledger, 905, mint=BACKPACK_MINT)
    put(ledger, 906, mint=UNKNOWN, kind="passive")
    put(ledger, 907, mint=UNKNOWN, kind="failed")
    put(ledger, 908, mint=UNKNOWN, kind="sell")
    put(ledger, 909, mint=local_conflict)
    put(ledger, 910, mint=shared_receipt)
    assert collector.refresh() == {"status": "CURRENT", "requests": 0}
    indexed_buys(ledger, tmp_path / "raw", [UNKNOWN])
    assert collector.refresh() == {"status": "CURRENT", "requests": 1, "receipts": 1}
    assert collector.refresh() == {"status": "CURRENT", "requests": 0}
    assert calls == [UNKNOWN]
    assert {row["mint"] for row in read_buys(db, manual, as_of=AS_OF)["rows"]} == {MINT, UNKNOWN}
    gate = BuyDeliveryGate(manual, clock=lambda: AS_OF)
    Engine(ledger, load_policy(POLICY), dry_run=False, delivery_gate=gate).drain()
    assert {tuple(row) for row in ledger.db.execute("SELECT mint,channel FROM signals JOIN outbox USING(signal_id)")} == {
        (UNKNOWN, "local"), (UNKNOWN, "gmail"),
    }


@pytest.mark.parametrize("first_error", [404, 429])
def test_keyless_restart_resumes_unattempted_buy_then_rechecks_unknown_only_on_new_buy(tmp_path, first_error):
    db = tmp_path / "ledger"
    ledger = Ledger(db)
    clock = [AS_OF]
    calls = []

    def wire(request, timeout):
        mint = request.full_url.removeprefix(COINGECKO_SOLANA)
        calls.append(mint)
        if len(calls) == 1:
            raise HTTPError(request.full_url, first_error, "fixture", {"Retry-After": "180"}, None)
        return Reply(request.full_url, mint, ["Meme"])

    def runner():
        return KeylessBuyCategory(ledger.db, collect=partial(capture, open_url=wire), clock=lambda: clock[0])

    runner()
    put(ledger, 1, mint=MINT)
    put(ledger, 2, mint=UNKNOWN)
    # Both transactions were persisted before the first category pass.
    ledger.db.close()
    ledger = Ledger(db)
    expected = "SOURCE_NO_RECORD" if first_error == 404 else "SOURCE_RATE_LIMIT"
    assert runner().refresh()["status"] == expected
    assert calls == [MINT]
    ledger.db.close()
    ledger = Ledger(db)
    delay = 15 if first_error == 404 else 180
    clock[0] += delay - 1
    assert runner().refresh() == {"status": "SOURCE_BACKOFF", "requests": 0}
    clock[0] += 1
    assert runner().refresh()["receipts"] == 1
    clock[0] += 1000
    assert runner().refresh()["requests"] == 0
    assert calls == [MINT, UNKNOWN]
    put(ledger, 3, mint=MINT, at=clock[0])
    assert runner().refresh()["receipts"] == 1
    put(ledger, 4, mint=MINT, at=clock[0])
    clock[0] += 15
    assert runner().refresh()["requests"] == 0
    assert calls == [MINT, UNKNOWN, MINT]


def test_keyless_restart_does_not_repeat_a_reserved_request_with_unknown_result(tmp_path):
    db = tmp_path / "ledger"
    ledger = Ledger(db)
    clock = [AS_OF]
    calls = []

    def wire(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise SystemExit("fixture interruption")
        return Reply(request.full_url, MINT, ["Meme"])

    def runner():
        return KeylessBuyCategory(ledger.db, collect=partial(capture, open_url=wire), clock=lambda: clock[0])

    collector = runner()
    put(ledger, 1)
    with pytest.raises(SystemExit, match="fixture interruption"):
        collector.refresh()
    ledger.db.close()
    ledger = Ledger(db)
    clock[0] += 60
    assert runner().refresh()["requests"] == 0
    assert read_scanner_category_evidence(ledger.db, clock[0]) == {}
    put(ledger, 2, at=clock[0])
    assert runner().refresh()["receipts"] == 1
    assert calls == [COINGECKO_SOLANA+MINT]*2


@pytest.mark.parametrize("result", ["positive", "expired", "unlisted", "rate_limited", "non_meme"])
def test_keyless_queue_resolves_only_the_original_fresh_stage_after_restart(tmp_path, result):
    path = tmp_path / "ledger"
    manual = tmp_path / "manual.json"
    names = [_b58(bytes([i]) * 32) for i in (121, 122)]
    config(manual)
    clock = [AS_OF]
    requests = []

    def wire(request, timeout):
        mint = request.full_url.removeprefix(COINGECKO_SOLANA)
        requests.append(mint)
        if mint == names[1] and result == "unlisted":
            raise HTTPError(request.full_url, 404, "fixture", {}, None)
        if mint == names[1] and result == "rate_limited":
            raise HTTPError(request.full_url, 429, "fixture", {"Retry-After": "180"}, None)
        categories = ["Stablecoins"] if mint == names[1] and result == "non_meme" else ["Solana Meme"]
        return Reply(request.full_url, mint, categories)

    def start():
        ledger = Ledger(path)
        gate = BuyDeliveryGate(manual, clock=lambda: clock[0])
        collector = KeylessBuyCategory(ledger.db, manual_path=manual,
                                       collect=partial(capture, open_url=wire), clock=gate.clock)
        engine = Engine(ledger, load_policy(POLICY), dry_run=False, delivery_gate=gate,
                        keyless_categories=collector)
        return ledger, collector, engine

    def gmail_mints(ledger):
        return [row[0] for row in ledger.db.execute(
            "SELECT mint FROM signals JOIN outbox USING(signal_id) WHERE channel='gmail' ORDER BY mint"
        )]

    ledger, collector, engine = start()
    indexed_buys(ledger, tmp_path / "raw", [*names, BACKPACK_MINT])
    assert collector.refresh()["requests"] == 1 and requests == names[:1]
    assert engine.drain() == 9
    assert gmail_mints(ledger) == names[:1]
    original = ledger.db.execute(
        "SELECT body FROM signals WHERE mint=? AND signal_type='FRANK_MULTIPLE_SIGNAL'", (names[1],)
    ).fetchone()[0]
    assert json.loads(original)["delivery_scope_reason"] == "MEME_QUALIFICATION_PENDING"
    ledger.db.close()

    ledger, collector, engine = start()
    clock[0] += BUY_DELIVERY_MAX_AGE_SECONDS["FRANK_MULTIPLE_SIGNAL"] if result == "expired" else 30
    assert collector.refresh()["requests"] == 1
    ledger.db.close()
    ledger, collector, engine = start()
    assert engine.drain() == engine.drain() == 0
    assert collector.refresh()["requests"] == 0 and requests == names
    assert gmail_mints(ledger) == sorted(names if result == "positive" else names[:1])
    updated = json.loads(ledger.db.execute(
        "SELECT body FROM signals WHERE mint=? AND signal_type='FRANK_MULTIPLE_SIGNAL'", (names[1],)
    ).fetchone()[0])
    assert updated["triggering_signature"] == json.loads(original)["triggering_signature"]
    assert updated["triggered_at"] == json.loads(original)["triggered_at"]
    if result == "positive":
        assert updated["verified_buy"]["mint"] == names[1]
    else:
        assert updated["delivery_forbidden"] is True
        assert updated["delivery_scope_reason"] == {
            "expired": "BUY_NOTIFICATION_EXPIRED", "non_meme": "MEME_QUALIFICATION_EXCLUDED",
            "unlisted": "MEME_QUALIFICATION_UNPROVEN", "rate_limited": "MEME_QUALIFICATION_UNPROVEN",
        }[result]
