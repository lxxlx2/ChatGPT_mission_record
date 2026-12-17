"""Delta-only audit across two independently saved batches and one SQLite snapshot."""
from contextlib import closing
import json
import sqlite3

import pytest

from mission_agent.frank.rpc import WALLET
from scripts.audit_frank_increment import Incomplete, audit, main
from test_audit_frank_signature_pages import _change, _insert, _receipt, _row


def _capture(root, ceiling, batches, limit):
    root.mkdir()
    _receipt(root / "slot.json", "getSlot", [{"commitment": "finalized"}], ceiling)
    opts = dict(commitment="finalized", limit=limit)
    for n, rows in enumerate(batches):
        _receipt(root / f"p{n:04d}.json", "getSignaturesForAddress", [WALLET, opts], rows)
        opts["before"] = rows[-1]["signature"]


@pytest.fixture
def window(tmp_path):
    previous, current = tmp_path / "previous", tmp_path / "current"
    database = tmp_path / "ledger.sqlite"
    older = [_row(3, 31, 19), _row(2, 31, 7), _row(1, 28, 42)]
    full = [_row(9, 51, 1), _row(8, 50, 1), _row(7, 49, 32, {"InstructionError": [7, "InvalidArgument"]}),
            _row(6, 49, 15), _row(5, 49, 2), _row(4, 38, 17)] + older
    # Both ceilings race with the first signatures call. The prior capture
    # includes one transaction AFTER its ceiling. It must be counted this time.
    _capture(previous, 35, [full[5:]], 100)
    # Page breaks split an in-window slot AND the previous head slot.
    _capture(current, 50, [full[:3], full[3:7], full[7:]], 520)
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
            CREATE TABLE signatures(signature,slot,block_time,person_id,wallet,raw_hash,body);
            CREATE TABLE signature_detections(signature,slot,block_time,person_id,wallet,state);
        """)
        for row in full:
            _insert(db, row)
        db.commit()
    return dict(previous_chain=previous, chain=current, database=database, limit=520)


def _sql(window, *sql):
    with closing(sqlite3.connect(window["database"])) as db:
        for query in sql:
            db.execute(query)
        db.commit()


def _edit(path, **updates):
    obj = json.loads(path.read_text())
    obj.update(updates)
    path.write_text(json.dumps(obj))


def test_saved_delta_has_exclusive_start_and_independent_replay(window):
    original = window["database"].read_bytes()
    result = audit(**window)
    assert result["status"] == "PASS"
    assert result["rpc_rows"] == 9 and result["pages"] == 3
    assert result["at_or_before_start"] == result["overlap_verified"] == 3
    assert result["above_ceiling"] == 1
    assert result["reference"] == result["ledger"] == result["detections"] == 5
    assert result["failed_transactions"] == 1
    assert audit(**window, capture_sha256=result["capture_sha256"]) == result
    assert window["database"].read_bytes() == original
    assert not result["differences"] and WALLET not in json.dumps(result)
    # Even a semantically harmless receipt rewrite breaks the separately retained binding.
    old_page = window["previous_chain"] / "p0000.json"
    old_page.write_bytes(old_page.read_bytes() + b"\n")
    with pytest.raises(Incomplete, match="CAPTURE_HASH_MISMATCH"):
        audit(**window, capture_sha256=result["capture_sha256"])


@pytest.mark.parametrize(("page", "edit", "reason"), [
    (0, lambda p, r: p[1].update(limit=521), "PAGE_LIMIT_INVALID"),
    (1, lambda p, r: p[1].update(limit=520.0), "PAGE_LIMIT_INVALID"),
    (1, lambda p, r: p[1].update(before=r[0]["signature"]), "REQUEST_OR_CURSOR_INVALID"),
    (2, lambda p, r: p.__setitem__(0, "1" * 32), "REQUEST_OR_CURSOR_INVALID"),
    (0, lambda p, r: p[1].update(commitment="confirmed"), "REQUEST_OR_CURSOR_INVALID"),
    (0, lambda p, r: r[0].pop("err"), "SIGNATURE_ROW_INVALID"),
    (0, lambda p, r: r[0].update(confirmationStatus="processed"), "SIGNATURE_ROW_INVALID"),
    (1, lambda p, r: r[0].update(signature=p[1]["before"]), "DUPLICATE_SIGNATURE"),
    (1, lambda p, r: r[0].update(transactionIndex=32), "NON_DESCENDING_OR_INCONSISTENT_SLOT"),
    (1, lambda p, r: r[0].update(blockTime=1), "NON_DESCENDING_OR_INCONSISTENT_SLOT"),
    (2, lambda p, r: r.pop(), "BOUNDARY_SLOT_NOT_CROSSED"),
    (1, lambda p, r: r[-1].update(transactionIndex=20), "OVERLAP_MISMATCH"),
    (2, lambda p, r: r.pop(0), "OVERLAP_MISMATCH"),
    (2, lambda p, r: r[0].update(err="AccountNotFound"), "OVERLAP_MISMATCH"),
    (2, lambda p, r: r.clear(), "PAGE_LENGTH_INVALID"),
])
def test_delta_rejects_incomplete_or_inconsistent_pages(window, page, edit, reason):
    _change(window, page, edit)
    with pytest.raises(Incomplete, match=reason):
        audit(**window)


def test_restart_after_missing_tail_or_middle_never_lowers_denominator(window):
    for name, reason in (("p0002.json", "BOUNDARY_SLOT_NOT_CROSSED"), ("p0001.json", "MISSING_PAGE")):
        page = window["chain"] / name
        saved = page.read_bytes()
        page.unlink()
        with pytest.raises(Incomplete, match=reason):
            audit(**window)
        page.write_bytes(saved)
    assert audit(**window)["reference"] == 5


@pytest.mark.parametrize(("section", "file", "fields", "reason"), [
    ("previous_chain", "slot.json", {"provider": "wrong.invalid"}, "UNEXPECTED_PROVIDER"),
    ("chain", "p0000.json", {"at": 199}, "CAPTURE_TIME_INVALID"),
    ("chain", "p0001.json", {"sha256": "f" * 64}, "RESPONSE_SHA256_MISMATCH"),
])
def test_receipt_guard(window, section, file, fields, reason):
    _edit(window[section] / file, **fields)
    with pytest.raises(Incomplete, match=reason):
        audit(**window)


def test_previous_must_cross_its_own_observed_head_slot(window):
    _change(dict(chain=window["previous_chain"]), 0, lambda p, r: r.pop())
    with pytest.raises(Incomplete, match="PREVIOUS_HEAD_INCOMPLETE"):
        audit(**window)


def test_failure_identity_ledger_and_detection_independence(window):
    _sql(window, "DELETE FROM signatures WHERE rowid IN (2,4)",
         "DELETE FROM signature_detections WHERE rowid IN (2,5)",
         "UPDATE signature_detections SET state='RAW_PENDING' WHERE rowid=6")
    # The ledger also records a failure. A different failure is not a match.
    _change(window, 0, lambda p, r: r[2].update(err={"InstructionError": [6, "InvalidArgument"]}))
    result = audit(**window)
    assert result["status"] == "DIFFERENCES"
    assert result["reference"] == 5 and result["distinct_differences"] == 5
    assert result["missing_both"] == 1
    assert result["counts"] == {"detections_missing": 2, "ledger_missing": 2, "ledger_evidence": 1,
                                "detection_not_durable": 1}
    assert _row(8, 50, 1)["signature"] not in json.dumps(result)


@pytest.mark.parametrize(("sql", "issue"), [
    ("UPDATE signatures SET slot=47 WHERE rowid=2", "ledger_metadata"),
    ("UPDATE signatures SET raw_hash='corrupt' WHERE rowid=2", "ledger_evidence"),
    ("UPDATE signature_detections SET block_time=0 WHERE rowid=2", "detections_metadata"),
    ("UPDATE signature_detections SET person_id='other' WHERE rowid=3", "detections_metadata"),
    ("UPDATE signatures SET slot=45 WHERE rowid=9", "ledger_extra"),
    ("UPDATE signature_detections SET slot=45 WHERE rowid=9", "detections_extra"),
])
def test_delta_mismatched_evidence(window, sql, issue):
    _sql(window, sql)
    assert audit(**window)["counts"] == {issue: 1}


def test_cli_codes_and_redaction(window, capsys):
    args = [value for k, v in window.items() for value in ("--" + k.replace("_", "-"), str(v))]
    assert main(args) == 0
    digest = json.loads(capsys.readouterr().out)["capture_sha256"]
    _sql(window, "DELETE FROM signatures WHERE slot=49", "DELETE FROM signature_detections WHERE slot=49")
    assert main(args + ["--capture-sha256", digest]) == 1
    assert json.loads(capsys.readouterr().out)["missing_both"] == 3
    window["database"].unlink()
    assert main(args) == 2
    assert json.loads(capsys.readouterr().out) == {"status": "INCOMPLETE", "reason": "AUDIT_INPUT_UNREADABLE"}
    assert not window["database"].exists()
