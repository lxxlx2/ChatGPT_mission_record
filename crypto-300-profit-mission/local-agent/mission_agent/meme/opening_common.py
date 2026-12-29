"""Shared constraints for launch-account discovery and invocation boundaries."""
from .holder_ranks import valid_pubkey


def valid_pool_query(params, build):
    try:
        _, options = params
        slot, filters = options["minContextSlot"], options["filters"]
        mint = filters[2]["memcmp"]["bytes"]
        # Dict equality alone accepts True for 1 and floats for offsets.
        return (type(slot) is int and slot > 0 and valid_pubkey(mint)
                and options["withContext"] is True and type(filters[0]["dataSize"]) is int
                and all(type(rule["memcmp"]["offset"]) is int for rule in filters[1:])
                and params == build(mint, slot))
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def child_indices(group, pos):
    depth = group[pos].get("stackHeight", 1)
    for i in range(pos + 1, len(group)):
        if group[i]["stackHeight"] <= depth:
            break
        if group[i]["stackHeight"] == depth + 1:
            yield i


def direct_children(group, pos):
    return [group[i] for i in child_indices(group, pos)]
