"""The address cursor orders slots, but cannot establish execution order within a slot."""
from copy import deepcopy
from itertools import permutations

import pytest

import test_frank_ca_launch_flow as pump
from test_ca_meteora_opening import ALICE, BOB, DEV, MINT, START, Source, report, transaction
from mission_agent.meme import launch_flow


class PagedSource(Source):
    def call(self, method, params, ttl):
        if method != "getSignaturesForAddress":
            return super().call(method, params, ttl)
        self.calls.append((method, params))
        rows = [{"signature": sig, "slot": tx["slot"], "err": tx["meta"]["err"]}
                for sig, tx in reversed(self.transactions.items())]
        cursor = params[1].get("before")
        offset = next(i + 1 for i, r in enumerate(rows) if r["signature"] == cursor) if cursor else 0
        return rows[offset:offset + 1]


def opening(source, order):
    source.transactions = {**{sig: source.transactions[sig] for sig in order}, **source.transactions}
    return report(source)


def sale(signature, raw="7", slot=START):
    return {"signature": signature, "slot": slot, "token_raw": raw}


@pytest.mark.parametrize("order", permutations(("creator", "dev-buy", "creator-sell")))
@pytest.mark.parametrize("factory,nested", [(Source, False), (PagedSource, True)])
def test_same_slot_dbc_creator_sale_independent_of_page_order(order, factory, nested):
    source = factory()
    source.transactions["creator-sell"] = transaction(START, "creator-sell", DEV, "sell", nested=nested)
    result = opening(source, order)
    assert result["status"] == "OK"
    assert result["signature_requests"] == (7 if factory is PagedSource else 2)
    assert [p[0] for m, p in source.calls if m == "getTransaction"] == list(source.transactions)
    assert all(m != "getBlock" for m, _ in source.calls)
    creator = next(row for row in result["buyers"] if row["is_creator"])
    assert creator["verified_sales"] == [sale("creator-sell")]
    assert result["dev"]["sell_status"] == "VERIFIED"
    assert result["dev"]["verified_sell"] == sale("creator-sell")
    assert result["dev"]["early_bought_raw"] == "25"
    assert result["sniper_window"]["owners"] == [ALICE]


def test_unordered_same_slot_sales_and_buys_have_stable_evidence_without_a_first_fill():
    def collect(order):
        source = Source()
        for name in ("sell-z", "sell-a"):
            source.transactions[name] = transaction(START, name, DEV, "sell", nested=True)
        source.transactions["buy-a"] = transaction(START, "buy-a", DEV, "buy")
        source.transactions["other"] = transaction(START, "other", BOB, "buy")
        return opening(source, order)

    order = ("other", "sell-z", "dev-buy", "creator", "sell-a", "buy-a")
    result = collect(order)
    assert result == collect(reversed(order))
    assert result["status"] == "OK"
    creator = next(row for row in result["buyers"] if row["is_creator"])
    assert creator["rank"] is creator["first_signature"] is creator["bought_raw"] is None
    assert set(creator["first_signatures"]) == {"dev-buy", "buy-a"}
    assert result["dev"]["early_bought_raw"] is None
    assert result["dev"]["sell_status"] == "VERIFIED"
    assert result["dev"]["verified_sales"] == creator["verified_sales"] == [sale("sell-a"), sale("sell-z")]
    assert result["dev"]["verified_sell"] in creator["verified_sales"]


@pytest.mark.parametrize("include_proved", [True, False])
def test_gap_does_not_erase_a_proved_sale_or_establish_absence(include_proved):
    source = Source()
    source.transactions["broken"] = transaction(START, "broken", DEV, "sell", nested=True)
    source.transactions["broken"]["meta"]["innerInstructions"][0]["instructions"].pop()
    if include_proved:
        source.transactions["proved"] = transaction(START, "proved", DEV, "sell")
    result = opening(source, ("proved", "broken") if include_proved else ("broken",))
    assert result["status"] == "PARTIAL" and result["transaction_errors"] == 1
    assert result["dev"]["sell_status"] == ("VERIFIED" if include_proved else "UNRESOLVED")
    assert result["dev"]["verified_sell"] == (sale("proved") if include_proved else None)
    assert "summary" not in result


