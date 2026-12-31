"""Compare finalized account history independently of the scanner's event tables."""
from hashlib import sha256
import zlib

from ..db.connection import transaction
from ..signals.runtime_io import parse_unique_json
from .history_recovery import encode, reference, sha


class HistoryDisagreement(ValueError):
    pass


def agree(method, primary, witness):
    """Return only a shared prefix. The next cursor is the last shared signature."""
    if method == "getSignaturesForAddress":
        if not isinstance(primary, list) or not isinstance(witness, list) or bool(primary) != bool(witness):
            raise HistoryDisagreement("INDEX_SOURCE_DISAGREEMENT")
        common = []
        for left, right in zip(primary, witness):
            a, b = reference(left), reference(right)
            i, j = a.pop("transactionIndex", None), b.pop("transactionIndex", None)
            if encode(a) != encode(b) or (i is not None and j is not None and i != j):
                raise HistoryDisagreement("INDEX_SOURCE_DISAGREEMENT")
            # One provider alone cannot establish same-slot order.
            row = dict(left)
            if i is None or j is None:
                row.pop("transactionIndex", None)
            common.append(row)
        return common
    if method != "getTransaction" or not isinstance(primary, dict) or not isinstance(witness, dict):
        raise ValueError("INVALID_HISTORY_REPLY")
    if encode(primary) == encode(witness):
        return primary
    # Some archival nodes cut logMessages at an explicit marker. An
    # instruction, status, fee, signature or balance difference is never ignored.
    def split(tx):
        meta = dict(tx["meta"])
        return meta.pop("logMessages", None), {**tx, "meta": meta}
    first, a = split(primary)
    second, b = split(witness)
    if isinstance(first, list) and isinstance(second, list) and encode(a) == encode(b):
        for short, long in ((first, second), (second, first)):
            if short and len(short) <= len(long) and short[-1] == "Log truncated" and short[:-1] == long[:len(short)-1]:
                return primary
    raise HistoryDisagreement("TRANSACTION_SOURCE_DISAGREEMENT")


