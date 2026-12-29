"""A local Solana transport drives the real enumeration, vault and role readers."""
from copy import deepcopy

import pytest

from mission_agent.meme.cluster import RPCError, RPCJobBudgetExceeded, SYSTEM_PROGRAM, WalletClusterAnalyzer
from test_meme_holder_ranks import key, profile, SIGNER_IDS
from test_meme_pool_vaults import (
    BASE_VAULT, MINT, P, POOL, PROGRAM, QUOTE, QUOTE_VAULT, account, k, market, mint, pool, vault,
)


class HolderBank:
    """A 60% PumpSwap vault, 10% exchange, and ten 3% ordinary owners."""
    def __init__(self, conflict=False, unavailable=False):
        self.calls = []
        self.conflict = conflict
        self.unavailable = unavailable
        supply = mint()
        supply[36:44] = (1000).to_bytes(8, "little")
        self.accounts = {MINT: account(P, supply), POOL: account(PROGRAM, pool()),
                         QUOTE: account(P, mint()), QUOTE_VAULT: account(P, vault(2000, 250))}
        self.holders = {}
        for address, holder, raw in [(4000, 3000, 600), (4001, 3001, 100)] + [
            (4000 + i, SIGNER_IDS[i-2], 30) for i in range(2, 12)
        ]:
            token = vault(1000, raw)
            token[32:64] = k(holder)
            self.holders[key(address)] = raw
            self.accounts[key(address)] = {**account(P, token), "space": len(token)}
            self.accounts.setdefault(key(holder), {"owner": SYSTEM_PROGRAM, "executable": False})

    def call(self, method, params, ttl=0):
        self.calls.append((method, params[0]))
        if method == "getProgramAccounts":
            assert params[0] == P
            data = [{"pubkey": address, "account": self.accounts[address]} for address in self.holders]
        elif method == "getMultipleAccounts":
            data = [self.accounts[address] for address in params[0]]
            if self.conflict and params[0] == [POOL, BASE_VAULT, QUOTE_VAULT, MINT, QUOTE]:
                data[1] = account(P, vault(1000, 599))
        elif method == "getAccountInfo":
            assert params[0] == POOL
            if self.unavailable:
                raise self.unavailable("pool unavailable")
            data = self.accounts[POOL]
        elif method == "getTokenSupply":
            data = {"amount": "1000", "decimals": 0}
        elif method == "getTokenLargestAccounts":
            data = [{"address": address, "amount": str(raw), "decimals": 0}
                    for address, raw in self.holders.items()]
        else:
            raise AssertionError(method)
        return {"context": {"slot": 100}, "value": data}


def overview():
    return {"query_scope": "overview", "mint": MINT, "observed_at": 100, "supply_raw": "1000",
            "decimals": 0, "token_profile": profile(), "market": market(),
            "coverage": {"snapshot_slots": {"supply": 100}, "gaps": ["HOLDER_ENUMERATION_ON_DEMAND"]},
            "metrics": {"RAW_TOP10_PCT": "94.00"}, "holders": [],
            **{field: {"status": "NOT_REQUESTED"} for field in
               ("pool_vaults", "pool_holder_roles", "special_address_roles")}}


def reader(scope, rpc, parent=None):
    return WalletClusterAnalyzer(
        MINT, rpc=rpc, query_scope=scope, opening_base=parent, enumerate_holder_ranks=True,
        special_registry={"addresses": {key(3001): {"role": "CEX", "source": "fixture"}}},
        read_pool_vaults=True, audit_holder_binary=True, exhaust_history=True,
    )


@pytest.mark.parametrize("scope", ["opening", "holders"])
def test_scoped_roles_and_adjusted_shares_match_full_snapshot_without_wallet_history(scope):
    base = overview()
    original = deepcopy(base)
    full = reader("full", HolderBank())
    full._expected_mint_program = P
    _, _, _, ranks, pool_read, binding, special = full._holder_snapshot(profile(), market())
    bank = HolderBank()
    child = reader(scope, bank, base).analyze()
    assert base == original
    assert child["pool_vaults"]["status"] == pool_read["status"] == "VAULT_BALANCE_SNAPSHOT"
    assert child["pool_holder_roles"] == binding
    assert binding["status"] == "SELECTED_VAULT_BOUND" and binding["vault_raw"] == "600"
    assert child["special_address_roles"]["rankings"] == special["rankings"]
    assert special["rankings"]["metrics"]["known_ex_lp"]["deducted_raw"] == "600"
    assert child["holder_rankings"]["role_sufficient_top10"] == ranks["role_sufficient_top10"]
    assert child["metrics"]["GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"] == "30.0000"
    assert child["metrics"]["GLOBAL_EX_LP_OWNER_TOP10_PCT"] == "37.0000"
    assert [method for method, _ in bank.calls].count("getProgramAccounts") == 1
    assert not {method for method, _ in bank.calls} & {
        "getTokenSupply", "getTokenLargestAccounts", "getSignaturesForAddress", "getTransaction",
    }
    if scope == "holders":
        assert "launch_flow" not in child
        original_child = deepcopy(child)
        bank.calls.clear()
        opening = reader("opening", bank, child).analyze()
        assert child == original_child and not bank.calls
        for field in ("pool_vaults", "pool_holder_roles", "special_address_roles", "holder_rankings"):
            assert opening[field] == child[field]
    else:
        opening = child
    assert opening["quick_check"]["pool_like_owners_excluded"] == [POOL]


@pytest.mark.parametrize("scope", ["holders", "opening"])
def test_same_slot_conflict_withdraws_inherited_share_without_erasing_balances(scope):
    base = overview()
    report = reader(scope, HolderBank(conflict=True), base).analyze()
    assert report["pool_holder_roles"]["status"] == "SAME_SLOT_CONTRADICTION"
    assert "POOL_HOLDER_SAME_SLOT_CONTRADICTION" in report["coverage"]["gaps"]
    assert report["holder_rankings"]["owners"][0]["raw"] == "600"
    assert report["metrics"]["GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"] == "UNRESOLVED"
    assert report["metrics"]["RAW_TOP10_PCT"] == "UNRESOLVED"
    assert base["metrics"]["RAW_TOP10_PCT"] == "94.00"


def test_optional_vault_read_failure_preserves_ranks_but_budget_stop_propagates():
    child = reader("holders", HolderBank(unavailable=RPCError), overview()).analyze()
    assert child["pool_vaults"]["reason"] == "RPC_UNAVAILABLE"
    assert child["holder_rankings"]["status"] == "COMPLETE_SNAPSHOT"
    assert child["special_address_roles"]["rankings"]["metrics"]["known_ex_lp"]["deducted_raw"] == "600"
    with pytest.raises(RPCJobBudgetExceeded):
        reader("holders", HolderBank(unavailable=RPCJobBudgetExceeded), overview()).analyze()