def test_creator_sale_does_not_require_a_ranked_purchase_or_the_pool_snapshot_owner():
    source = Source()
    del source.transactions["dev-buy"]
    source.transactions["snapshot"] = transaction(START, "snapshot", BOB, "sell")
    source.transactions["proved"] = transaction(START, "proved", DEV, "sell")
    result = opening(source, ("snapshot", "proved"))
    assert result["dev"]["creator"] == DEV and result["dev"]["verified_sell"] == sale("proved")
    assert not any(row["is_creator"] for row in result["buyers"])


def test_multiple_nested_swaps_on_one_signature_are_one_sale_with_both_fills():
    source = Source()
    tx = source.transactions["double"] = transaction(START, "double", DEV, "sell", nested=True)
    group = tx["meta"]["innerInstructions"][0]["instructions"]
    group.extend(deepcopy(group))
    tx["meta"]["preTokenBalances"][0]["uiTokenAmount"]["amount"] = "17"
    result = opening(source, ("creator", "double"))
    assert result["status"] == "OK"
    assert result["buyers"][0]["verified_sales"] == [sale("double", "14")]
    assert result["dev"]["verified_sell"] == sale("double", "14")


@pytest.mark.parametrize("side", ["buy", "sell"])
@pytest.mark.parametrize("create_first", [True, False])
def test_nested_instruction_order_inside_one_signature_is_binding(side, create_first):
    source = Source()
    tx = source.transactions["creator"]
    trade = transaction(START, "creator", DEV, side, nested=True)
    init_group = tx["meta"]["innerInstructions"][0]["instructions"]
    children = trade["meta"]["innerInstructions"][0]["instructions"]
    init_group[:] = init_group + children if create_first else children + init_group
    for field in ("preTokenBalances", "postTokenBalances"):
        tx["meta"][field] = trade["meta"][field]
    del source.transactions["dev-buy"]
    result = report(source)
    if create_first:
        assert result["status"] == "OK"
        if side == "sell":
            assert result["dev"]["verified_sell"] == sale("creator")
        else:
            assert result["dev"]["early_bought_raw"] == "25"
    else:
        assert result["status"] == "PARTIAL" and "summary" not in result
        assert result["dev"] is None


def test_conflicting_create_does_not_publish_whichever_creator_was_parsed_first():
    source = Source()
    source.transactions["other"] = transaction(START, "other", ALICE, "create")
    source.transactions["proved"] = transaction(START, "proved", DEV, "sell")
    result = opening(source, ("creator", "proved", "other"))
    assert result["status"] == "PARTIAL" and result["reason"] == "CONFLICTING_LAUNCH_CREATION"
    assert result["creator"] is result["dev"] is None and "summary" not in result


@pytest.mark.parametrize("same_slot", [True, False])
def test_pump_sales_never_include_prelaunch_slots_or_failed_transactions(same_slot):
    txs = pump.fixture([("before", START - 1, "sell", pump.DEV, 1),
                        ("failed", START, "sell", pump.DEV, 3),
                        ("proved", START, "sell", pump.DEV, 5),
                        ("create", START, "create", pump.DEV, 0),
                        ("buy", START, "buy", pump.DEV, 25)])
    txs["failed"]["meta"]["err"] = {"InstructionError": [1, "InvalidArgument"]}
    if not same_slot:
        del txs["proved"]
    rpc = pump.Replay(txs)
    result = launch_flow.collect_launch_flow(pump.MINT, rpc, launch=pump.LAUNCH)
    assert "failed" not in rpc.tx_reads and not rpc.block_reads
    assert result["status"] == "OK"
    assert result["dev"]["sell_status"] == ("VERIFIED" if same_slot else "NOT_OBSERVED_IN_READ_WINDOW")
    assert result["dev"]["verified_sell"] == (sale("proved", "5") if same_slot else None)
    assert result["buyers"][0]["verified_sales"] == ([sale("proved", "5")] if same_slot else [])


