"""A system-owned account can belong to a protocol rather than a signer."""
from copy import deepcopy

import pytest

from mission_agent.meme.cluster import SYSTEM_PROGRAM, WalletClusterAnalyzer
from mission_agent.meme.holder_ranks import JUPITER_LIQUIDITY_AUTHORITY, on_ed25519_curve
from mission_agent.meme.special_roles import apply_sufficient_top10
from test_meme_holder_ranks import MINT, RPC, key

CPMM_AUTH = "GpMZbSM2GgvTKHJirzeGfMFoaZ8UR2X7F4v8vHTvxFbL"
AMM_V4_AUTH = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
SPECIAL = "GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"
SYSTEM = {"value": {"owner": SYSTEM_PROGRAM, "executable": False}}


@pytest.mark.parametrize("owner,source", [
    (CPMM_AUTH, "RAYDIUM_CPMM_VAULT_PDA"),
    (AMM_V4_AUTH, "RAYDIUM_AMM_V4_VAULT_PDA"),
    (JUPITER_LIQUIDITY_AUTHORITY, "JUPITER_LEND_LIQUIDITY_PDA"),
])
def test_shared_authorities_excluded_for_fresh_and_bound_reports(owner, source):
    reader = WalletClusterAnalyzer(MINT, rpc=RPC([]))
    expected = ("PROTOCOL_VAULT", source)
    assert reader._role(owner, SYSTEM) == reader._role(owner, {"value": None}) == expected
    assert reader._role(owner, None) == expected
    rows = [{"owner": owner, "role": "ORDINARY", "role_source": "RPC_SYSTEM_OWNED",
             "account_count": 6, "raw": "500", "token_account": key(7)}]
    rows += [dict(owner=key(i), role="ORDINARY", raw="50", token_account=key(i+90))
             for i in range(30, 40)]
    ranks = dict(status="COMPLETE_SNAPSHOT", supply_raw="1000", nonzero_owner_count=11,
                 owners=rows, metrics={"GLOBAL_OWNER_TOP10_PCT": "95.0000"})
    apply_sufficient_top10(ranks)
    old = dict(holders=rows[:1], decimals=0, supply_raw="1000", holder_rankings=ranks)
    original = deepcopy(old)
    sample, fixed = reader._bound_snapshot(old)[6:8]
    assert old == original and old["holder_rankings"]["metrics"][SPECIAL] == "95.0000"
    assert (sample[0].role, sample[0].role_source) == expected
    assert fixed["owners"][0]["account_count"] == 6 and fixed["nonzero_owner_count"] == 11
    assert fixed["metrics"][SPECIAL] == "50.0000"
    assert fixed["metrics"]["GLOBAL_OWNER_TOP10_PCT"] == "95.0000"
    assert fixed["role_sufficient_top10"]["prefix"][SPECIAL]["excluded_owners"] == [owner]
    assert not reader.rpc.requests


def test_unknown_system_owned_pda_is_not_a_verified_vault_or_an_ordinary_wallet():
    reader = WalletClusterAnalyzer(MINT, rpc=RPC([]))
    owner = key(200)
    assert on_ed25519_curve(owner) is False
    assert reader._role(owner, SYSTEM) == ("UNRESOLVED", "RPC_SYSTEM_OWNED_OFF_CURVE")
    row = dict(owner=owner, raw="13", token_account=key(201), role="ORDINARY", role_source="RPC_SYSTEM_OWNED")
    old = dict(status="COMPLETE_SNAPSHOT", supply_raw="13", owners=[row], metrics={})
    apply_sufficient_top10(old)
    assert old["metrics"][SPECIAL] == "100.0000"
    sample, fixed = reader._bound_snapshot({"holders": [row], "holder_rankings": old})[6:8]
    assert sample[0].role == fixed["owners"][0]["role"] == "UNRESOLVED"
    assert fixed["owners"][0]["raw"] == "13"
    assert fixed["metrics"][SPECIAL] == "UNRESOLVED"
    assert fixed["role_sufficient_top10"]["prefix"][SPECIAL]["blocker"]["owner"] == owner
    assert not reader.rpc.requests


def test_known_special_exclusion_does_not_promote_unresolved_owners():
    owners = [
        dict(owner=key(10), raw="500", role="PROTOCOL_VAULT"),
        dict(owner=key(11), raw="300", role="CEX"),
        dict(owner=key(12), raw="100", role="UNRESOLVED"),
        dict(owner=key(13), raw="90", role="UNRESOLVED"),
        dict(owner=key(14), raw="10", role="ORDINARY"),
    ]
    ranks = dict(status="COMPLETE_SNAPSHOT", supply_raw="1000", owners=owners,
                 verified_pool_authorities=[key(12)])
    apply_sufficient_top10(ranks)
    assert ranks["metrics"]["GLOBAL_EX_KNOWN_SPECIAL_OWNER_TOP10_PCT"] == "10.0000"
    assert ranks["role_sufficient_top10"]["metrics"][SPECIAL] == "UNRESOLVED"
    assert ranks["role_sufficient_top10"]["prefix"][SPECIAL]["blocker"]["owner"] == key(13)
