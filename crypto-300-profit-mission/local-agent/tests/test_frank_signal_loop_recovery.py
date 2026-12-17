"""Run the real scanner CLI loop in isolated OS processes.

Only the clock, upstream transports and notification devices are fixtures. No
worker, scheduling decision, SQLite transaction or on-disk receipt is mocked.
"""
from contextlib import closing
from functools import partial
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest


def _events(scenario):
    from mission_agent.meme.holder_ranks import _b58
    from test_frank_scanner_service_recovery import Stream
    from test_frank_rebuild_buys import AS_OF, MINT, UNKNOWN

    feed = Stream()
    feed.rows[0].update(blockTime=AS_OF - 4000, confirmationStatus="finalized", err=None)
    visible, gaps = {"start": 1}, {}
    failed = {"InstructionError": [2, {"Custom": 123}]}

    def buy(poll, offset, mint, index, missing_until=0, error=None):
        slot = 100 + len(feed.rows)
        old = feed.trade(slot, index*1000000, 1000000, (13500, 12500, 5200)[index],
                         confirmationStatus="finalized", err=error)
        sig = _b58(slot.to_bytes(64, "big"))
        visible[sig], gaps[sig] = poll, missing_until
        feed.rows[0].update(signature=sig, blockTime=AS_OF+offset)
        raw = feed.transactions[sig] = feed.transactions.pop(old)
        raw["transaction"]["signatures"] = [sig]
        raw["blockTime"] = AS_OF + offset
        raw["meta"]["err"] = error
        for key in ("preTokenBalances", "postTokenBalances"):
            raw["meta"][key][0]["mint"] = mint

    def triple(poll, last, mint, wait=0):
        for i, delta in enumerate((-2820, -1400, 0)):
            buy(poll, last + delta, mint, i, wait if i == 2 else 0)

    if scenario == "late":
        triple(1, -1, MINT, 4)
        triple(4, 11000, UNKNOWN)
        clock = [0, 30, 210, 11001, 11031]
    elif scenario == "crash":
        triple(1, -1, MINT)
        buy(2, 21, MINT, 0, 5, failed)
        buy(2, 27, UNKNOWN, 0)
        clock = [0, 30, 34, 64, 94, 124, 154]
    else:
        buy(1, -2, UNKNOWN, 0, 5 if scenario == "failed" else 999,
            failed if scenario == "failed" else None)
        for i, at in enumerate((28, 1428, 2848)):
            buy(2+i, at, MINT, i)
        clock = [0, 30, 1430, 2850, 2880]
    return feed, visible, gaps, clock