class CheckedHistory:
    """Persist each successful side before calling the other endpoint.

    Store the endpoint roles, public request parameters and response bodies
    in the private repair database. Never retain a URL or credential.
    """
    def __init__(self, db, public, independent, now):
        self.db, self.sources, self.now = db, (public, independent), now
        db.executescript("""
            CREATE TABLE IF NOT EXISTS witness_reads(
                request TEXT, side INTEGER, digest TEXT, body BLOB, observed INTEGER,
                PRIMARY KEY(request, side));
            CREATE TABLE IF NOT EXISTS witness_checks(
                request TEXT PRIMARY KEY, method TEXT, status TEXT, result_digest TEXT, checked INTEGER);
            CREATE TABLE IF NOT EXISTS witness_tails(
                boundary TEXT PRIMARY KEY, body TEXT, digest TEXT);
        """)

    def _expect(self, params, rows, *, remember=False):
        # Bind a longer page's excess to the next cursor. It may take many
        # short pages to exhaust that suffix, including across a restart.
        account, opts = params
        key = encode([account, opts["until"], opts["before"]])
        old = self.db.execute("SELECT body,digest FROM witness_tails WHERE boundary=?", (key,)).fetchone()
        if old:
            previous = parse_unique_json(old[0], reject_nonfinite=True, require_dict=False)
            if sha(previous) != old[1]:
                raise ValueError("WITNESS_INTEGRITY_FAILURE")
            agree("getSignaturesForAddress", previous, rows)
            if len(previous) >= len(rows):
                return previous
        if rows and remember:
            self.db.execute("INSERT OR REPLACE INTO witness_tails VALUES(?,?,?)",
                            (key, encode(rows), sha(rows)))
        return rows

    def _continuation(self, params, a, b, shared):
        account, opts = params
        with transaction(self.db):
            longer = self._expect(params, a if len(a) >= len(b) else b)
            if len(shared) < len(longer):
                after = dict(opts, before=shared[-1]["signature"])
                self._expect([account, after], longer[len(shared):], remember=True)
                return "PREFIX"
            return "MATCHED"

    def reject(self, method, params):
        # Agreement on the wrong original (e.g. slot) must not poison retries.
        with transaction(self.db):
            self.db.execute("UPDATE witness_checks SET status='CONFLICT',result_digest=NULL WHERE request=?",
                            (encode([method, params]),))

    def check_original(self, params, saved, source):
        request = encode(["getTransaction", params])
        if saved is not None and source == "solana-public":
            raw = encode(saved).encode()
            with transaction(self.db):
                self.db.execute("INSERT OR IGNORE INTO witness_reads VALUES(?,?,?,?,?)",
                                (request, 0, sha256(raw).hexdigest(), zlib.compress(raw), self.now))
        result = self.call("getTransaction", params)
        if result is not None and saved is not None:
            try:
                return agree("getTransaction", saved, result)
            except HistoryDisagreement:
                self.reject("getTransaction", params)
                raise
        return result

    def _read(self, request, side, method, params):
        saved = self.db.execute("SELECT digest,body FROM witness_reads WHERE request=? AND side=?",
                                (request, side)).fetchone()
        if saved:
            raw = zlib.decompress(saved[1])
            if sha256(raw).hexdigest() != saved[0]:
                raise ValueError("WITNESS_INTEGRITY_FAILURE")
            return parse_unique_json(raw, reject_nonfinite=True, require_dict=method == "getTransaction")
        result = self.sources[side].call(method, params)
        if result is None:
            return None
        if method == "getSignaturesForAddress":
            if not isinstance(result, list) or len(result) > params[1]["limit"]:
                raise ValueError("INVALID_SIGNATURE_PAGE")
            identities = [reference(r)["signature"] for r in result]
            if (len(set(identities)) != len(identities)
                    or set(identities) & {params[1]["before"], params[1]["until"]}
                    or any(a["slot"] < b["slot"] for a, b in zip(result, result[1:]))):
                raise ValueError("INVALID_SIGNATURE_PAGE")
        elif not isinstance(result, dict) or result["transaction"]["signatures"][0] != params[0]:
            raise ValueError("INVALID_TRANSACTION_BODY")
        raw = encode(result).encode()
        with transaction(self.db):
            self.db.execute("INSERT INTO witness_reads VALUES(?,?,?,?,?)",
                            (request, side, sha256(raw).hexdigest(), zlib.compress(raw), self.now))
        return result

    def call(self, method, params):
        if method not in ("getSignaturesForAddress", "getTransaction"):
            raise ValueError("UNSUPPORTED_HISTORY_READ")
        request = encode([method, params])
        old = self.db.execute("SELECT status FROM witness_checks WHERE request=?", (request,)).fetchone()
        if old and old[0] == "CONFLICT":
            # A delayed index can be repaired on the job's next backoff turn.
            with transaction(self.db):
                self.db.execute("DELETE FROM witness_reads WHERE request=?", (request,))
                self.db.execute("DELETE FROM witness_checks WHERE request=?", (request,))
        a = self._read(request, 0, method, params)
        b = self._read(request, 1, method, params)
        if a is None or b is None:
            return None
        try:
            result = agree(method, a, b)
            status = (self._continuation(params, a, b, result)
                      if method == "getSignaturesForAddress" else "MATCHED")
        except HistoryDisagreement:
            with transaction(self.db):
                self.db.execute("INSERT OR REPLACE INTO witness_checks VALUES(?,?,?,?,?)",
                                (request, method, "CONFLICT", None, self.now))
            raise
        with transaction(self.db):
            self.db.execute("INSERT OR REPLACE INTO witness_checks VALUES(?,?,?,?,?)",
                            (request, method, status, sha(result), self.now))
            # A retry of an unresolved window must be allowed to see a
            # delayed signature. The accepted index lives in pages/members.
            if method == "getSignaturesForAddress":
                self.db.execute("DELETE FROM witness_reads WHERE request=?", (request,))
        return result
