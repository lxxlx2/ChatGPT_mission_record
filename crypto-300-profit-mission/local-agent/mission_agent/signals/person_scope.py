"""Read-only, opt-in local ledger partitions. No production registry or sender wiring."""
from dataclasses import dataclass
from pathlib import Path
import re

from ..meme.holder_ranks import valid_pubkey
from .runtime_io import parse_unique_json, read_regular_file_bytes


def _person_id(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value) is not None


@dataclass(frozen=True)
class PersonWalletScope:
    person_id: str
    wallets: tuple[str, ...]

    def __post_init__(self):
        if (not _person_id(self.person_id) or not isinstance(self.wallets, tuple)
                or not (1 <= len(self.wallets) <= 32) or not all(valid_pubkey(w) for w in self.wallets)
                or len(set(self.wallets)) != len(self.wallets)):
            raise ValueError("INVALID_PERSON_WALLET_SCOPE")
        object.__setattr__(self, "wallets", tuple(sorted(self.wallets)))

    def for_wallet(self, wallet):
        if wallet not in self.wallets:
            raise ValueError("WALLET_OUTSIDE_PERSON_SCOPE")
        return PersonWalletScope(self.person_id, (wallet,))


def load_staged_person_scopes(path: Path, *, allowed_person_ids: frozenset[str]) -> dict[str, PersonWalletScope]:
    """Require a trusted local registry and explicit allow-list; never enable a scanner."""
    if (not isinstance(allowed_person_ids, frozenset) or not (1 <= len(allowed_person_ids) <= 32)
            or not all(_person_id(p) for p in allowed_person_ids)):
        raise ValueError("EXPLICIT_STAGED_PERSONS_REQUIRED")
    raw = read_regular_file_bytes(
        Path(path),
        max_bytes=262144,
        nofollow=True,
        file_error=(ValueError, "PERSON_REGISTRY_FILE_REQUIRED"),
        size_error=(ValueError, "PERSON_REGISTRY_TOO_LARGE"),
    )
    data = parse_unique_json(
        raw,
        require_dict=False,
        duplicate_error=(ValueError, "DUPLICATE_PERSON_REGISTRY_KEY"),
        invalid_error=(ValueError, "INVALID_PERSON_REGISTRY"),
    )
    if not isinstance(data, dict) or not isinstance(data.get("persons"), list):
        raise ValueError("INVALID_PERSON_REGISTRY")
    known, scopes, assigned_wallets = set(), {}, set()
    for entry in data["persons"]:
        if (not isinstance(entry, dict) or not _person_id(entry.get("person_id"))
                or type(entry.get("enabled")) is not bool):
            raise ValueError("INVALID_PERSON_REGISTRY")
        person = entry["person_id"]
        if person in known:
            raise ValueError("DUPLICATE_PERSON_ID")
        known.add(person)
        if not entry["enabled"]:
            continue
        if person not in allowed_person_ids:
            raise ValueError("UNAPPROVED_STAGED_PERSON")
        wallets = entry.get("wallets")
        if not isinstance(wallets, list) or not all(
            isinstance(w, dict) and w.get("chain") == "solana" and valid_pubkey(w.get("address")) for w in wallets
        ):
            raise ValueError("INVALID_PERSON_WALLETS")
        scope = PersonWalletScope(person, tuple(w["address"] for w in wallets))
        if assigned_wallets.intersection(scope.wallets):
            raise ValueError("WALLET_IN_MULTIPLE_PERSON_SCOPES")
        assigned_wallets.update(scope.wallets)
        scopes[person] = scope
    if set(scopes) != allowed_person_ids:
        raise ValueError("STAGED_PERSON_NOT_ENABLED")
    return scopes
