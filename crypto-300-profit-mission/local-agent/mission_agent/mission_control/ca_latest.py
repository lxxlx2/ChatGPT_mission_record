"""Read CA report families by their original observation, never by finish order."""
from ..signals.runtime_io import read_confined_file_bytes, valid_epoch_seconds
from .ca_saved import done_marker, read_full_index, valid_network


_PARENT_SCOPES = {
    "holders": ("overview", "full"),
    "opening": ("overview", "holders"),
    "full": ("overview", "holders", "opening"),
    "wallet": ("overview", "holders", "opening", "full"),
}
_SCOPED_COVERAGE = {
    "overview": "CA_OVERVIEW_ONLY", "holders": "CA_HOLDERS_ONLY",
    "opening": "CA_OPENING_ONLY", "wallet": "SINGLE_WALLET_ON_BOUND_CA",
}


def _fields(value):
    return value if isinstance(value, dict) else {}


def _scope_matches(report):
    scope = report.get("query_scope", "full")
    coverage = report["coverage"].get("scope")
    selected = report.get("opening_pool")
    if selected is not None:
        flow = _fields(report.get("launch_flow"))
        if (scope != "opening" or selected == report.get("mint") or not isinstance(selected, str)
                or not selected or flow.get("address") != selected or flow.get("opening_scope") != "POOL"):
            return False
    if scope == "full":
        return coverage not in _SCOPED_COVERAGE.values()
    return isinstance(scope, str) and scope in _SCOPED_COVERAGE and (
        coverage is None or coverage == _SCOPED_COVERAGE[scope])


def _linked(child, parent, digest):
    """A holder-derived opening keeps its overview sample and holder ranking."""
    scope = child.get("query_scope", "full")
    if (not _scope_matches(child) or not _scope_matches(parent)
            or parent.get("query_scope", "full") not in _PARENT_SCOPES.get(scope, ())
            or child["mint"] != parent["mint"] or child.get("base_job_id") != parent["ca_job_id"]
            or child.get("base_report_sha256") != digest):
        return False
    if parent.get("holder_recovery") and scope != "wallet":
        return False
    if scope == "holders" and parent.get("query_scope", "full") == "full":
        recovery = _fields(child.get("holder_recovery"))
        slot = recovery.get("requested_slot")
        return (type(slot) is int and slot > 0
                and slot in (_fields(parent["coverage"].get("snapshot_slots")).get("supply"),
                             _fields(parent.get("token_profile")).get("slot"))
                and type(recovery.get("try_index")) is bool)
    if scope == "wallet":
        when = child["coverage"].get("snapshot_observed_at", parent["observed_at"])
        return valid_epoch_seconds(when) and when == parent["observed_at"]
    if scope not in ("opening", "holders"):
        # Full analyses read a fresh balance snapshot of their own.
        return True
    bound = parent["coverage"]
    sample = child["coverage"]
    if "snapshot_observed_at" in sample:
        when = sample["snapshot_observed_at"]
        if not valid_epoch_seconds(when) or when != bound.get("snapshot_observed_at", parent["observed_at"]):
            return False
    if "snapshot_slots" in sample and sample["snapshot_slots"] != bound.get("snapshot_slots"):
        return False
    if parent.get("query_scope") == "holders":
        ranks = _fields(child.get("holder_rankings"))
        original = _fields(parent.get("holder_rankings"))
        if any(ranks.get(key) != original.get(key) for key in ("snapshot_slot", "response_sha256")):
            return False
    return True


def _root(manager, report, digest=None):
    """The allowed parent scopes form a DAG ending in overview or standalone full."""
    while "base_job_id" in report or "base_report_sha256" in report:
        parent = manager._saved_job_report_with_digest(report.get("base_job_id"))
        if not parent or not _linked(report, *parent):
            return None
        report, digest = parent
    if report.get("query_scope", "full") in ("overview", "full") and _scope_matches(report):
        return report, digest
    return None


def valid_lineage(manager, report):
    # Some historical standalone detail reports have no parent fields. A
    # wallet read can still bind to their exact bytes without joining a family.
    if "base_job_id" not in report and "base_report_sha256" not in report:
        return _scope_matches(report)
    return _root(manager, report) is not None


def valid_parent(manager, report, scope):
    if report.get("holder_recovery") and scope != "wallet":
        return False
    if report.get("query_scope", "full") not in _PARENT_SCOPES[scope]:
        return False
    return valid_lineage(manager, report) if scope == "wallet" else _root(manager, report) is not None


def _when(manager, report, digest, created=None):
    # New markers preserve submission order across queueing, long runs and
    # restarts. Older reports can only establish the original source epoch or,
    # without a checkpoint, the observation recorded on the root itself.
    if digest:
        marker = done_marker(manager, report["ca_job_id"])
        if marker and marker["report_sha256"] == digest:
            created = marker.get("job_created_at")
    epoch = _fields(report.get("collection_checkpoint")).get("source_epoch_started_at")
    for value in (created, epoch, report.get("observed_at")):
        if type(value) in (int, float) and 0 < value < 4_102_444_800:
            return value
    return 0