def test_developer_read_window_remains_distinct_from_ranked_buyer_cutoff(monkeypatch):
    monkeypatch.setattr(launch_flow, "MAX_BUYERS", 1)
    source = Source()
    source.transactions["sniper"] = transaction(START + 3, "sniper", DEV, "sell")
    source.transactions["outside"] = transaction(START + 5, "outside", DEV, "sell")
    result = opening(source, ("creator", "dev-buy", "early", "sell", "sniper"))
    assert result["dev"]["verified_sell"] == sale("sniper", slot=START + 3)
    assert result["buyers"][0]["verified_sales"] == []
    assert [p[0] for m, p in source.calls if m == "getTransaction"] == [
        "creator", "dev-buy", "early", "sell", "sniper"]


@pytest.mark.parametrize("create_first", [True, False])
def test_pump_multiple_sales_respect_outer_instruction_order(create_first):
    tx = pump.transaction("launch", START, "sell", pump.DEV, 11)
    message = tx["transaction"]["message"]
    creation = pump.transaction("launch", START, "create")["transaction"]["message"]["instructions"]
    trades = message["instructions"] * 2
    message["instructions"] = creation + trades if create_first else trades + creation
    groups = tx["meta"]["innerInstructions"]
    groups.append(deepcopy(groups[0]))
    for index, group in enumerate(groups, start=int(create_first)):
        group["index"] = index
    result = launch_flow.collect_launch_flow(pump.MINT, pump.Replay({"launch": tx}), launch=pump.LAUNCH)
    if create_first:
        assert result["status"] == "OK"
        assert result["dev"]["verified_sales"] == [sale("launch", "22")]
    else:
        assert result["status"] == "PARTIAL" and "summary" not in result
        assert result["dev"] is None or result["dev"]["verified_sell"] is None


def test_duplicate_pump_launch_does_not_publish_sale_evidence():
    txs = pump.fixture([("create", START, "create", pump.DEV, 0),
                        ("sell", START + 1, "sell", pump.DEV, 11),
                        ("other", START + 2, "create_v2", pump.DEV, 0)])
    result = launch_flow.collect_launch_flow(pump.MINT, pump.Replay(txs), launch=pump.LAUNCH)
    assert result["status"] == "PARTIAL" and result["reason"] == "CONFLICTING_LAUNCH_CREATION"
    assert result["dev"] is None or result["dev"]["verified_sell"] is None
    assert "summary" not in result


@pytest.mark.parametrize("misordered", ["buy", "sell", None])
def test_verified_block_positions_bind_sales_and_creation_at_cutoff(monkeypatch, misordered):
    monkeypatch.setattr(launch_flow, "MAX_BUYERS", 1)
    create, a, b, sell_z, sell_a = ("1" * 63 + key for key in "23465")
    txs = pump.fixture([(sell_a, START, "sell", pump.DEV, 2),
                        (a, START, "buy", "a", 3),
                        (b, START, "buy", "b", 4),
                        (sell_z, START, "sell", pump.DEV, 7),
                        (create, START, "create", pump.DEV, 0)])
    signatures = [create, b, sell_z, sell_a, a]
    if misordered:
        signatures.insert(0, signatures.pop(1 if misordered == "buy" else 2))
    rpc = pump.Replay(txs, block=pump.cutoff_block(signatures))
    result = launch_flow.collect_launch_flow(pump.MINT, rpc, launch=pump.LAUNCH)
    assert len(rpc.block_reads) == 1
    assert result["cutoff_order"]["status"] == "VERIFIED"
    if misordered:
        assert result["status"] == "PARTIAL" and "summary" not in result
        assert result["dev"] is None or result["dev"]["verified_sell"] is None
    else:
        assert result["status"] == "OK" and result["buyers"][0]["owner"] == "b"
        assert result["dev"]["verified_sales"] == [sale(sell_z), sale(sell_a, "2")]
