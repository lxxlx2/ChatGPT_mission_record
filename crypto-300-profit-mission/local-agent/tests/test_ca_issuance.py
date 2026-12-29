"""Mint evidence belongs to an invocation, not every pool for a mint."""
from contextlib import closing
from copy import deepcopy


import pytest

from mission_agent.meme import dbc_opening, dbc_hook_opening, launchlab_opening, opening_pools
from mission_agent.meme.issuance import confirmed_origin
from mission_agent.meme.job_checkpoint import JobCheckpoint
from mission_agent.mission_control import ca_latest
from test_ca_meteora_opening import AUTH, BASE_VAULT, MINT, POOL, START, TOKEN, Source, key, report


SIG = '2' * 88
PROFILE = dict(slot=START + 8, program_id=TOKEN, decimals=6, mint_close_authority_excluded=True)


def launch():
    source = Source()
    tx = source.transactions.pop("creator")
    source.transactions = {SIG: tx, **source.transactions}
    tx["transaction"]["signatures"] = [SIG]
    group = tx["meta"]["innerInstructions"][0]["instructions"]
    for action, fields in [("initializeMint2", dict(decimals=6)), ("mintTo", dict(amount="7", account=BASE_VAULT)),
                           ("mintToChecked", dict(tokenAmount=dict(decimals=6, amount="5"), account=BASE_VAULT))]:
        group.append({"stackHeight": 3, "programId": TOKEN, "parsed": {
            "type": action, "info": dict(mint=MINT, mintAuthority=AUTH, **fields)}})
    return source, group


def test_split_nested_issuance_ignores_other_mints():
    source, group = launch()
    quote = deepcopy(group[-1])
    quote["parsed"]["info"]["mint"] = key("other")
    group.insert(1, quote)
    flow = report(source)
    proof = confirmed_origin(flow, MINT, PROFILE)
    assert proof["initial_raw"] == proof["vault_raw"] == "12"
    assert proof["signature"] == SIG and proof["address"] == POOL
    for profile in [dict(PROFILE, decimals=8), dict(PROFILE, slot=START - 1),
                    dict(PROFILE, mint_close_authority_excluded=False)]:
        assert not confirmed_origin(flow, MINT, profile)
    assert not confirmed_origin(dict(flow, opening_scope="POOL"), MINT, PROFILE)
    assert not confirmed_origin(flow, key("other"), PROFILE)


@pytest.mark.parametrize("damage,reason", [
    ("empty", "MINT_INITIALIZATION_MISSING"), ("missing", "INITIAL_VAULT_CREDIT_MISSING"),
    ("duplicate", "CONFLICTING_MINT_INITIALIZATION"), ("other-parent", "UNBOUND_MINT_TO"),
    ("authority", "UNBOUND_MINT_TO"), ("wrong-account", "INITIAL_VAULT_CREDIT_MISSING"),
    ("wrong-program", "UNBOUND_MINT_TO"), ("overflow", "INVALID_MINT_AMOUNT"),
    ("decimal", "INVALID_MINT_AMOUNT"), ("missing-field", "MALFORMED_ISSUANCE_INSTRUCTION"),
])
def test_unproved_issuance_does_not_erase_verified_pool_trades(damage, reason):
    source, group = launch()
    info = group[-1]["parsed"]["info"]
    if damage == "empty": del group[1:]
    if damage == "missing": del group[2:]
    if damage == "duplicate": group.append(deepcopy(group[1]))
    if damage == "other-parent": group[-1]["stackHeight"] = 2
    if damage == "authority": info["mintAuthority"] = key("wrong")
    if damage == "wrong-account":
        for ix in group[2:]:
            ix["parsed"]["info"]["account"] = key("outside")
    if damage == "wrong-program": group[-1]["programId"] = key("wrong")
    if damage == "overflow": info["tokenAmount"]["amount"] = str(2**64 - 1)
    if damage == "decimal": info["tokenAmount"]["decimals"] = 5
    if damage == "missing-field": del info["tokenAmount"]
    flow = report(source)
    assert flow["create"]["issuance_gap"] == reason
    assert flow["status"] == "OK" and not confirmed_origin(flow, MINT, PROFILE)
    assert flow["sniper_window"]["verified_count"] == 1


@pytest.mark.parametrize("protocol", [dbc_opening, dbc_hook_opening, launchlab_opening])
def test_common_discovery_keeps_protocol_and_integer_boundaries(protocol):
    params = protocol.pool_query(MINT, START)
    assert opening_pools.valid_query(params)
    for i in range(3):
        damaged = deepcopy(params)
        f = damaged[1]["filters"][i]
        if i == 0: f["dataSize"] = float(f["dataSize"])
        else: f["memcmp"]["offset"] = float(f["memcmp"]["offset"])
        assert not opening_pools.valid_query(damaged)
    params[1]["withContext"] = 1
    assert not opening_pools.valid_query(params)


@pytest.mark.parametrize("change,expected", [
    ("later", "LATER_POOL"), ("same", "SAME_SLOT"), ("earlier", None),
    ("other-job", None), ("changed-snapshot", None), ("other-mint", None), ("no-prior", None)])
def test_only_pinned_issuance_crosses_to_selected_pool(tmp_path, monkeypatch, change, expected):
    source, _ = launch()
    base = dict(mint=MINT, token_profile=PROFILE, ca_job_id="b"*32)
    sibling = dict(ca_job_id="d"*32, mint=MINT, launch_flow=report(source))
    monkeypatch.setattr(ca_latest, "opening_snapshot", lambda *args: sibling if change != "no-prior" else None)
    venue = key("other-pool")
    query = dict(query_scope="opening", opening_pool=venue, base_job_id=base["ca_job_id"], base_report_sha256="e"*64)
    prior = ca_latest.pinned_opening(None, base, query["base_report_sha256"], venue)
    job = dict(query, job_id="c"*32, mint=MINT, preset="standard", created_at=1)
    JobCheckpoint.create(tmp_path, job, "fixture", dict(max_wire_attempts=None, max_elapsed_seconds=None), opening_prior=prior)
    sibling.clear()
    slot = START + {"same": 0, "earlier": -1}.get(change, 1)
    flow = dict(opening_scope="POOL", address=venue, create=dict(create_instruction_observed=True, slot=slot),
                summary={"snipers": {"count": 7}})
    if change == "other-job": query["base_job_id"] = "0"*32
    if change == "changed-snapshot": query["base_report_sha256"] = "0"*64
    current = dict(mint=key("other") if change == "other-mint" else MINT, launch_flow=flow)
    with closing(JobCheckpoint(tmp_path, job["job_id"], readonly=True)) as cp:
        ca_latest.apply_opening_query(current, query, cp)
    assert flow.get("origin", {}).get("relation") == expected
    assert flow["summary"] == {"snipers": {"count": 7}} and flow["address"] == venue
    if expected:
        assert flow["origin"]["issuer_job_id"] == "d"*32 and flow["origin"]["address"] == POOL
