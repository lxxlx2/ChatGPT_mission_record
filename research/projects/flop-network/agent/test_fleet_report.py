import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from fleet_report import collect,render

class FleetReportTests(unittest.TestCase):
    def fixture(self, root, i):
        d=root/str(i);d.mkdir()
        address="fixture-"+str(i)
        (d/"agent-identity.json").write_text(json.dumps({"address":address,"purpose":"FLOP_TESTNET_ONLY"}))
        with closing(sqlite3.connect(d/"monitor.sqlite3")) as c, c:
            c.execute("CREATE TABLE kv(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            c.executemany("INSERT INTO kv VALUES (?,?)",[("scored_voucher_raw","1000000000000000001"),("wallet_free_flop","1.01"),("faucet_claim_status","SAME_NONCE_RECONCILIATION_PENDING"),("faucet_gate_detail","INDEXER_NOT_READY")])
            c.execute("CREATE TABLE flop_mail(status TEXT,created_at TEXT)")
        (d/"scored-sessions").mkdir()
        (d/"scored-sessions"/"attempt-1.json").write_text(json.dumps({"wallet":address,"state":"VOUCHER_VERIFIED"}))
        return d

    def test_100_existing_synthetic_records_one_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            dirs=[self.fixture(Path(tmp),i) for i in range(100)]
            rows,errors=collect(dirs)
            self.assertEqual(len(rows),100)
            self.assertEqual(errors,[])
            report=render(rows,errors)
            self.assertIn("100.0000000000000001 Voucher",report)
            self.assertIn("101.00 FLOP",report)
            self.assertEqual(report.count("INDEXER_NOT_READY"),1)
            self.assertIn("INDEXER_NOT_READY: 100",report)
            self.assertIn("计分会话：100",report)
            self.assertNotIn("fixture-",report)
            self.assertIn("fixture-99",render(rows,errors,detail=True))
    def test_duplicates_and_missing_are_not_double_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=self.fixture(Path(tmp),1)
            rows,errors=collect([d,d,Path(tmp)/"missing"])
            self.assertEqual(len(rows),1)
            self.assertEqual(errors,[(2,"DUPLICATE_ADDRESS"),(3,"LOCAL_RECORD_UNAVAILABLE")])
    def test_missing_observation_not_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=self.fixture(Path(tmp),1)
            with closing(sqlite3.connect(d/"monitor.sqlite3")) as c, c:
                c.execute("DELETE FROM kv WHERE key IN ('scored_voucher_raw','wallet_free_flop')")
            rows,errors=collect([d])
            self.assertIn("未核实 Voucher（覆盖 0/1）",render(rows,errors))
