"""The expected signatures come from the RPC capture, never the ledger."""
import hashlib
import json
import sqlite3
from contextlib import closing
from urllib.parse import urlsplit

import pytest

from mission_agent.frank.rpc import RPC, WALLET
from scripts.audit_frank_signature_pages import Incomplete, audit, main


def _row(i, slot, index, error=None):
    return dict(signature="1" * 63 + str(i), slot=slot, transactionIndex=index, blockTime=100 + slot,
                confirmationStatus="finalized", err=error)


def _dump(path, doc):
    path.write_text(json.dumps(doc))


def _receipt(path, method, params, result):
    raw = json.dumps(dict(jsonrpc="2.0", id=1, result=result))
    _dump(path, dict(at=200, provider=urlsplit(RPC).hostname, response=raw,
                     sha256=hashlib.sha256(raw.encode()).hexdigest(),
                     request=json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params))))


def _cursor(row):
    return dict(signature=row["signature"], slot=row["slot"], block_time=row["blockTime"])


def _insert(db, row, *, imported=False):
    values = dict(_cursor(row), person_id="frank", wallet=WALLET)
    ev = dict(values, tx_err=row["err"], raw_transaction_sha256="a" * 64)
    db.execute("INSERT INTO signatures VALUES(?,?,?,?,?,?,?)",
               (*values.values(), "a" * 64, json.dumps(dict(values, evidence=ev))))
    if not imported:
        db.execute("INSERT INTO signature_detections VALUES(?,?,?,?,?,?)",
                   (*values.values(), "CLASSIFIED_DURABLE"))


@pytest.fixture
def sample(tmp_path):
    chain = tmp_path / "chain"
    chain.mkdir()
    dbpath = tmp_path / "ledger.db"
    rows = [_row(7, 15, 5), _row(6, 14, 9, {"InstructionError": [1, "x"]}),
            _row(5, 14, 7), _row(4, 11, 7), _row(3, 11, 5), _row(2, 11, 4), _row(1, 10, 2)]
    _receipt(chain / "slot.json", "getSlot", [{"commitment": "finalized"}], 15)
    opts = dict(commitment="finalized", limit=1000)
    # Both a page break in a slot and a boundary in the middle of a slot.
    for i, batch in enumerate((rows[:2], rows[2:5], rows[5:])):
        _receipt(chain / f"p{i:04d}.json", "getSignaturesForAddress", [WALLET, opts], batch)
        opts["before"] = batch[-1]["signature"]
    initial, bootstrap = tmp_path / "initial.json", tmp_path / "bootstrap.json"
    _dump(initial, dict(cursor=_cursor(rows[4])))
    _dump(bootstrap, dict(imported=1, cursor=_cursor(rows[3]), integrity="ok", mode="SHADOW_DELIVERY_DISABLED"))
    with closing(sqlite3.connect(dbpath)) as db:
        db.executescript("""
            CREATE TABLE signatures(signature,slot,block_time,person_id,wallet,raw_hash,body);
            CREATE TABLE signature_detections(signature,slot,block_time,person_id,wallet,state);
        """)
        for row in rows[:3]:
            _insert(db, row)
        _insert(db, rows[3], imported=True)
        _insert(db, rows[5])  # same slot as initial but earlier
        _insert(db, _row(8, 16, 8))  # indexed after the frozen ceiling
        db.commit()
    return dict(chain=chain, initial_boundary=initial, bootstrap=bootstrap, database=dbpath)


def _change(sample, n, edit):
    path = sample["chain"] / f"p{n:04d}.json"
    item = json.loads(path.read_text())
    request, rows = json.loads(item["request"]), json.loads(item["response"])["result"]
    edit(request["params"], rows)
    _receipt(path, request["method"], request["params"], rows)


def test_immutable_window_and_redacted_output(sample):
    old = sample["database"].read_bytes()
    first = audit(**sample)
    assert first["status"] == "PASS"
    assert first["reference"] == first["ledger"] == 4
    assert first["detections"] == 3 and first["bootstrap"] == 1
    assert first["pages"] == 3 and first["failed_transactions"] == 1
    assert WALLET not in json.dumps(first)
    assert audit(**sample, capture_sha256=first["capture_sha256"]) == first
    assert old == sample["database"].read_bytes()
    with pytest.raises(Incomplete, match="CAPTURE_HASH_MISMATCH"):
        audit(**sample, capture_sha256="0" * 64)


