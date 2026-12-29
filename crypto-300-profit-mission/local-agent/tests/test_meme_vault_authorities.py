"""Offline mainnet projections plus synthetic counterexamples for holder roles."""
import base64
import hashlib
import json

import pytest

from mission_agent.meme import kamino_markets as markets
from mission_agent.meme.cluster import WalletClusterAnalyzer
from mission_agent.meme.holder_ranks import (
    b58decode32, collect_mint_holder_ranks, find_program_address,
)
from mission_agent.meme.pool_programs import DLMM, PUMP, WHIRLPOOL
from mission_agent.meme.special_roles import apply_sufficient_top10
from mission_agent.meme.vault_authorities import (
    ASSOCIATED_TOKEN_PROGRAM, KAMINO_LEND, STATIC_VAULT_ROLES, pool_related_authority,
)
from test_meme_holder_ranks import MINT, P, P22, RPC, account, key
from test_meme_pool_vaults import QUOTE, QUOTE_VAULT, account as metadata, k, pool

SPECIAL = "GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"
KAMINO = ("PROTOCOL_VAULT", "KAMINO_LEND_MARKET_AUTHORITY_PDA")
CREATOR = ("PROTOCOL_VAULT", "PUMPSWAP_CREATOR_FEE_AUTHORITY_PDA")


def test_archived_market_snapshot_and_observed_mainnet_authorities():
    # 2026-12-29 archive. Only public program addresses and market keys.
    data = json.loads(markets.SNAPSHOT.read_bytes())
    assert data["response_sha256"] == "4888d059042efa39e4c9584d8a0699cfde401309974bdadd65f00ef126efde1e"
    assert data["archived_at_utc"] == "2026-12-29T12:14:43Z"
    assert len(markets.LENDING_MARKETS) == len(set(markets.LENDING_MARKETS)) == 53
    derived = {owner for owner, role in STATIC_VAULT_ROLES.items() if role == KAMINO}
    assert len(derived) == 53 and derived.isdisjoint(markets.LENDING_MARKETS)
    # INF at slot 487194975. These two protocol PDAs came from the holder index.
    assert {"3DiGQ4cKL1NLVh2VG7LrhqGw5PsoLXJsYawzkwFUkW8d",
            "81BgcfZuZf9bESLvw3zDkh7cZmMtDwTPgkCvYu7zx26o"} <= derived
    # Shared DLMM Pro authority observed in both GPRO and INF.
    assert STATIC_VAULT_ROLES["FSUXyUKbTJ4A5Ccz5M6Uo4J2myc3RsDKTPU9vZwyeXru"] == (
        "PROTOCOL_VAULT", "METEORA_DLMM_PRO_POOL_AUTHORITY_PDA")


@pytest.mark.parametrize("change", ["missing", "symlink", "digest", "duplicate_key", "repeated_market",
                                     "invalid_key", "count", "source", "time", "response", "network"])
