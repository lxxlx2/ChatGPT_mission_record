from copy import deepcopy
from hashlib import sha256, sha512
import json
import unittest

from mission_agent.frank.parser import DEX_PROGRAMS, WSOL
from mission_agent.hashing import digest
from mission_agent.meme.dbc_history_payment import COMPUTE, PROGRAM, SWAP2, SYSTEM, prove_dbc_history_buy
from mission_agent.meme.historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
from mission_agent.meme.holder_ranks import (
    LEGACY_TOKEN_PROGRAM, TOKEN_2022_PROGRAM, _b58, b58decode32, find_program_address,
)
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.signals.buy_admission import BACKPACK_MINT, BuyDeliveryGate
from mission_agent.signals.classifier import classify
from mission_agent.signals.engine import Engine
from mission_agent.signals.evaluator import known_usdc_event
from mission_agent.signals.policy import load_policy
from mission_agent.signals.scanner import Scanner
from mission_agent.signals.store import Ledger
from test_frank_scanner_source_integrity import FixtureRPC
from test_frank_v1 import POLICY


def address(label):
    return _b58(sha256(label.encode()).digest())


def pda(seed, *keys):
    return find_program_address([seed, *(b58decode32(key) for key in keys)], PROGRAM)[0]


def parsed(program, kind, depth, **info):
    return {"programId": program, "stackHeight": depth, "parsed": {"type": kind, "info": info}}


def dbc_buy(target_program, *, transient, create_target=False, mint=None):
    label = f"{target_program}/{transient}/{create_target}/{mint}"
    owner, config = [address(label + key) for key in ("signer", "config")]
    mint = mint or address(label + "mint")
    authority, event_authority = pda(b"pool_authority"), pda(b"__event_authority")
    base, quote = sorted((mint, WSOL), key=b58decode32, reverse=True)
    pool = pda(b"pool", config, base, quote)
    base_vault, quote_vault = [pda(b"token_vault", item, pool) for item in (mint, WSOL)]
    source = canonical_token_account(owner, WSOL, LEGACY_TOKEN_PROGRAM)
    dest = canonical_token_account(owner, mint, target_program)
    accounts = [authority, config, pool, source, dest, base_vault, quote_vault, mint, WSOL, owner,
                target_program, LEGACY_TOKEN_PROGRAM, PROGRAM, event_authority, PROGRAM]
    names = list(dict.fromkeys([owner, *accounts, COMPUTE, ASSOCIATED_TOKEN_PROGRAM, SYSTEM]))
    signature = _b58(sha512(label.encode()).digest())
    paid, bought, minimum = 309_431, 157_209_582, 156_000_000
    data = _b58(SWAP2 + paid.to_bytes(8, "little") + minimum.to_bytes(8, "little") + bytes([0]))
    outer = [{"programId": COMPUTE, "accounts": [], "stackHeight": 1, "data": "a"}]

    def create_ata(account, token, program):
        return parsed(ASSOCIATED_TOKEN_PROGRAM, "createIdempotent", 1, account=account, mint=token,
                      source=owner, systemProgram=SYSTEM, tokenProgram=program, wallet=owner)

    if create_target:
        outer.append(create_ata(dest, mint, target_program))
    if transient:
        outer.extend([create_ata(source, WSOL, LEGACY_TOKEN_PROGRAM),
                      parsed(SYSTEM, "transfer", 1, source=owner, destination=source, lamports=paid),
                      parsed(LEGACY_TOKEN_PROGRAM, "syncNative", 1, account=source)])
    swap_index = len(outer)
    outer.append({"programId": PROGRAM, "accounts": accounts, "stackHeight": 1, "data": data})
    if transient:
        outer.append(parsed(LEGACY_TOKEN_PROGRAM, "closeAccount", 1, account=source, destination=owner, owner=owner))
    cpis = [
        parsed(LEGACY_TOKEN_PROGRAM, "transferChecked", 2, source=source, destination=quote_vault,
               mint=WSOL, authority=owner, tokenAmount={"amount": str(paid), "decimals": 9}),
        parsed(target_program, "transferChecked", 2, source=base_vault, destination=dest,
               mint=mint, authority=authority, tokenAmount={"amount": str(bought), "decimals": 6}),
        {"programId": PROGRAM, "accounts": [event_authority], "stackHeight": 2, "data": "a"},
    ]

    def balance(account, token, holder, program, decimals, raw):
        return {"accountIndex": names.index(account), "mint": token, "owner": holder, "programId": program,
                "uiTokenAmount": {"amount": str(raw), "decimals": decimals}}

    pre = [
        balance(dest, mint, owner, target_program, 6, 100),
        balance(base_vault, mint, authority, target_program, 6, 1_000_000_000),
        balance(quote_vault, WSOL, authority, LEGACY_TOKEN_PROGRAM, 9, 1_000_000),
        balance(source, WSOL, owner, LEGACY_TOKEN_PROGRAM, 9, 500_000),
    ]
    post = deepcopy(pre)
    deltas = [bought, -bought, paid, -paid]
    for row, delta in zip(post, deltas):
        amount = row["uiTokenAmount"]
        amount["amount"] = str(int(amount["amount"]) + delta)
    native_pre = [0] * len(names)
    native_post = [0] * len(names)
    native_pre[0] = 1_000_000_000
    native_post[0] = native_pre[0] - 5_000
    if transient:
        pre.pop()
        post.pop()
        native_post[0] -= paid
    if create_target:
        pre.pop(0)
        post[0]["uiTokenAmount"]["amount"] = str(bought)
    tx = {
        "slot": 83401, "blockTime": 1700000000, "version": 0,
        "transaction": {"signatures": [signature], "message": {
            "accountKeys": [{"pubkey": name, "signer": name == owner} for name in names], "instructions": outer,
        }},
        "meta": {"err": None, "fee": 5_000, "preBalances": native_pre, "postBalances": native_post,
                 "preTokenBalances": pre, "postTokenBalances": post,
                 "innerInstructions": [{"index": swap_index, "instructions": cpis}]},
    }
    return signature, tx, owner, mint