def _run_service(root, scenario, start):
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
    poll = start
    now = 1796000000
    time.time = lambda: now  # imported clock defaults must see the same timeline
    from scripts import frank_local_signal_service as service
    from mission_agent.signals import gmail, gmail_api
    from mission_agent.signals.category_capture import capture
    from mission_agent.signals.category_evidence import COINGECKO_SOLANA
    from test_frank_auto_buy_category import Reply
    from test_frank_configured_rpc import _scanner_args
    from test_frank_gmail_delivery import Provider
    from test_frank_rebuild_buys import AS_OF
    from test_frank_scanner_service_recovery import WALLET, Ledger

    def guard(event, args):
        if event.startswith("socket.") or (event == "subprocess.Popen" and
                args[1] != ["git", "rev-parse", "--show-toplevel", "HEAD"]):
            (root/"forbidden").touch()
            raise AssertionError(event)
    sys.addaudithook(guard)

    if poll == 1:
        (root/"endpoint").write_text("https://fixture.invalid")
        (root/"endpoint").chmod(0o600)
        (root/"registry.json").write_text(json.dumps({"persons": [
            {"person_id": "frank", "enabled": True, "wallets": [{"chain": "solana", "address": WALLET}]}
        ]}))
        ledger = Ledger(root/"forward.sqlite")
        ledger.checkpoint(WALLET, "start", 100)
        ledger.db.close()

    feed, visible, gaps, clock = _events(scenario)
    now = AS_OF + clock[poll-1]

    def rpc(self, method, args):
        rows = [row for row in feed.rows if visible[row["signature"]] <= poll]
        if method == "getSlot":
            return rows[0]["slot"] + 1
        if method == "getBlockTime":
            return now
        if method == "getSignaturesForAddress":
            options = args[1]
            if "before" in options:
                rows = rows[1 + [r["signature"] for r in rows].index(options["before"]):]
            return rows[:options["limit"]]
        if method == "getTransaction":
            return feed.transaction(args[0]) if poll >= gaps[args[0]] else None
        raise AssertionError(method)

    def record(name, value):
        with (root/name).open("a") as out:
            print(poll, value, file=out)

    def category(request, timeout):
        mint = request.full_url.removeprefix(COINGECKO_SOLANA)
        record("classify", mint)
        if scenario == "crash" and poll == 2:
            os.kill(os.getpid(), signal.SIGKILL)
        return Reply(request.full_url, mint, ["Solana Meme"])

    def local_command(args, **kwargs):
        record("local", args[-1] if "-group" in args else args[-3])
        return SimpleNamespace(returncode=0, stdout="REQUEST_ACCEPTED")

    class MailSink(Provider):
        def send(self, raw):
            record("mail", len(raw))
            return super().send(raw)

    sink = MailSink()
    gmail_api.existing_provider = lambda path: None if scenario == "crash" and poll == 1 else sink
    service.LocalNotifier = partial(service.LocalNotifier, run=local_command)
    service.KeylessBuyCategory = partial(service.KeylessBuyCategory, collect=partial(capture, open_url=category))
    service.WalletRPC.call = rpc

    def end_poll(_):
        nonlocal poll, now
        # Gmail uses a real thread with its own connection. Wait for its commit.
        assert gmail._worker_lock.acquire(timeout=5)
        gmail._worker_lock.release()
        health = (root/"health.json").read_bytes()
        (root/f"round-{poll}.json").write_bytes(health)
        print(scenario, poll, json.loads(health)["status"], flush=True)
        if poll == len(clock):
            os.kill(os.getpid(), signal.SIGTERM)
        else:
            poll += 1
            now = AS_OF + clock[poll-1]

    service.time = SimpleNamespace(time=time.time, monotonic=lambda: poll*30, sleep=end_poll)
    sys.argv = _scanner_args(root, root/"endpoint") + ["--keyless-buy-categories",
                                                      "--buy-qualifications", str(root/"manual.json")]
    service.main()


def _launch(root, scenario, start=1, expected=0):
    proc = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), str(root),
                           scenario, str(start)], timeout=35, cwd=root,
                          env={"HOME": str(root), "PATH": os.defpath}, text=True, capture_output=True)
    print(proc.stdout)
    assert not (root/"forbidden").exists()
    assert proc.returncode == expected, proc.stderr
    if not expected:
        assert json.loads((root/"health.json").read_bytes())["status"] == "STOPPED"
        rounds = [json.loads(p.read_bytes()) for p in sorted(root.glob("round-*.json"))]
        assert len(rounds) >= 5 and all(r["consecutive_errors"] == 0 for r in rounds), rounds
        return rounds


def _db(root):
    return closing(sqlite3.connect((root/"forward.sqlite").as_uri()+"?mode=ro", uri=True))


def _check_delivery(root, db, slot):
    assert db.execute("""SELECT t.slot,s.signal_type,g.status,g.attempt_count FROM signals s
        JOIN outbox o USING(signal_id) JOIN gmail_delivery g USING(signal_id)
        JOIN signatures t ON t.signature=json_extract(s.body,'$.triggering_signature')
        WHERE o.channel='gmail'""").fetchall() == [(slot, "FRANK_MULTIPLE_SIGNAL", "SENT_VERIFIED", 1)]
    assert db.execute("SELECT count(*) FROM outbox WHERE channel='gmail'").fetchone() == (1,)
    assert len((root/"mail").read_text().splitlines()) == 1
    local = [line.split()[1] for line in (root/"local").read_text().splitlines()]
    assert len(set(local)) == len(local) == 2