def _pointed(manager, mint, name):
    try:
        raw = read_confined_file_bytes(manager.report_root, (mint,), name, max_bytes=32)
        return manager._saved_job_report_with_digest(raw.decode("ascii"))
    except (OSError, ValueError):
        return None


def _overview(manager, mint):
    saved = _pointed(manager, mint, "latest-overview-job.txt")
    if (saved and saved[0]["mint"] == mint and saved[0].get("query_scope") == "overview"
            and _root(manager, *saved)):
        return saved
    return None


def _full_or_legacy(manager, mint):
    try:
        report = read_full_index(manager, mint)
    except (OSError, ValueError, RecursionError):
        return None
    if (not isinstance(report, dict) or report.get("mint") != mint or not valid_network(report)
            or report.get("query_scope", "full") != "full"):
        return None
    report.pop("execution_quote_30_usdc", None)
    if "ca_job_id" not in report:
        if "base_job_id" in report or "base_report_sha256" in report:
            return None
        return report, None
    # The full pointer is a copy, not a commit. Always require its DONE record.
    saved = manager._saved_job_report_with_digest(report["ca_job_id"])
    return saved if saved and saved[0] == report else None


def child_pointer(scope, key, pool):
    if pool is not None:
        from ..meme.holder_ranks import valid_pubkey
        if scope != "opening" or not valid_pubkey(pool):
            raise ValueError("INVALID_SOLANA_CA")
        return f"opening-{key}-{pool}.txt"
    return f"{scope}-{key}.txt"


def scoped_child(manager, parent, digest, scope, pool=None):
    key = parent.get("ca_job_id")
    if not manager._valid_job_id(key) or scope not in ("opening", "holders"):
        return None
    saved = _pointed(manager, parent["mint"], child_pointer(scope, key, pool))
    if saved and saved[0].get("opening_pool") == pool and saved[0].get("query_scope") == scope and _linked(saved[0], parent, digest):
        return saved
    return None


def saved_wallet(manager, base, digest, owner):
    key = base["ca_job_id"]
    saved = _pointed(manager, base["mint"], f"wallet-{key}-{owner}.txt")
    if (saved and saved[0].get("query_scope") == "wallet" and saved[0].get("focus_owner") == owner
            and _linked(saved[0], base, digest)):
        return saved
    return None


def _opening_quality(report):
    flow = _fields(report.get("launch_flow"))
    status = flow.get("status")
    verified_window = _fields(flow.get("sniper_window")).get("status") == "OK"
    if status == "OK" and verified_window:
        return 3
    count = _fields(_fields(flow.get("summary")).get("first_buyers")).get("count")
    if status == "OK" or verified_window or (
            status == "PARTIAL" and flow.get("version") == 2 and type(count) is int and count >= 0):
        return 2
    return int(status == "PARTIAL")


def reusable_child(report):
    if report.get("query_scope") == "holders":
        return (_fields(report.get("holder_rankings")).get("status") == "COMPLETE_SNAPSHOT"
                and _fields(report.get("pool_holder_roles")).get("status") != "SAME_SLOT_CONTRADICTION"
                and not report["coverage"].get("top_account_context_errors"))
    return _opening_quality(report) == 3


def _child_order(manager, report, digest=None, created=None):
    quality = (int(reusable_child(report)) if report["query_scope"] == "holders"
               else _opening_quality(report))
    return quality, _when(manager, report, digest, created)


def opening_for_overview(manager, base, digest):
    direct = scoped_child(manager, base, digest, "opening")
    holders = scoped_child(manager, base, digest, "holders") if base.get("query_scope") == "overview" else None
    nested = scoped_child(manager, *holders, "opening") if holders else None
    # On an exact tie keep the opening bound to the published holder snapshot.
    best = max((s for s in (nested, direct) if s), key=lambda s: _child_order(manager, *s), default=None)
    return best[0] if best else None


def opening_fields(prior):
    if prior.get("opening_pool") or not isinstance(prior.get("launch_flow"), dict):
        return None
    return {key: prior.get(key) for key in ("ca_job_id", "mint", "observed_at", "launch_flow", "quick_check")}


def opening_snapshot(manager, base, digest):
    """Keep the selected prior as a separate dated observation in a full analysis."""
    child = opening_for_overview(manager, base, digest)
    # A full run started from H may use a direct opening of its own
    # overview A. Never reach across to a different holder snapshot H2.
    from_overview = False
    if base.get("query_scope") == "holders":
        parent = manager._saved_job_report_with_digest(base.get("base_job_id"))
        if parent and _linked(base, *parent):
            direct = scoped_child(manager, *parent, "opening")
            if direct and (not child or _opening_quality(direct[0]) > _opening_quality(child)):
                child, from_overview = direct[0], True
    prior = base
    if child and isinstance(child.get("launch_flow"), dict) and _opening_quality(child) >= _opening_quality(base):
        prior = child
    snapshot = opening_fields(prior)
    if snapshot is None:
        return None
    if prior is child:
        snapshot.update(base_job_id=child["base_job_id"], base_report_sha256=child["base_report_sha256"])
        if from_overview:
            snapshot.update(holder_job_id=base["ca_job_id"], holder_report_sha256=digest)
        elif child["base_job_id"] != base["ca_job_id"]:
            snapshot.update(ancestor_overview_id=base["ca_job_id"], ancestor_overview_sha256=digest)
    return snapshot


