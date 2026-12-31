"""Finalized token-account windows. No wallet history scan or signal writes.

The private sidecar is separate from the scanner database. A balance bridge
proves only a path between two particular originals, never global coverage.
"""
from hashlib import sha256
import json
from pathlib import Path
import re

from ..db.connection import connect, transaction
from ..frank.parser import ParsedTransaction
from ..signals.scan_health import safe_error
from ..meme.holder_ranks import valid_pubkey
from ..signals.runtime_io import parse_unique_json
from .archived_wallet_facts import PARSER_VERSION, _signature, _classify_archive, _verified_exchange, _route_proof
from .ata_backfill import PROGRAMS, TOKEN
from ..signals.classifier import USDC, USDT
from .recovered_observation import observe
from .wallet_facts import _integer, _raw, build_fact

DATABASE = "frank-history-recovery.sqlite"
TARGET = ("wallet", "account", "mint", "program_id", "decimals")
BOUNDARY = ("left", "right", "left_slot", "right_slot", "left_sha256", "right_sha256",
            "post_raw", "next_pre_raw")


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(obj):
    return sha256(encode(obj).encode()).hexdigest()


def target_of(row):
    result = {k: row[k] for k in TARGET}
    if (not all(valid_pubkey(result[k]) for k in TARGET[:3])
            or result["program_id"] not in PROGRAMS
            or result["decimals"] is not None and _integer(result["decimals"], high=255) is None):
        raise ValueError("INVALID_ACCOUNT_SCOPE")
    return result


def bounds(gap):
    request = {**target_of(gap), **{k: gap[k] for k in BOUNDARY}}
    if (request["decimals"] is None or gap["left"] == gap["right"]
            or not all(_signature(gap[k]) for k in ("left", "right"))
            or not all(_integer(gap[k], low=1) for k in ("left_slot", "right_slot"))
            or gap["left_slot"] > gap["right_slot"]
            or not all(re.fullmatch("[0-9a-f]{64}", gap[k]) for k in ("left_sha256", "right_sha256"))
            or not all(isinstance(gap[k], str) and _raw(gap[k]) for k in ("post_raw", "next_pre_raw"))):
        raise ValueError("INVALID_WINDOW_BOUNDS")
    if gap["left_slot"] == gap["right_slot"]:
        left, right = (_integer(gap.get(k)) for k in ("left_index", "right_index"))
        if left is None or right is None or left >= right:
            raise ValueError("UNORDERED_RECOVERY_WINDOW")
        request.update(left_index=left, right_index=right)
    return request


def reference(row):
    if (not _signature(row["signature"]) or not _integer(row["slot"], low=1)
            or row.get("confirmationStatus") != "finalized"
            or row["blockTime"] is not None and not _integer(row["blockTime"], low=1)
            or row["err"] is not None and not (isinstance(row["err"], (str, dict)) and row["err"])
            or row.get("transactionIndex") is not None and _integer(row["transactionIndex"]) is None):
        raise ValueError("INVALID_FINALIZED_REFERENCE")
    return {k: row[k] for k in ("signature", "slot", "blockTime", "err", "transactionIndex") if k in row}


def reconcile_empty(scope):
    return all(p["raw"] == scope["post_raw"] for p in scope.get("checkpoints", ()))