@pytest.mark.parametrize(("page", "edit", "reason"), [
    (0, lambda p, r: p[1].update(commitment="confirmed"), "REQUEST_OR_CURSOR_INVALID"),
    (0, lambda p, r: p.__setitem__(0, "1" * 32), "REQUEST_OR_CURSOR_INVALID"),
    (0, lambda p, r: p[1].update(before=r[0]["signature"]), "REQUEST_OR_CURSOR_INVALID"),
    (0, lambda p, r: r[0].update(slot=16), "ABOVE_FINALIZED_SLOT"),
    (1, lambda p, r: p[1].update(before=r[0]["signature"]), "REQUEST_OR_CURSOR_INVALID"),
    (1, lambda p, r: r[0].update(signature=p[1]["before"]), "DUPLICATE_SIGNATURE"),
    (1, lambda p, r: r[0].update(transactionIndex=9), "NON_DESCENDING"),
    (1, lambda p, r: r[0].update(blockTime=100), "INCONSISTENT_SLOT"),
    (1, lambda p, r: r[0].pop("err"), "SIGNATURE_ROW_INVALID"),
    (1, lambda p, r: r[0].pop("transactionIndex"), "SIGNATURE_ROW_INVALID"),
    (1, lambda p, r: r[0].update(confirmationStatus="confirmed"), "SIGNATURE_ROW_INVALID"),
    (2, lambda p, r: r.clear(), "PAGE_LENGTH_INVALID"),
    (2, lambda p, r: r.pop(), "BOUNDARY_SLOT_NOT_CROSSED"),
])
def test_fail_closed_page_proof(sample, page, edit, reason):
    _change(sample, page, edit)
    with pytest.raises(Incomplete, match=reason):
        audit(**sample)


@pytest.mark.parametrize(("file", "reason"), [
    ("p0001.json", "MISSING_PAGE"),
    ("p0002.json", "BOUNDARY_SLOT_NOT_CROSSED"),
    ("slot.json", "CAPTURE_FILE_MISSING"),
])
def test_lost_pages(sample, file, reason):
    (sample["chain"] / file).unlink()
    with pytest.raises(Incomplete, match=reason):
        audit(**sample)


@pytest.mark.parametrize(("key", "edit", "reason"), [
    ("initial_boundary", lambda d: d["cursor"].update(slot=10), "INITIAL_BOUNDARY_MISMATCH"),
    ("initial_boundary", lambda d: d["cursor"].update(signature="1" * 63 + "9"), "INITIAL_SIGNATURE_NOT_FOUND"),
    ("bootstrap", lambda d: d.update(imported=2), "BOOTSTRAP_CURSOR_MISMATCH"),
    ("bootstrap", lambda d: d["cursor"].update(block_time=0), "BOOTSTRAP_CURSOR_MISMATCH"),
])
def test_pinned_cursors(sample, key, edit, reason):
    path = sample[key]
    doc = json.loads(path.read_text())
    edit(doc)
    _dump(path, doc)
    with pytest.raises(Incomplete, match=reason):
        audit(**sample)


@pytest.mark.parametrize(("sql", "issue"), [
    ("DELETE FROM signatures WHERE rowid=1", "ledger_missing"),
    ("DELETE FROM signature_detections WHERE rowid=1", "detections_missing"),
    ("UPDATE signatures SET slot=14 WHERE rowid=1", "ledger_metadata"),
    ("UPDATE signatures SET block_time=999 WHERE rowid=1", "ledger_metadata"),
    ("UPDATE signatures SET raw_hash='x' WHERE rowid=1", "ledger_evidence"),
    ("UPDATE signatures SET wallet='other' WHERE rowid=1", "ledger_missing"),
    ("UPDATE signatures SET person_id='other' WHERE rowid=1", "ledger_metadata"),
    ("UPDATE signature_detections SET state='PENDING' WHERE rowid=1", "detection_not_durable"),
    ("UPDATE signature_detections SET slot=14 WHERE rowid=1", "detections_metadata"),
])
def test_local_gap_or_damage(sample, sql, issue):
    with closing(sqlite3.connect(sample["database"])) as db:
        db.execute(sql)
        db.commit()
    result = audit(**sample)
    assert result["status"] == "DIFFERENCES" and result["counts"] == {issue: 1}
    assert _row(7, 15, 5)["signature"] not in json.dumps(result)


def test_upstream_failure_and_local_extras(sample):
    _change(sample, 0, lambda p, r: r[1].update(err=None))
    with closing(sqlite3.connect(sample["database"])) as db:
        _insert(db, _row(9, 11, 8))
        db.commit()
    result = audit(**sample)
    assert result["counts"] == {"ledger_evidence": 1, "ledger_extra": 1, "detections_extra": 1}


def test_cli_and_tamper(sample, capsys):
    argv = [v for k, path in sample.items() for v in ("--" + k.replace("_", "-"), str(path))]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"
    with closing(sqlite3.connect(sample["database"])) as db:
        db.execute("DELETE FROM signatures WHERE rowid=2")
        db.commit()
    assert main(argv) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "DIFFERENCES"
    page = sample["chain"] / "p0000.json"
    doc = json.loads(page.read_text())
    doc["response"] += " "
    _dump(page, doc)
    assert main(argv) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "RESPONSE_SHA256_MISMATCH"
