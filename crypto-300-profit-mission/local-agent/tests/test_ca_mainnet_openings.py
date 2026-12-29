"""Mainnet receipts reduced to decoder inputs, 2026-12-29.

The pool and public program accounts are retained for PDA checks. Participants,
associated accounts and signatures use consistent aliases. No source endpoint,
unrelated router payload, fee detail or logs. The three successful receipts
span the complete creation through +3 window. The next signature is a boundary
only, NOT a complete buyer leaderboard. Prices and amounts are not fabricated.
"""
import json
from pathlib import Path

import pytest
from mission_agent.meme import launch_flow as flow


class OpeningClip:
    def __init__(self, name):
        raw = Path(__file__).with_name("fixtures") / f"ca_opening_{name}.json"
        self.sample = json.loads(raw.read_bytes())
        self.pool = self.sample["pool"]
        self.rows = self.sample["rows"]
        self.receipts = {tx["transaction"]["signatures"][0]: tx for tx in self.sample["txs"]}

    def call(self, method, params, ttl):
        if method == "getMultipleAccounts":
            assert params[0] == [self.pool["pool"]]
            return {"context": {"slot": self.pool["slot"]}, "value": [self.sample["account"]]}
        if method == "getSignaturesForAddress":
            return [] if "before" in params[1] else self.rows[::-1]
        assert method == "getTransaction"
        return self.receipts.get(params[0])

    def run(self):
        return flow.collect_launch_flow(
            self.pool["mint"], self, launch={"pump": {"slot": self.pool["slot"]}},
            opening_pool=self.pool["pool"], prefetch_page_transactions=False)


@pytest.mark.parametrize("protocol,paid,received", [
    ("orca", 19000000000, 209157318223073497),
    ("dlmm", 64507958, 87605818335),
])
def test_actual_pool_sniper_window(protocol, paid, received):
    clip = OpeningClip(protocol)
    creator, buyer = clip.sample["creator"], clip.sample["buyer"]
    assert creator != buyer
    a, b, c, boundary = clip.rows
    assert a["slot"] == b["slot"] == c["slot"] < boundary["slot"] - 3
    assert a["transactionIndex"] < b["transactionIndex"] < c["transactionIndex"]
    swap = clip.receipts[c["signature"]]
    keys = swap["transaction"]["message"]["accountKeys"]
    transfers = [ix["parsed"]["info"] for group in swap["meta"]["innerInstructions"]
                 for ix in group["instructions"] if ix.get("parsed", {}).get("type") == "transferChecked"]
    assert transfers[0]["authority"] == buyer
    assert [int(leg["tokenAmount"]["amount"]) for leg in transfers[:2]] == [paid, received]
    assert transfers[1]["source"] == clip.pool["base_vault"]
    if protocol == "orca":
        assert keys[0]["pubkey"] == creator and keys[0]["signer"]
        assert any(k["pubkey"] == buyer and k["signer"] for k in keys[1:])
    else:
        assert transfers[2]["source"] == transfers[1]["destination"]
        assert transfers[2]["tokenAmount"] == transfers[1]["tokenAmount"]
        assert transfers[2]["authority"] == buyer  # Same transaction sold elsewhere.
    out = clip.run()
    assert out["status"] == "PARTIAL" and "first_buyers" not in out["summary"]
    assert out["address"] == clip.pool["pool"] and out["opening_scope"] == "POOL"
    assert out["creator"] == creator and "issuance" not in out["create"]
    assert out["sniper_window"] == dict(start_slot=a["slot"], end_slot=a["slot"]+3,
                                        status="OK", verified_count=1, owners=[buyer])
    assert out["summary"]["snipers"]["bought_raw"] == str(received)


@pytest.mark.parametrize("protocol", ["orca", "dlmm"])
def test_missing_mainnet_swap_is_not_zero_snipers(protocol):
    clip = OpeningClip(protocol)
    clip.receipts.pop(clip.rows[2]["signature"])
    out = clip.run()
    assert out["sniper_window"]["status"] != "OK"
    assert (out.get("summary", {}).get("snipers") or {}).get("count") is None