def reconcile(gap, rows):
    """Replay from both endpoints, including any independent interior snapshots."""
    value = gap["post_raw"]
    checks = sorted(gap.get("checkpoints", ()), key=lambda point: point["slot"], reverse=True)
    matched = True
    previous = None
    for row in rows:  # oldest first, from reverse RPC order
        if row["status"] == "FAILED":
            if any(row.get(k) not in (None, value) for k in ("pre", "post")):
                return False
            continue
        slot, index = row["slot"], row.get("transactionIndex")
        if previous and slot == previous[0]:
            if index is None or previous[1] is None or index <= previous[1]:
                return False
        if previous and slot < previous[0]:
            return False
        previous = slot, index
        while checks and checks[-1]["slot"] < slot:
            matched &= checks.pop()["raw"] == value
        inside = gap["left_slot"] < slot < gap["right_slot"]
        if slot == gap["left_slot"] == gap["right_slot"]:
            inside = (_integer(index) is not None and _integer(gap.get("left_index")) is not None
                      and _integer(gap.get("right_index")) is not None
                      and gap["left_index"] < index < gap["right_index"])
        if (row["status"] != "VERIFIED" or row["pre"] != value or row["post"] is None
                or row["decimals"] != gap["decimals"] or row["closed"] is not False or not inside):
            return False
        value = row["post"]
    return (matched and bool(rows) and all(point["raw"] == value for point in checks)
            and value == gap["next_pre_raw"])


def original(db, signature):
    row = db.execute("SELECT body, digest FROM originals WHERE sig=?", (signature,)).fetchone()
    if row is None:
        return None
    if sha256(row[0]).hexdigest() != row[1]:
        raise ValueError("RECOVERY_DIGEST_MISMATCH")
    return parse_unique_json(row[0], reject_nonfinite=True)


def _quote_verified(original, ref, target, quote):
    if quote["mint"] not in (USDC, USDT):
        # The wallet parser also validates native SOL / transient WSOL legs.
        return True
    if quote["decimals"] != 6:
        return False
    indices = {i for i, phases in original.snapshots.items()
               for rows in phases.values() for row in rows
               if row.get("mint") == quote["mint"] and row.get("owner") == target["wallet"]}
    if len(indices) != 1:
        return False
    account = original.names[indices.pop()]
    proof = observe(original, ref, dict(wallet=target["wallet"], account=account, mint=quote["mint"],
                                  program_id=TOKEN, decimals=6))
    return (proof["change_raw"] == quote["raw_delta"]
            and proof["classification"] == ("TRANSFER_OUT" if int(quote["raw_delta"]) < 0 else "TRANSFER_IN"))


def project(tx, ref, target):
    original = ParsedTransaction(tx)
    item = observe(original, ref, target)
    idx = ref.get("transactionIndex")
    if idx is not None and "transactionIndex" in tx and _integer(tx["transactionIndex"]) != idx:
        raise ValueError("RECOVERY_ORDER_MISMATCH")
    if idx is None and tx.get("transactionIndex") is not None:
        idx = _integer(tx["transactionIndex"])
        if idx is None:
            raise ValueError("INVALID_TRANSACTION_ORDER")
    item.update(transactionIndex=idx, raw_sha256=original.sha256, economic_exchange=None)
    wallet = target["wallet"]
    if (not item["change_raw"] or item["change_raw"] == "0" or not any(
            k["pubkey"] == wallet and k.get("signer") is True for k in original.keys)):
        return item
    # Transfer proof and payment proof are distinct. Bind the existing
    # wallet-boundary swap parser to the same bytes, signature and quantity.
    replay = _classify_archive(ref["signature"], original, wallet)
    evidence = replay.get("evidence")
    if not isinstance(evidence, dict):
        return item
    indexed = dict(wallet=wallet, sig=ref["signature"], at=ref["blockTime"], slot=ref["slot"],
                   raw_sha256=item["raw_sha256"], parser_version=PARSER_VERSION)
    fact = build_fact(indexed, evidence, [])
    if fact["coverage"]["normalized_evidence"] != "BOUND":
        return item
    swap = _verified_exchange(replay, fact, original=original)
    delta = int(item["change_raw"])
    try:
        paid = swap and _quote_verified(original, ref, target, swap["quotes"][0])
    except (ValueError, TypeError, KeyError, IndexError):
        paid = False
    # The wallet may both receive quote tokens and pay a separate fee.
    # Only a fully reconciled route can override a failed one-way transfer test.
    if swap and not paid:
        proof = swap.get("route_amounts") or _route_proof(original, replay, fact)
        if proof:
            swap["route_amounts"] = proof
            paid = True
    if (paid and item["classification"] == ("TRANSFER_IN" if delta > 0 else "TRANSFER_OUT")
            and swap["mint"] == target["mint"] and swap["token_decimals"] == item["decimals"]
            and swap["side"] == ("BUY" if delta > 0 else "SELL") and int(swap["token_amount_raw"]) == abs(delta)):
        item.update(classification=swap["side"], economic_exchange=swap)
        if delta > 0:
            item["cost_raw"] = str(-int(swap["quotes"][0]["raw_delta"]))
    return item


