"""Two retained split swaps. Redacted original instruction order, integer flows and events.

The archive copy substitutes account keys (including references embedded in self-events),
signatures, slot and time. It omits logs and unused payloads, retaining the swap discriminators.
No true signer address, transaction signature, API call or market lookup is required.
"""
import gzip
import json
from pathlib import Path

import pytest

from mission_agent.meme.fomo_crosschain import b58decode
from mission_agent.meme.holder_ranks import _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.classifier import classify
from mission_agent.signals.route_buy import route_buy
from mission_agent.signals.store import Ledger

CASES = Path(__file__).parent / "fixtures" / "frank_dflow_split.json"


def replay(tx):
    wallet = tx["transaction"]["message"]["accountKeys"][1]["pubkey"]
    event = classify(tx["transaction"]["signatures"][0], tx, wallet)
    return event, route_buy(tx, event)


@pytest.mark.parametrize("index,fee,matched,retained,paid_via,total", [
    (0, "1.493925", "680.029832", "0.174779", "18.452909", "5312504.872862"),
    (1, "10.97525", "2239.999113", "0.048432", "7.005498", "2513410.332346"),
])
def test_dflow_charges_are_proved_separately_from_the_single_token_cost(
        tmp_path, index, fee, matched, retained, paid_via, total):
    tx = json.loads(CASES.read_bytes())[index]
    event, receipt = replay(tx)
    payment = receipt["route_payment"]
    assert payment["dflow_fee_amount"] == payment["unassigned_route_outflow"] == fee
    assert payment["wallet_amount"] == "5000"
    assert payment["matched_legs"][0]["paid"] == matched
    assert payment["residual_legs"][0]["via_retained"] == retained
    assert payment["residual_legs"][0]["via_spent"] == paid_via
    assert receipt["quantity"] == total
    assert receipt["paid"] is receipt["currency"] is None and "swap_amounts" not in receipt

    class NoPricing:
        def cached_observations(self, keys):
            pytest.fail(f"Route debit is not the target's payment: {keys}")

    archive = tmp_path / "raw"
    archive.mkdir()
    f = archive / (receipt["signature"] + ".json.gz")
    f.write_bytes(gzip.compress(json.dumps(tx).encode()))
    db, cfg = tmp_path / "ledger.sqlite", tmp_path / "assets.json"
    ledger = Ledger(db)
    assert ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], str(f))
    for scope in ("pending", "verified"):
        resolved = [dict(mint=receipt["mint"], chain="solana", name="Split", status="VERIFIED_MEME",
                         source="local fixture", observed_at=tx["blockTime"])] if scope == "verified" else []
        cfg.write_text(json.dumps(dict(version=1, records=resolved)))
        for timeline in (False, True):
            row, = read_buys(db, cfg, scope=scope, days="all", archive_root=archive, usd_source=NoPricing(),
                             as_of=tx["blockTime"] + 2, timeline=timeline,
                             mint=receipt["mint"] if timeline else None)["rows"]
            assert row["route_payment"] == payment
            assert row["spent_usd"] is row["entry_price_usd"] is row["paid"] is None
    assert all(ledger.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
               for table in ("trades", "positions", "signals", "outbox"))
    ledger.db.close()


@pytest.mark.parametrize("event_index,offset", [
    (2, 0), (2, 8), (2, 16), (2, 48), (2, 80),
    (6, 8), (6, 16), (6, 48), (6, 80), (6, 88), (6, 120),
    (15, 80), (26, 80), (32, 120),
])
def test_exact_event_bytes_and_every_pool_payment_are_required(event_index, offset):
    tx = json.loads(CASES.read_bytes())[0]
    event = tx["meta"]["innerInstructions"][0]["instructions"][event_index]
    data = bytearray(b58decode(event["data"]))
    data[offset] ^= 1
    event["data"] = _b58(bytes(data))
    _, receipt = replay(tx)
    assert receipt["paid"] is None
    assert receipt["route_payment"]["unassigned_route_outflow"] == "1.493925"
    assert "dflow_fee_amount" not in receipt["route_payment"]


@pytest.mark.parametrize("fault", [
    "relay_amount", "relay_owner", "relay_height", "wrong_charge", "wrong_program", "event_authority",
    "swap_order", "broken_base58", "extra_byte", "duplicate_event", "missing_event", "wrong_router_method",
    "vault_delta", "relay_delta", "matched_pool_delta", "extra_transfer",
])
def test_unconfirmed_fee_does_not_erase_other_matching_evidence(fault):
    tx = json.loads(CASES.read_bytes())[1]
    m = tx["meta"]
    inn = m["innerInstructions"][0]["instructions"]
    msg = tx["transaction"]["message"]
    relay = inn[1]["parsed"]["info"]
    if fault == "relay_amount":
        relay["amount"] = "10975251"
    elif fault == "relay_owner":
        relay["authority"] = relay["destination"]
    elif fault == "relay_height":
        inn[1]["stackHeight"] = 3
    elif fault == "wrong_charge":
        relay["destination"] = relay["source"]
    elif fault == "wrong_program":
        inn[2]["programId"] = inn[8]["programId"]
    elif fault == "event_authority":
        inn[13]["accounts"] = [relay["destination"]]
    elif fault == "swap_order":
        inn[13], inn[22] = inn[22], inn[13]
    elif fault == "broken_base58":
        inn[22]["data"] = "0"
    elif fault == "extra_byte":
        inn[2]["data"] = "1" + inn[2]["data"]
    elif fault == "duplicate_event":
        inn.append(inn[2])
    elif fault == "missing_event":
        del inn[36]
    elif fault == "wrong_router_method":
        msg["instructions"][0]["data"] = "1"
    elif fault == "extra_transfer":
        inn.append(inn[1])
    elif fault in ("vault_delta", "relay_delta", "matched_pool_delta"):
        key = {"vault_delta": relay["destination"], "relay_delta": relay["source"],
               "matched_pool_delta": inn[20]["parsed"]["info"]["destination"]}[fault]
        bal, = [r for r in m["postTokenBalances"] if msg["accountKeys"][r["accountIndex"]]["pubkey"] == key]
        q = bal["uiTokenAmount"]
        q["amount"] = str(int(q["amount"]) + 1)
    _, receipt = replay(tx)
    assert receipt["paid"] is None
    assert receipt["route_payment"]["unassigned_route_outflow"] == "10.97525"
    assert "dflow_fee_amount" not in receipt["route_payment"]