class MeteoraDbcWalletPaymentTest(unittest.TestCase):
    def test_exact_in_supports_wrapped_or_existing_wsol_and_both_token_programs(self):
        cases = [(TOKEN_2022_PROGRAM, True, False), (LEGACY_TOKEN_PROGRAM, False, True)]
        for program, transient, create_target in cases:
            with self.subTest(program=program, transient=transient, create_target=create_target):
                signature, tx, owner, mint = dbc_buy(program, transient=transient, create_target=create_target)
                trade = prove_dbc_history_buy(signature, tx, owner, mint)
                self.assertEqual(trade["direction"], "BUY")
                self.assertEqual(trade["mint"], mint)
                self.assertEqual((trade["token_amount_raw"], trade["token_decimals"]), ("157209582", 6))
                self.assertEqual((trade["quote_asset"], trade["quote_amount_raw"], trade["quote_decimals"]),
                                 (WSOL, "309431", 9))
                self.assertEqual(trade["quote_legs"], [{"asset": WSOL, "raw_delta": "-309431", "decimals": 9}])
                self.assertEqual(trade["instruction_evidence"]["program"], PROGRAM)
                self.assertEqual(trade["amount_predicate"], "UNDETERMINED")
                event = classify(signature, tx, owner)
                self.assertEqual(event["classification"], "ACTIVE_TRADE")
                self.assertEqual(event["classification_reason"], "METEORA_DBC_BOUND_BUY")
                self.assertEqual(event["trade"]["quote_asset"], "SOL")
                self.assertEqual(event["trade"]["quote_legs"], [{"asset": "SOL", "raw_delta": "-309431", "decimals": 9}])
                self.assertFalse(known_usdc_event(event["trade"]))
                evidence = event["evidence"].copy()
                self.assertEqual(evidence.pop("evidence_sha256"), digest(evidence))
        self.assertNotIn(PROGRAM, DEX_PROGRAMS)

    def test_rejects_unrelated_signature_mint_owner_and_failed_transaction(self):
        signature, tx, owner, mint = dbc_buy(TOKEN_2022_PROGRAM, transient=True)
        self.assertIsNone(prove_dbc_history_buy(_b58(b"z" * 64), tx, owner, mint))
        self.assertIsNone(prove_dbc_history_buy(signature, tx, owner, address("different CA")))
        self.assertIsNone(prove_dbc_history_buy(signature, tx, address("different owner"), mint))
        self.assertEqual(classify(_b58(b"z" * 64), tx, owner)["classification"], "UNKNOWN_NEEDS_REVIEW")
        self.assertEqual(classify(signature, tx, address("different owner"))["classification"], "UNKNOWN_NEEDS_REVIEW")
        tx["meta"]["err"] = {"InstructionError": [4, 3]}
        self.assertIsNone(prove_dbc_history_buy(signature, tx, owner, mint))
        self.assertEqual(classify(signature, tx, owner)["classification"], "FAILED_TX")

    def test_rejects_unbound_route_legs_and_balance_mismatches(self):
        failures = ("signer", "config", "vault", "mode", "other_transfer", "payment_amount",
                    "payment_authority", "received_different_mint", "event_with_wallet", "conservation",
                    "wrapped_balance", "sponsored_wrap", "duplicate_inner")
        for field in failures:
            with self.subTest(field=field):
                signature, tx, owner, mint = dbc_buy(TOKEN_2022_PROGRAM, transient=True)
                msg = tx["transaction"]["message"]
                meta = tx["meta"]
                group = meta["innerInstructions"][0]
                swap = msg["instructions"][group["index"]]
                payment, receipt, event = group["instructions"]
                if field == "signer":
                    msg["accountKeys"][0]["signer"] = False
                elif field == "config":
                    swap["accounts"][1] = SYSTEM
                elif field == "vault":
                    swap["accounts"][5] = swap["accounts"][6]
                elif field == "mode":
                    swap["data"] = _b58(SWAP2 + (309_431).to_bytes(8, "little") + bytes(8) + bytes([2]))
                elif field == "other_transfer":
                    group["instructions"].append(deepcopy(payment))
                elif field == "payment_amount":
                    payment["parsed"]["info"]["tokenAmount"]["amount"] = "309430"
                elif field == "payment_authority":
                    payment["parsed"]["info"]["authority"] = swap["accounts"][0]
                elif field == "received_different_mint":
                    receipt["parsed"]["info"]["mint"] = WSOL
                elif field == "event_with_wallet":
                    event["accounts"].append(owner)
                elif field == "conservation":
                    meta["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "1000000000"
                elif field == "wrapped_balance":
                    meta["postBalances"][msg["accountKeys"].index({"pubkey": swap["accounts"][3], "signer": False})] = 1
                elif field == "sponsored_wrap":
                    msg["instructions"][2]["parsed"]["info"]["source"] = swap["accounts"][0]
                elif field == "duplicate_inner":
                    meta["innerInstructions"].append(deepcopy(group))
                self.assertIsNone(prove_dbc_history_buy(signature, tx, owner, mint))
                self.assertNotEqual(classify(signature, tx, owner)["classification"], "ACTIVE_TRADE")


def test_dbc_buy_uses_existing_durable_scanner_and_qualification(tmp_path):
    database, assets = tmp_path / "ledger.sqlite", tmp_path / "assets.json"
    authorized = dbc_buy(TOKEN_2022_PROGRAM, transient=True)
    excluded = dbc_buy(LEGACY_TOKEN_PROGRAM, transient=True, mint=BACKPACK_MINT)
    as_of = authorized[1]["blockTime"] + 1
    assets.write_text(json.dumps({"version": 1, "records": [
        {"chain": "solana", "mint": mint, "status": "VERIFIED_MEME", "source": "fixture", "observed_at": as_of,
         "name": "样例币"}
        for mint in (authorized[3], excluded[3])
    ]}))
    ledger = Ledger(database)
    gate = BuyDeliveryGate(assets, clock=lambda: as_of)
    checkpoint = {"signature": _b58(bytes(64)), "slot": 1}
    rpcs = {}
    for signature, tx, owner, _ in (authorized, excluded):
        ledger.checkpoint(owner, checkpoint["signature"], checkpoint["slot"])
        entry = {"signature": signature, "slot": tx["slot"], "blockTime": tx["blockTime"]}
        rpcs[owner] = FixtureRPC({None: [entry, checkpoint]}, {signature: tx})

    tracked = dict.fromkeys(rpcs, "frank")
    service = Scanner(ledger, tracked, tmp_path / "raw", rpcs, mode="LIVE")
    for owner in tracked:
        assert service.cycle(owner)["new_signatures"] == 1
    engine = Engine(ledger, load_policy(POLICY), dry_run=False, delivery_gate=gate)
    assert engine.drain() == 2
    rows = read_buys(database, assets, as_of=as_of)["rows"]
    assert [(row["mint"], row["paid"], row["currency"]) for row in rows] == [(authorized[3], "0.000309431", "SOL")]
    assert ledger.db.execute("SELECT count(*) FROM trades").fetchone()[0] == 2
    assert ledger.db.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0
    ledger.db.close()

    restarted = Ledger(database)
    service = Scanner(restarted, tracked, tmp_path / "raw", rpcs, mode="LIVE")
    for signature, _, owner, _ in (authorized, excluded):
        assert service.cycle(owner)["new_signatures"] == 0
        assert rpcs[owner].raw_reads == [signature]
    assert Engine(restarted, load_policy(POLICY), dry_run=False, delivery_gate=gate).drain() == 0
    assert restarted.db.execute("SELECT count(*) FROM trades").fetchone()[0] == 2
    assert restarted.db.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0
    restarted.db.close()


if __name__ == "__main__":
    unittest.main()