def test_unknown_mint_gap_keeps_collecting_and_flags_unsafe_positions(tmp_path):
    rounds = _launch(tmp_path, "permanent")
    assert [r["new_signatures"] for r in rounds] == [0, 1, 1, 1, 0]
    assert all(r["raw_pending"] == r["model_blocking_gaps"] == 1 for r in rounds)
    assert [r["status"] for r in rounds] == ["MODEL_WAITING"]*2 + ["MODEL_BLOCKED"]*3
    assert rounds[-1]["raw_attempts"] == 5 and rounds[-1]["model_unprocessed"] == 3
    with _db(tmp_path) as db:
        assert db.execute("SELECT count(*) FROM trades").fetchone() == (3,)
        assert db.execute("SELECT outcome FROM buy_category_auto").fetchall() == [("VERIFIED_MEME",)]
        assert db.execute("SELECT count(*) FROM outbox").fetchone() == (0,)
    assert not (tmp_path/"mail").exists() and not (tmp_path/"local").exists()


def test_expired_late_buy_is_silent_and_fresh_same_cycle_recovers(tmp_path):
    rounds = _launch(tmp_path, "late")
    assert [r["raw_pending"] for r in rounds] == [1, 1, 1, 0, 0]
    assert rounds[3]["status"] == "RUNNING" and rounds[3]["model_recovered"] >= 1
    with _db(tmp_path) as db:
        assert db.execute("SELECT count(*) FROM v1_recovered_stages").fetchone()[0] > 0
        _check_delivery(tmp_path, db, 106)
    assert (tmp_path/"mail").read_text().startswith("4 ")


def test_finalized_failure_unblocks_fresh_buys_before_archival(tmp_path):
    rounds = _launch(tmp_path, "failed")
    assert [r["finalized_failed_pending"] for r in rounds] == [1, 1, 1, 1, 0]
    assert all(r["status"] == "RUNNING" and r["model_blocking_gaps"] == 0 for r in rounds)
    assert (tmp_path/"mail").read_text().startswith("4 ")
    with _db(tmp_path) as db:
        assert db.execute("SELECT count(*) FROM signatures").fetchone() == (4,)
        assert db.execute("SELECT count(*) FROM trades").fetchone() == (3,)
        _check_delivery(tmp_path, db, 104)


@pytest.mark.parametrize("damaged", [None, b'{"status":\xff', b'{"status":', b'null',
                                      b'{"restart_count":"3"}', b'{"poll_count":false}'])
def test_crash_with_reserved_category_gap_and_unsent_queue(tmp_path, damaged):
    _launch(tmp_path, "crash", expected=-signal.SIGKILL)
    with _db(tmp_path) as db:
        assert db.execute("SELECT slot FROM cursors").fetchone() == (105,)
        assert db.execute("SELECT slot FROM signature_detections WHERE state='RAW_PENDING'").fetchall() == [(104,)]
        assert db.execute("SELECT buy_slot FROM buy_category_keyless_pending WHERE outcome='REQUEST_RESERVED'").fetchall() == [(105,)]
        assert db.execute("SELECT status,attempt_count FROM gmail_delivery").fetchall() == [("CREDENTIAL_BLOCKED", 0)]
    assert not (tmp_path/"mail").exists()
    if damaged is not None:
        (tmp_path/"health.json").write_bytes(damaged)
    rounds = _launch(tmp_path, "crash", start=3)
    if damaged is not None:
        assert any(p.read_bytes() == damaged for p in tmp_path.glob("health.json.*"))
    assert rounds[1]["buy_category_capture"]["status"] == "SOURCE_BACKOFF"
    assert rounds[1]["pid"] != rounds[0]["pid"]
    assert [r["raw_pending"] for r in rounds[1:]] == [1, 1, 0, 0, 0]
    calls = (tmp_path/"classify").read_text().splitlines()
    assert [line.split()[0] for line in calls] == ["1", "2", "4"]
    assert calls[1].split()[1] == calls[2].split()[1]
    with _db(tmp_path) as db:
        assert db.execute("SELECT slot FROM cursors").fetchone() == (105,)
        assert db.execute("SELECT count(*) FROM buy_category_auto WHERE outcome='VERIFIED_MEME'").fetchone() == (2,)
        assert db.execute("SELECT count(*) FROM signatures").fetchone() == (5,)
        _check_delivery(tmp_path, db, 103)


if __name__ == "__main__":
    _run_service(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