def _full_order(manager, report, digest=None, created=None):
    if "ca_job_id" not in report:
        return _when(manager, report, None), 0
    root = _root(manager, report, digest)
    if not root:
        return None
    requested = _when(manager, report, digest, created)
    return (requested if root[0] is report else _when(manager, *root)), requested


def should_publish(manager, report, created, base):
    """Compare under the manager lock before replacing a mutable index."""
    scope = report.get("query_scope", "full")
    mint = report["mint"]
    if scope == "full":
        prior = _full_or_legacy(manager, mint)
        previous = _full_order(manager, *prior) if prior else None
        order = _full_order(manager, report, created=created)
        return order is not None and (not previous or order >= previous)
    if scope == "overview":
        prior = _overview(manager, mint)
        return not prior or _when(manager, report, None, created) >= _when(manager, *prior)
    if scope in ("opening", "holders"):
        digest = report["base_report_sha256"]
        if not _linked(report, base, digest):
            return False
        prior = scoped_child(manager, base, digest, scope, report.get("opening_pool"))
        return not prior or _child_order(manager, report, created=created) >= _child_order(manager, *prior)
    if scope == "wallet":
        prior = saved_wallet(manager, base, report["base_report_sha256"], report["focus_owner"])
        if prior:
            prior_version = prior[0].get("wallet_pnl_version", 1)
            if type(prior_version) is int:
                return (report.get("wallet_pnl_version", 1), _when(manager, report, None, created)) >= (
                    prior_version, _when(manager, *prior))
    return True


def select_report(manager, mint):
    full = _full_or_legacy(manager, mint)
    base = _overview(manager, mint)
    order = _full_order(manager, *full) if full else None
    if not base:
        return full[0] if order else None
    # A full analysis of an old overview is still attached to that old root.
    # A standalone full wins an otherwise indistinguishable legacy tie.
    same_root = False
    if order:
        root_time = _when(manager, *base)
        if order[0] > root_time:
            return full[0]
        if order[0] == root_time:
            same_root = _root(manager, *full) == base if "base_job_id" in full[0] else False
            if not same_root:
                return full[0]
    opening = opening_for_overview(manager, *base)
    if same_root:
        prior = _fields(full[0].get("overview_opening"))
        if not opening or max(_opening_quality(full[0]), _opening_quality(prior)) >= _opening_quality(opening):
            return full[0]
    if opening:
        return opening
    holders = scoped_child(manager, *base, "holders")
    return holders[0] if holders else base[0]


def pinned_opening(manager, base, digest, venue):
    """A trading pool can use only a sibling tied to its exact report family."""
    snapshot = opening_snapshot(manager, base, digest)
    if not venue or not snapshot:
        return snapshot
    from ..meme.issuance import confirmed_origin
    origin = confirmed_origin(snapshot.get("launch_flow"), base["mint"], base.get("token_profile"))
    if origin and snapshot["mint"] == base["mint"]:
        return {"origin": origin, "issuer_job_id": snapshot["ca_job_id"],
                "base_job_id": base["ca_job_id"], "base_report_sha256": digest}
    return None


def apply_opening_query(report, query, checkpoint):
    """Bind issuance separately. Never substitute sibling trades or holder balances."""
    from ..meme.issuance import confirmed_origin
    report.update(query)
    flow = report.get("launch_flow")
    if not isinstance(flow, dict):
        return
    if not query.get("opening_pool"):
        origin = confirmed_origin(flow, report.get("mint"), report.get("token_profile"))
        if origin:
            flow["origin"] = origin
        return
    prior = _fields(getattr(checkpoint, "opening_prior", None))
    origin, create = _fields(prior.get("origin")), _fields(flow.get("create"))
    if (not origin or flow.get("opening_scope") != "POOL" or flow.get("address") != query["opening_pool"]
            or origin.get("mint") != report.get("mint") or origin.get("address") == flow["address"]
            or not prior.get("issuer_job_id") or not query.get("base_job_id") or not query.get("base_report_sha256")
            or any(prior.get(k) != query[k] for k in ("base_job_id", "base_report_sha256"))
            or create.get("create_instruction_observed") is not True or type(create.get("slot")) is not int
            or type(origin.get("slot")) is not int or origin["slot"] > create["slot"]):
        return
    flow["origin"] = dict(origin, issuer_job_id=prior["issuer_job_id"],
                          relation="SAME_SLOT" if origin["slot"] == create["slot"] else "LATER_POOL")