def test_invalid_market_snapshot_never_yields_partial_list(tmp_path, monkeypatch, change, caplog):
    path = tmp_path / "snapshot.json"
    data = json.loads(markets.SNAPSHOT.read_bytes())
    if change == "repeated_market":
        data["markets"][1] = data["markets"][0]
    elif change == "invalid_key":
        data["markets"][0] = "bad"
    elif change == "count":
        data["market_count"] -= 1
    elif change == "source":
        data["source"] = "invalid"
    elif change == "time":
        data["archived_at_utc"] = "2026-13-01T00:00:00Z"
    elif change == "response":
        data["response_sha256"] = "unknown"
    elif change == "network":
        data["network"] = "devnet"
    raw = json.dumps(data).encode()
    if change == "duplicate_key":
        raw = b'{"network":"mainnet-beta",' + raw[1:]
    if change == "symlink":
        path.symlink_to(markets.SNAPSHOT)
    elif change != "missing":
        path.write_bytes(raw)
        if change != "digest":
            # Exercise semantic validation independently of the pinned byte digest.
            monkeypatch.setattr(markets, "SNAPSHOT_SHA256", hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(markets, "SNAPSHOT", path)
    assert markets.load_markets() == ()
    assert "Kamino snapshot unavailable" in caplog.text


def test_unlisted_market_does_not_make_a_vault():
    owner = find_program_address([b"lma", k(123)], KAMINO_LEND)[0]
    analyzer = WalletClusterAnalyzer(MINT, rpc=RPC([]))
    assert analyzer._role(owner, {"value": None})[0] == "UNRESOLVED"
    assert analyzer._role(key(123), {"value": {"owner": KAMINO_LEND}})[0] == "PROGRAM_OWNED_UNRESOLVED"


def _archived_dlmm():
    # GPRO enumeration 487144806, metadata 487196153. Preserve only the
    # discriminator and the two mint/reserve pairs, zero all unrelated bytes.
    # Full pool bytes SHA256 217dcec8fc5b2d28dc8bafd9f501c10362b8bd885e0405c9a082f8ae7c692ab9.
    raw = bytearray(904)
    raw[:8] = bytes.fromhex("210b3162b565b10d")
    raw[88:216] = base64.b64decode(
        "mVQ/Z+DfmrWjov1x/jXZhJlKhIm4xxlxgAQUkqANkugGm4hX/quBhPtof2NGGMA12sQ53BrrO1WYoPAAAAAA"
        "AYz3tSK+53YEop6pQk+SKgqhuWuYlVJ67C/qH+wp5Mm+omwnQMIABcfOGQU2j1gtI6vr6K4DRuLOm3r0oyVbpV0=")
    return ("GPRR2u6NS5yBQHWGauoJ9HXgjrTH8dDsrBfTV5zAYvDH", "3GFtPrTvwzvWBHhL1wrMttnUKSgyDfW7zDuyJ6WDPMZ5",
            "34KUvLsNFU1sFKVBTzPvFvtE4hSpCVcm5SCNfsp3bsKm", raw)


def test_archived_other_dlmm_pair_is_infrastructure_and_never_a_reserve():
    mint, authority, ata, raw = _archived_dlmm()
    assert pool_related_authority(mint, P22, authority, metadata(DLMM, raw), None, {ata: authority}) == (
        authority, ("PUBLIC_INFRA", "METEORA_DLMM_OTHER_PAIR_AUTHORITY"), ata)


@pytest.mark.parametrize("change", ["discriminator", "base_reserve", "quote_reserve", "wrong_owner",
                                     "token_program", "unsupported_program", "executable", "bad_layout", "wrong_space"])
def test_invalid_dlmm_identity_must_stay_unresolved(change):
    mint, authority, ata, raw = _archived_dlmm()
    offsets = {"discriminator": 0, "base_reserve": 152, "quote_reserve": 184}
    if change in offsets:
        raw[offsets[change]] ^= 1
    token = P if change == "token_program" else P22
    if change == "unsupported_program":
        token = key(17)
        ata = _ata(authority, mint, token)
    acct = metadata(DLMM, raw[:-1] if change == "bad_layout" else raw)
    acct["executable"] = change == "executable"
    if change == "wrong_space":
        acct["space"] = len(raw) + 1
    owners = {ata: key(1) if change == "wrong_owner" else authority}
    assert pool_related_authority(mint, token, authority, acct, None, owners) is None


def _ata(owner, mint, token=P):
    seeds = [b58decode32(v) for v in (owner, token, mint)]
    return find_program_address(seeds, ASSOCIATED_TOKEN_PROGRAM)[0]


@pytest.mark.parametrize("change", ["none", "bump", "tier", "same_pair", "missing_ata"])
def test_whirlpool_uses_stored_adaptive_fee_tier_and_excludes_only_other_pairs(change):
    raw = bytearray(653)
    raw[:8] = hashlib.sha256(b"account:Whirlpool").digest()[:8]
    raw[8:40], raw[41:45] = k(7), bytes((2, 0, 11, 0))
    for offset, n in ((101, 11), (181, 12), (133, 13), (213, 14)):
        raw[offset:offset+32] = k(n)
    authority, raw[40] = find_program_address([b"whirlpool", k(7), k(11), k(12), bytes((11, 0))], WHIRLPOOL)
    if change == "bump":
        raw[40] ^= 1
    if change == "tier":
        raw[43:45] = raw[41:43]
    mint = key(11) if change == "same_pair" else MINT
    ata = _ata(authority, mint)
    owners = {} if change == "missing_ata" else {ata: authority}
    expected = (authority, ("PUBLIC_INFRA", "ORCA_WHIRLPOOL_OTHER_PAIR_AUTHORITY"), ata)
    result = pool_related_authority(mint, P, authority, metadata(WHIRLPOOL, raw), None, owners)
    assert result == (expected if change == "none" else None)


def _pump():
    raw = pool()
    addr, raw[8] = find_program_address([b"pool", bytes(2), k(7000), k(1000), k(2000)], PUMP)
    creator = find_program_address([b"creator_vault", k(8000)], PUMP)[0]
    raw[171:203] = b58decode32(_ata(addr, QUOTE))
    return addr, creator, raw


@pytest.mark.parametrize("change", ["none", "bump", "no_creator", "short", "missing_hint", "wrong_hint",
                                     "missing_vault", "wrong_vault", "wrong_creator", "base_mint", "fake_vault"])
def test_pump_creator_needs_its_own_quote_vault_and_observed_fee_ata(change):
    addr, creator, raw = _pump()
    mint = MINT if change == "base_mint" else QUOTE
    ata = _ata(creator, mint)
    vault = _ata(addr, QUOTE)
    if change == "fake_vault":
        # The decoded field, observed owner and hint agree on a non-ATA.
        vault = QUOTE_VAULT
        raw[171:203] = b58decode32(vault)
    hint = {"authority": addr, "target_vault": vault}
    owners = {vault: addr, ata: creator}
    if change == "bump":
        raw[8] ^= 1
    elif change == "no_creator":
        raw[211:243] = bytes(32)
    elif change == "short":
        raw = raw[:211]
    elif change == "missing_hint":
        hint = None
    elif change == "wrong_hint":
        hint["target_vault"] = key(10)
    elif change == "missing_vault":
        del owners[vault]
    elif change == "wrong_vault":
        owners[vault] = key(19)
    elif change == "wrong_creator":
        owners[ata] = key(20)
    result = pool_related_authority(mint, P, addr, metadata(PUMP, raw), hint, owners)
    assert result == ((creator, CREATOR, ata) if change == "none" else None)


def test_archived_pump_fee_authority_from_quote_and_creator_atas():
    # GPRO account projection at 487196153. The two owners and two ATAs
    # are from enumeration 487144806. Omit unrelated account fields.
    # Pool SHA256 026ef851704f580f6875fa1374e85210d2adc5f64a007e83a224486eb3768c8f.
    fields = base64.b64decode(
        "8ZptBBGxbbz8AAAh6CYY68ECZvKRWDf4X+DTxvA8ujXd61/Yt/ikBApr/kV/HlvLHjv+qf/BW9EV6CJCq1W9k/o4oA7h"
        "dqF5iRjz5J2v5ZOMJWpYrJfkXrGjdZJReS03VmPSCPTnFvTz8URMHEU5y2D5RwHffmR0t4fHVA1JXe7YqL5gsbnWGmEp"
        "ay7IiF5eaqJqCO0skwsrOs373FrsrNMfp7xshwMT2Q0dsplQmWtJxdtJYk+Z5pjh9mF3bTr8mno/iSf+gHc21hE=")
    raw = bytearray(301)
    raw[:107], raw[139:203], raw[211:243] = fields[:107], fields[107:171], fields[171:]
    mint = "GPRR2u6NS5yBQHWGauoJ9HXgjrTH8dDsrBfTV5zAYvDH"
    addr = "EA9kfPqKAzutqKd8NuwyGQ32WWYCJ6mvGbNBJneYCWiU"
    vault = "49d7ALh8uHGsdjrwGztACNHQrkx1UXfSACNaZbnwtTa4"
    creator = "2JeqMXXixnc4szmyan39arJ8vpzgmq3xVbtH1h1aGujY"
    ata = "6b27f1rtdkpQ7Qx2JwCx49Df33HRDhPhkrdwQjQU7DoL"
    hint = {"authority": addr, "target_vault": vault}
    assert pool_related_authority(mint, P22, addr, metadata(PUMP, raw), hint, {vault: addr, ata: creator}) == (
        creator, CREATOR, ata)


@pytest.mark.parametrize("change", ["none", "foreign_program", "registry", "zero_ata", "missing_pool"])
def test_fee_binding_preserves_conflicting_roles_and_top10_read_budget(change):
    addr, creator, raw = _pump()
    ata = _ata(creator, QUOTE)
    rows = []

    def add(address, owner, balance):
        row = account(1, 1, balance)
        row["pubkey"] = address
        row["account"]["data"]["parsed"]["info"].update(mint=QUOTE, owner=owner)
        rows.append(row)

    add(ata, creator, 0 if change == "zero_ata" else 60)
    if change == "zero_ata":
        add(key(53), creator, 60)
    add(_ata(addr, QUOTE), addr, 1)
    for n in range(99):
        add(key(100+n), key(900+n), 2)
    rpc = RPC(rows)
    registry = {"addresses": {creator: {"role": "UNRESOLVED", "source": "RPC_REGISTRY"}}}
    analyzer = WalletClusterAnalyzer(QUOTE, rpc=rpc, special_registry=registry if change == "registry" else None)
    batches = []

    def read(batch, _):
        batches.append(batch)
        accounts = {addr: metadata(PUMP, raw)}
        if change == "foreign_program":
            accounts[creator] = {"owner": key(500), "executable": False}
        return {"context": {"slot": 101}, "value": [accounts.get(o) for o in batch]}

    ranks = collect_mint_holder_ranks(QUOTE, P, 259, 0, 100, rpc, analyzer._role,
                                    owner_reader=read, top10_roles_only=change == "missing_pool")
    apply_sufficient_top10(ranks)
    first = ranks["owners"][0]
    assert first["owner"] == creator and creator not in ranks["verified_pool_authorities"]
    if change == "none":
        assert len(batches) == 2 and all(not {addr, creator} <= set(batch) for batch in batches)
        assert (first["role"], first["role_source"]) == CREATOR
        assert first["role_binding"]["pool"] == addr
        assert first["role_binding"]["token_account"] == ata
        assert first["role_binding"]["enumeration_sha256"] == ranks["response_sha256"]
        assert first["role_binding"]["pool_metadata_slot"] == 101
    else:
        assert "role_binding" not in first and ranks["metrics"][SPECIAL] == "UNRESOLVED"
        if change == "registry":
            assert first["role_source"] == "RPC_REGISTRY"
        if change == "missing_pool":
            assert len(batches) == 1 and addr not in batches[0]