def observations(db, job, target):
    result = []
    for sig, raw in db.execute("SELECT sig, ref FROM members WHERE job=? ORDER BY rowid DESC", (job,)):
        tx = original(db, sig)
        if tx is None:
            return None
        ref = json.loads(raw)
        if sig != ref["signature"]:
            raise ValueError("RECOVERY_MEMBER_MISMATCH")
        result.append(project(tx, ref, target))
    return result


def _verify_pages(db, key, scope, *, terminal=False):
    cursor = scope["right"]
    references = []
    for before, raw, digest in db.execute("SELECT cursor,body,digest FROM pages WHERE job=? ORDER BY rowid", (key,)):
        if before != cursor or sha256(raw.encode()).hexdigest() != digest:
            raise ValueError("INVALID_RECOVERY_PAGE")
        page = json.loads(raw)
        if cursor is None or not isinstance(page, list):
            raise ValueError("INVALID_RECOVERY_PAGE_ORDER")
        references.extend(reference(item) for item in page)
        cursor = page[-1]["signature"] if page else None
    members = [json.loads(row[0]) for row in db.execute("SELECT ref FROM members WHERE job=? ORDER BY rowid", (key,))]
    if terminal and cursor is not None:
        raise ValueError("UNFINISHED_RECOVERY_INDEX")
    if encode(references) != encode(members):
        raise ValueError("RECOVERY_INDEX_MISMATCH")


def match(db, gap):
    """Repeat validation against *this* snapshot, not a cached status bit."""
    key = sha(bounds(gap))
    state = db.execute("SELECT state,scope FROM jobs WHERE id=?", (key,)).fetchone()
    if not state or state[0] != "BRIDGED":
        return None
    scope = json.loads(state[1])
    # Older balance-only jobs were not required to exhaust a signature
    # window. Never promote one to an equal-balance audit.
    exhaustive = scope.get("index_until_end") is True
    if not exhaustive and gap.get("status") == "CHECK_SIGNATURES":
        return None
    _verify_pages(db, key, gap, terminal=exhaustive)
    rows = observations(db, key, target_of(gap))
    if rows and reconcile(gap, rows):
        return {**bounds(gap), "observations": rows, "status": "BRIDGED", "full_chain_verified": False}
    return None


def recovery_error(exc):
    if isinstance(exc, InterruptedError):
        return "INTERRUPTED"
    # Provider messages may contain credentials. Expose only stable, known reasons.
    if isinstance(exc, ValueError) and str(exc) in {
        "HISTORY_LEDGER_REPLACED", "UNSAFE_RECOVERY_PATH", "UNSAFE_REPAIR_DIRECTORY",
        "ORIGINAL_NOT_BOUND", "REPLAY_FAILED", "REFERENCE_CHANGED", "WITNESS_REQUIRED",
        "WITNESS_INTEGRITY_FAILURE", "INDEX_SOURCE_DISAGREEMENT", "HISTORY_WINDOW_MISMATCH",
        "TRANSACTION_SOURCE_DISAGREEMENT", "INVALID_RECOVERY_REFERENCE", "INVALID_RECOVERY_SIGNATURE",
    }:
        return str(exc)
    if isinstance(exc, (ValueError, TypeError, KeyError, IndexError, AttributeError)):
        return type(exc).__name__ + ":INVALID_EVIDENCE"
    return safe_error(exc)


class RecoveryStore:
    def __init__(self, root):
        path = Path(root) / DATABASE
        if path.is_symlink():
            raise ValueError("UNSAFE_RECOVERY_PATH")
        self.db = connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, scope TEXT, cursor TEXT,
            state TEXT, failures INTEGER DEFAULT 0, due INTEGER DEFAULT 0, reason TEXT, result TEXT);
        CREATE INDEX IF NOT EXISTS schedule ON jobs(state,due);
        CREATE TABLE IF NOT EXISTS pages(job TEXT, cursor TEXT, source TEXT, body TEXT, digest TEXT,
            PRIMARY KEY(job,cursor));
        CREATE TABLE IF NOT EXISTS members(job TEXT,sig TEXT,ref TEXT,PRIMARY KEY(job,sig));
        CREATE TABLE IF NOT EXISTS attempts(job TEXT,sig TEXT,due INTEGER,PRIMARY KEY(job,sig));
        CREATE TABLE IF NOT EXISTS originals(sig TEXT PRIMARY KEY,body BLOB,digest TEXT,source TEXT);
        CREATE TABLE IF NOT EXISTS required_witness(job TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS seen_members(job TEXT,sig TEXT,PRIMARY KEY(job,sig));
        """)

    def require_witness(self, key, rpc):
        from .history_witness import CheckedHistory

        if isinstance(rpc, CheckedHistory):
            if rpc.db is not self.db:
                raise ValueError("WRONG_WITNESS_DATABASE")
            with transaction(self.db):
                self.db.execute("INSERT OR IGNORE INTO required_witness VALUES(?)", (key,))
            return True
        if self.db.execute("SELECT 1 FROM required_witness WHERE job=?", (key,)).fetchone():
            raise ValueError("WITNESS_REQUIRED")
        return False

    def enqueue(self, gap):
        request = bounds(gap)
        key = sha(request)
        request["checkpoints"] = gap.get("checkpoints", [])
        request["index_until_end"] = True
        with transaction(self.db):
            self.db.execute("INSERT OR IGNORE INTO jobs(id,scope,cursor,state) VALUES(?,?,?,'PAGE')",
                            (key, encode(request), request["right"]))
        return key

    def missing(self, target, row, *, page_sha256):
        """Import an individual finalized signature from a saved account index."""
        if not re.fullmatch("[0-9a-f]{64}", page_sha256):
            raise ValueError("INVALID_INDEX_DIGEST")
        request = dict(target_of(target), page_sha256=page_sha256)
        ref = reference(row)
        key = sha([request, ref])
        with transaction(self.db):
            self.db.execute("INSERT OR IGNORE INTO jobs(id,scope,state) VALUES(?,?,'BODY')",
                            (key, encode(request)))
            self.db.execute("INSERT OR IGNORE INTO members VALUES(?,?,?)", (key, ref["signature"], encode(ref)))
        return key

    def import_index(self, raw, target, known, *, page_sha256):
        """Difference a saved finalized account page against available originals."""
        if sha256(raw).hexdigest() != page_sha256:
            raise ValueError("ACCOUNT_PAGE_DIGEST_MISMATCH")
        page = parse_unique_json(raw, reject_nonfinite=True)
        account, = [r for r in page["accounts"] if r["ata"] == target["account"]]
        query = account["query"]
        if (account["mint"] != target["mint"] or account["verified_canonical_pda_program"] != target["program_id"]
                or query["network"] != "solana-mainnet" or query["commitment"] != "finalized"
                or query["method"] != "getSignaturesForAddress"
                or account["finalized_signature_count"] != len(account["signatures"])):
            raise ValueError("INVALID_ACCOUNT_PAGE")
        refs = [dict(signature=r["signature"], slot=r["slot"], err=r["err"],
                     blockTime=r["block_time_unix"], confirmationStatus="finalized") for r in account["signatures"]]
        if len({reference(r)["signature"] for r in refs}) != len(refs):
            raise ValueError("DUPLICATE_ACCOUNT_SIGNATURE")
        return [self.missing(target, r, page_sha256=page_sha256) for r in refs if r["signature"] not in known]

    def _reset_pages(self, key):
        # Delayed responses may add signatures, never silently erase ones
        # we already saw before a retry or source upgrade.
        self.db.execute("INSERT OR IGNORE INTO seen_members SELECT job,sig FROM members WHERE job=?", (key,))
        self.db.execute("DELETE FROM members WHERE job=?", (key,))
        self.db.execute("DELETE FROM pages WHERE job=?", (key,))

    def _page(self, job, scope, rpc, source, size):
        key, cursor = job["id"], job["cursor"]
        if sha(bounds(scope)) != key or not _signature(cursor) or cursor == scope["left"]:
            raise ValueError("UNBOUND_RECOVERY_CURSOR")
        page = rpc.call("getSignaturesForAddress", [scope["account"], {
            "before": cursor, "until": scope["left"], "limit": size, "commitment": "finalized"}])
        if not isinstance(page, list) or len(page) > size:
            raise ValueError("INVALID_SIGNATURE_PAGE")
        last = self.db.execute("SELECT ref FROM members WHERE job=? ORDER BY rowid DESC LIMIT 1", (key,)).fetchone()
        top = json.loads(last[0])["slot"] if last else scope["right_slot"]
        with transaction(self.db):
            for row in page:
                ref = reference(row)
                sig = ref["signature"]
                if (sig in (scope["left"], scope["right"]) or not scope["left_slot"] <= ref["slot"] <= top
                        or self.db.execute("SELECT 1 FROM members WHERE job=? AND sig=?", (key, sig)).fetchone()):
                    raise ValueError("INVALID_HISTORY_WINDOW")
                self.db.execute("INSERT INTO members VALUES(?,?,?)", (key, sig, encode(ref)))
                top = ref["slot"]
            self.db.execute("INSERT INTO pages VALUES(?,?,?,?,?)", (key, cursor, source, encode(page), sha(page)))
            # Provider limits differ. Even a one-row suffix may balance to
            # zero, so a matching balance is never a pagination stop rule.
            state = "PAGE" if page else "BODY"
            if (not page and last is None and scope["post_raw"] == scope["next_pre_raw"]
                    and reconcile_empty(scope)):
                state = "EMPTY_RECHECKED" if scope.get("empty_recheck") else "EMPTY_INDEX"
            if not page and self.db.execute("""SELECT 1 FROM seen_members s WHERE s.job=? AND NOT EXISTS
                    (SELECT 1 FROM members m WHERE m.job=s.job AND m.sig=s.sig) LIMIT 1""", (key,)).fetchone():
                state = "UNRESOLVED"
            self.db.execute("UPDATE jobs SET cursor=?,state=?,reason=NULL,failures=0 WHERE id=?",
                            (page[-1]["signature"] if page else None, state, key))

    def _body(self, job, scope, rpc, source, now):
        key = job["id"]
        if "left" in scope:
            if key != sha(bounds(scope)):
                raise ValueError("INVALID_HISTORY_WINDOW")
            if job["cursor"]:
                with transaction(self.db):
                    self.db.execute("UPDATE jobs SET state='PAGE' WHERE id=?", (key,))
                return
            _verify_pages(self.db, key, scope, terminal=True)
        paired = source == "dual-rpc"
        pending = self.db.execute("""SELECT m.sig, m.ref, o.source FROM members m LEFT JOIN originals o ON o.sig=m.sig
                                   LEFT JOIN attempts a ON a.job=m.job AND a.sig=m.sig
                                   WHERE m.job=? AND (o.sig IS NULL OR (? AND o.source!='dual-rpc'))
                                   AND (a.due IS NULL OR a.due<=?)
                                   ORDER BY m.rowid LIMIT 1""", (key, paired, now)).fetchone()
        if pending:
            sig = pending["sig"]
            ref = json.loads(pending["ref"])
            if (not _signature(sig) or ref["signature"] != sig
                    or "left" not in scope and sha([scope,ref]) != key):
                raise ValueError("INVALID_RECOVERY_REFERENCE")
            params = [sig, {"encoding":"jsonParsed", "maxSupportedTransactionVersion":1,
                            "commitment":"finalized"}]
            tx = (rpc.check_original(params, original(self.db, sig), pending["source"]) if paired
                  else rpc.call("getTransaction", params))
            if tx is None:
                # A lagging archive may return null on a single signature.
                # Keep processing the other originals, without closing the gap.
                with transaction(self.db):
                    self.db.execute("INSERT OR REPLACE INTO attempts VALUES(?,?,?)", (key,sig,now+120))
                return
            try:
                project(tx, ref, target_of(scope))
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                if paired:
                    rpc.reject("getTransaction", params)
                raise
            with transaction(self.db):
                if pending["source"] is None:
                    self.db.execute("INSERT INTO originals VALUES(?,?,?,?)", (sig, encode(tx).encode(), sha(tx), source))
                else:
                    self.db.execute("UPDATE originals SET source=? WHERE sig=? AND digest=?", (source, sig, sha(tx)))
                self.db.execute("UPDATE jobs SET failures=0,reason=NULL WHERE id=?", (key,))
        if self.db.execute("""SELECT 1 FROM members m LEFT JOIN originals o ON o.sig=m.sig
                               WHERE job=? AND (o.sig IS NULL OR (? AND o.source!='dual-rpc')) LIMIT 1""", (key, paired)).fetchone():
            return
        rows = observations(self.db, key, target_of(scope))
        if "left" not in scope:
            state = "ORIGINAL_VERIFIED"
        elif reconcile(scope, rows):
            state = "BRIDGED"
        else:
            state = "UNRESOLVED"
        with transaction(self.db):
            self.db.execute("UPDATE jobs SET state=?,result=?,reason=NULL WHERE id=?", (state, encode(rows), key))

    def tick(self, rpc, now, *, source="solana-public", page_size=1000):
        """At most one logical read per turn. The transport can compare two providers."""
        if not re.fullmatch("[a-z0-9-]{1,40}", source) or not _integer(page_size, low=1, high=1000):
            raise ValueError("INVALID_HISTORY_SOURCE")
        # Empty/truncated archival indexes can catch up later. Rebuild that
        # bounded list after backoff, retaining all verified originals.
        with transaction(self.db):
            stale = self.db.execute("""SELECT id,scope,state FROM jobs WHERE
                                       (state='UNRESOLVED' OR (state='EMPTY_INDEX' AND reason='EMPTY_RECHECK'))
                                       AND due<=? ORDER BY due LIMIT 1""", (now,)).fetchone()
            if stale:
                self._reset_pages(stale["id"])
                retry = json.loads(stale["scope"])
                if stale["state"] == "EMPTY_INDEX":
                    retry["empty_recheck"] = True
                self.db.execute("UPDATE jobs SET cursor=?,scope=?,state='PAGE',result=NULL,reason=NULL WHERE id=?",
                                (retry["right"], encode(retry), stale["id"]))
        job = self.db.execute("""SELECT * FROM jobs WHERE state IN ('PAGE','BODY') AND due<=?
                                 ORDER BY due,rowid LIMIT 1""", (now,)).fetchone()
        if not job:
            return None
        key = job["id"]
        scope = json.loads(job["scope"])
        try:
            if self.require_witness(key, rpc):
                source = "dual-rpc"
                # A partially single-source index must be witnessed from the
                # same upper bound, even if the next task is already a body.
                if self.db.execute("SELECT 1 FROM pages WHERE job=? AND source!=? LIMIT 1", (key, source)).fetchone():
                    with transaction(self.db):
                        self._reset_pages(key)
                        self.db.execute("UPDATE jobs SET state='PAGE',cursor=? WHERE id=?", (scope["right"], key))
                    job = self.db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone()
            elif source == "dual-rpc":
                raise ValueError("WITNESS_REQUIRED")
            if job["state"] == "PAGE":
                self._page(job, scope, rpc, source, page_size)
            else:
                self._body(job, scope, rpc, source, now)
        except (ValueError, RuntimeError, TypeError, KeyError, OSError, IndexError, AttributeError) as exc:
            with transaction(self.db):
                self.db.execute("""UPDATE jobs SET reason=?,failures=failures+1,due=? WHERE id=?""",
                                (job["state"] + ":" + recovery_error(exc),
                                 now + min(3600, 60 * 2**min(job["failures"], 6)), key))
        else:
            with transaction(self.db):
                self.db.execute("""UPDATE jobs SET
                    due=? + CASE WHEN state IN ('UNRESOLVED','EMPTY_INDEX') THEN 3600 ELSE 0 END,
                    reason=CASE WHEN state='EMPTY_INDEX' THEN 'EMPTY_RECHECK' ELSE reason END
                    WHERE id=?""", (now, key))
        return key


def freeze_windows(folder, frozen, history):
    """Join only exact windows to a newly created immutable snapshot."""
    from .wallet_activity import connect

    path = folder / DATABASE
    pending, restored = [], []
    db = connect(path) if path.exists() else None
    try:
        if db is not None:
            db.execute("BEGIN")
        available = {r[0] for r in db.execute("SELECT id FROM jobs WHERE state='BRIDGED'")} if db else set()
        for gap in history.gaps(include_flat=bool(available)):
            flat = gap["status"] == "CHECK_SIGNATURES"
            if flat and sha(bounds(gap)) not in available:
                continue
            verified = match(db, gap) if available else None
            if verified:
                # An already indexed failed or no-op signature can sit between
                # two anchors. It contributes no movement and must not suppress
                # the other missing trades or be counted again as a new body.
                existing = {row["signature"] for row in verified["observations"] if frozen.execute(
                    "SELECT 1 FROM signatures WHERE signature=? AND wallet=?",
                    (row["signature"], gap["wallet"])).fetchone()}
                if any(o["signature"] in existing and o["change_raw"] not in (None, "0")
                       for o in verified["observations"]):
                    verified = None
                elif len(existing) < len(verified["observations"]):
                    verified["already_indexed"] = sorted(existing)
                    verified["signature_only"] = flat
                    restored.append(verified)
            if not verified and not flat:
                pending.append(gap)
    finally:
        if db is not None:
            db.close()
    frozen.execute("CREATE TABLE frank_manifest_gaps(wallet TEXT, sig TEXT, body TEXT)")
    frozen.executemany("INSERT INTO frank_manifest_gaps VALUES(?,?,?)",
                       ((g["wallet"],g["right"],encode(g)) for g in pending))
    frozen.execute("CREATE INDEX frank_gap_endpoint ON frank_manifest_gaps(wallet, sig)")
    if not restored:
        return None
    frozen.execute("CREATE TABLE frank_manifest_recovery(wallet TEXT, sig TEXT, body TEXT)")
    frozen.executemany("INSERT INTO frank_manifest_recovery VALUES(?,?,?)",
                       ((g["wallet"],g["right"],encode(g)) for g in restored))
    frozen.execute("CREATE INDEX frank_recovery_endpoint ON frank_manifest_recovery(wallet, sig)")
    events = {row["signature"]:row for g in restored for row in g["observations"]
              if row["signature"] not in g["already_indexed"]}
    flat = sum(g["signature_only"] for g in restored)
    return dict(bridged=len(restored)-flat, signature_windows=flat, remaining=len(pending), body_count=len(events),
                signed_sells=sum(e["classification"]=="SELL" for e in events.values()),
                signed_buys=sum(e["classification"]=="BUY" for e in events.values()),
                windows_sha256=sha(restored), full_chain_verified=False)


def attach_windows(db, rows):
    for row in rows:
        windows = db.execute("SELECT body FROM frank_manifest_recovery WHERE wallet=? AND sig=?",
                             (row["wallet"],row["sig"]))
        row["recovered_windows"] = [json.loads(item[0]) for item in windows]
